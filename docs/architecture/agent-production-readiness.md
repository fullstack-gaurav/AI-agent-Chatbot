# Production-Ready Agent Runtime: Design and Checklist

**Status:** design baseline  
**Audience:** agent-runtime, platform-service, MCP-server, and operations engineers  
**Scope:** the general-purpose agent runtime in `apps/agent-runtime`, plus the platform services it depends on.

This document converts the current runtime's strengths—durable checkpoints, a bounded tool loop, hooks, MCP tools, RBAC, approvals, retries, and tracing—into an operational design that remains correct when a pod crashes, a client disconnects, a tool times out, or multiple workers receive the same work.

It is intentionally framework-neutral. LiveKit should own live media sessions for voice agents; this runtime should own durable decision-making, tool execution, audit history, and recovery.

---

## 1. Non-negotiable production invariants

- Every run has a **server-generated** immutable `run_id`. Never accept a client-selected ID as the primary run identity.
- A run belongs to exactly one `(tenant_id, user_id)` pair. Every read, write, checkpoint, event, and tool call is tenant-scoped.
- At most one worker owns an active run at a time.
- A tool side effect is executed **at least once** unless the downstream tool accepts an idempotency key. For externally visible writes, idempotency is mandatory.
- A client disconnect must not implicitly cancel a durable run.
- Cancellation is durable state, not merely `asyncio.Task.cancel()`.
- Every state transition is persisted before the system claims it externally.
- Streaming is a delivery mechanism, not the source of truth. The database/event log is the source of truth.
- A resume operation must never re-select a skill, re-generate a decision, or re-run an already-completed tool merely because the pod restarted.

---

## 2. Target ownership model

```text
Client / API
  │ create, inspect, approve, cancel
  ▼
Agent Runtime API
  │ persist run + outbox record
  ▼
Durable work queue ───────► Runtime worker / run owner
                                │
                                ├─ Context + deterministic policy
                                ├─ LLM loop
                                ├─ MCP tools
                                ├─ checkpoints
                                └─ durable events
                                           │
                                           ├─ SSE/WebSocket fan-out
                                           ├─ audit/tracing
                                           └─ analytics/evaluation workers

For voice:
LiveKit room → STT/VAD/turn detector → final turn → agent run/turn planner
                                                         │
                                                   question/action
                                                         ▼
                                                   TTS → LiveKit room
```

### Responsibilities

| Component | Owns | Must not own |
|---|---|---|
| API | authentication, authorization, request validation, create/cancel/approve commands | long-running model/tool work |
| Run worker | one claimed run, state transitions, LLM/tool execution, checkpoint writes | HTTP connection lifetime |
| Checkpoint store | resumable run state and optimistic sequence control | transient stream subscribers |
| Event/outbox store | durable event history and publish intent | in-memory-only delivery |
| Stream gateway | replay from a cursor and live fan-out | business state |
| MCP gateway/tool server | validated, idempotent domain side effects | model policy decisions |
| LiveKit/media runtime | WebRTC, STT/TTS, VAD, interruptions, room lifecycle | durable agent state |

---

## 3. Run lifecycle state machine

Use a single durable status field. Do not infer a run's state from whether a process is currently running.

```text
created
  → queued
  → claimed
  → running
       ├─ awaiting_approval
       ├─ retry_scheduled
       ├─ cancel_requested
       ├─ completed
       └─ failed

awaiting_approval → queued          (approved or rejected)
retry_scheduled   → queued          (backoff expires)
cancel_requested  → cancelled       (worker observes cancellation)
claimed/running   → abandoned       (lease expires)
abandoned         → queued          (recovery worker requeues)
```

Terminal states are `completed`, `failed`, and `cancelled`. They are immutable except for additive audit metadata.

### Required `agent_runs` record

```text
run_id                 UUID primary key
tenant_id              UUID/text not null
user_id                UUID/text not null
status                 enum not null
input_payload          JSONB
model_policy_version   text
idempotency_key        text unique per tenant
lease_owner            text nullable
lease_expires_at       timestamptz nullable
cancel_requested_at    timestamptz nullable
cancel_reason          text nullable
attempt                integer not null
created_at             timestamptz not null
updated_at             timestamptz not null
completed_at           timestamptz nullable
```

The API should create this row and an outbox record in **one database transaction**. A worker consumes the outbox message later.

---

## 4. Checkpoint design

The current `agentrun_checkpoints` `(run_id, seq)` model is a good foundation. Extend it so a checkpoint is sufficient to continue deterministically.

### Checkpoint payload

```text
schema_version
run_id, tenant_id, sequence, phase
model policy/model version
resolved skill and policy version
conversation/input items
pending tool calls in original order
tool invocation state per call
awaiting approval state
elapsed active time and deadline
allowed tools and authorization snapshot
idempotency keys
last durable event ID
```

Do not store secrets, raw bearer tokens, provider API keys, transient socket objects, or live tracing objects in a checkpoint.

### Mandatory checkpoint boundaries

- After the API accepts a run and before it is queued.
- After deterministic routing/policy selection.
- Immediately before an LLM request when its result changes future control flow.
- Immediately after the model response is persisted and tool calls are extracted.
- Immediately before each external tool side effect.
- Immediately after a tool result has been persisted.
- When waiting for human approval.
- On cancellation request observation.
- On terminal completion, failure, or cancellation.

### Rule: persist first, perform effect second

For a tool call, use this order:

```text
1. Create tool_invocation(run_id, call_id, idempotency_key, status='prepared')
2. Commit checkpoint: phase='tool_started', in_flight_call_id=call_id
3. Invoke downstream tool with idempotency key
4. Persist tool result and status='completed' or 'failed'
5. Commit next checkpoint with result appended to model context
6. Publish the durable event through the outbox
```

This is not “exactly once” by itself. It becomes effectively-once only if the downstream tool stores and honors the same idempotency key.

---

## 5. Pod crash and restart playbook

### Detection and ownership

- A worker claims a queued run with an atomic update or `SELECT ... FOR UPDATE SKIP LOCKED`.
- Claiming writes `lease_owner`, `lease_expires_at`, and increments `attempt`.
- The worker renews the lease every 10–30 seconds while active.
- A recovery worker periodically finds non-terminal runs with expired leases and moves them to `abandoned`, then `queued`.
- New workers must not use process-local memory to decide ownership.

### Crash matrix

| Failure point | Durable evidence | Recovery action |
|---|---|---|
| Pod dies before run is claimed | Run remains `queued` | Another worker claims it. |
| Pod dies while model request is in flight | Checkpoint is `model_pending` | Retry only if model request has a provider idempotency key; otherwise restart the model step and record an audit event. |
| Pod dies after model response but before checkpoint | No durable model response | Repeat model call; do not assume a response existed. |
| Pod dies after tool-start checkpoint, before tool call | Invocation is `prepared` | Safely invoke tool with the same idempotency key. |
| Pod dies during/after external tool call | Invocation is `prepared` or `in_progress` | Query downstream by idempotency key. Never blindly re-run a write. |
| Pod dies after tool succeeds but before local result persist | Downstream reports completed idempotency key | Persist recovered result and continue. |
| Pod dies while awaiting approval | Checkpoint says `awaiting_approval` | Do not execute. Resume only after server-validated approval. |
| Pod dies after completion persistence, before stream event | Outbox event is pending | Outbox publisher emits it after restart. |

### Recovery algorithm

1. Claim one expired/queued run under a lease.
2. Load the newest valid checkpoint and validate `schema_version`.
3. Confirm the tenant, principal, model policy, tool allowlist, and authorization snapshot are still allowed. Do not expand permissions on resume.
4. If a cancellation request exists, transition to `cancelled` without another model/tool call.
5. If a tool is in-flight, reconcile it through its idempotency key.
6. Resume from the next deterministic boundary.
7. Emit `run_recovered` with the previous owner, attempt number, and recovery reason.

---

## 6. Cancellation model

### Two kinds of cancellation

| Type | Use for | Durability |
|---|---|---|
| Cooperative in-process cancellation | stop an active LLM stream, HTTP request, speech generation, or child task | process-local only; must be paired with durable cancellation |
| Durable run cancellation | API/user/admin cancellation, shutdown recovery, policy violation | persisted in `agent_runs` and checkpoint/event history |

### API flow

```text
POST /v1/runs/{run_id}/cancel
  → authorize owner/admin
  → transaction: status='cancel_requested', write event/outbox
  → return 202 Accepted
```

The active worker must check cancellation:

- before a model call;
- before every tool call;
- before retry sleep;
- after every awaited external operation;
- before publishing a final result.

If the worker owns the run locally, it may also signal an `anyio.CancelScope`/`asyncio.Task`. That is an optimization only. The durable record remains authoritative.

### Cancellation rules

- Never cancel a write tool halfway without recording the invocation state.
- If cancellation arrives during an idempotent tool call, allow the call to settle or reconcile later; do not report the run as cancelled until the tool state is known.
- Cancel queued work by marking it cancelled; workers must skip it when dequeued.
- Keep a cancellation reason and actor identity for audit.

---

## 7. Sync versus async work classification

### Keep synchronous in the request path

Target: under 100–300 ms p95.

| Work | Why sync |
|---|---|
| JWT validation and tenant/role authorization | Required before accepting work |
| Request schema validation | Cheap and deterministic |
| Idempotency-key lookup | Prevent duplicate run creation |
| Create run row + outbox row | Must be atomic before acknowledging work |
| Read current run/checkpoint/status | Read-only and bounded |
| Submit approval/cancellation command | Persist command and return `202` |

### Run asynchronously in a durable worker

| Work | Why async |
|---|---|
| LLM generation longer than a short interactive budget | Network-bound, variable latency, retriable |
| MCP/network tools | May block, retry, or need approval |
| Multi-step agent runs | Need checkpoint/recovery |
| File ingestion, embedding, RAG indexing | CPU/network heavy and retryable |
| Evaluation, summarization, report generation | Not required for the current response |
| Analytics, audit enrichment, billing/usage aggregation | Must not slow user interactions |
| Notifications/webhooks | Need retry and dead-letter handling |

### Real-time voice exception

The live voice session is asynchronous but should not be queued frame-by-frame:

| Work | Execution model |
|---|---|
| WebRTC media, VAD, STT partials, TTS playback | Live session task in the media runtime |
| Final transcript → next-question planning | Low-latency turn task with a strict deadline |
| Long tool/evaluation work | Durable worker; surface progress through events |
| Recording finalization, integrity analysis | Background worker after/alongside the session |

If the next-question plan cannot complete inside its latency budget, use a deterministic fallback such as a prepared follow-up question. Do not leave a candidate in silence while a broad agent workflow runs.

---

## 8. Eventing, streaming, and replay

### Durable event contract

Every event needs:

```json
{
  "event_id": "server-generated monotonic ID or UUID",
  "run_id": "...",
  "tenant_id": "...",
  "type": "tool.started",
  "sequence": 42,
  "occurred_at": "UTC ISO-8601",
  "trace_id": "...",
  "payload": {}
}
```

### Required pattern: transaction outbox

When a state change occurs, write both:

1. the state/checkpoint/tool-invocation record; and
2. an `outbox_events` row;

in the same database transaction. A publisher sends outbox rows to Redis Streams, NATS, Kafka, or the chosen broker and records delivery.

### Client stream requirements

- Clients reconnect using `Last-Event-ID` or `after_sequence`.
- The stream first replays durable events after the cursor, then subscribes to live events.
- Per-client queues have a size limit and a slow-consumer policy.
- A new pod can serve stream replay; it must not depend on local subscribers from the previous pod.
- Never make an in-memory pub/sub structure the only record of progress.

---

## 9. Tool execution requirements

### Tool registration checklist

- [ ] Stable `tool_name` and semantic version.
- [ ] JSON schema for input and output.
- [ ] Maximum timeout, retry policy, and rate limit.
- [ ] Idempotency behavior documented.
- [ ] Read-only or side-effecting classification.
- [ ] Tenant authorization rule.
- [ ] Human approval rule.
- [ ] PII/data-classification rule.
- [ ] Audit event schema.
- [ ] Compensating action or reconciliation endpoint for writes.

### Execution policy

- Validate tool arguments before calling MCP.
- Run read-only tools concurrently only when their outputs are independent.
- Run state-changing tools sequentially unless they belong to an explicitly designed saga.
- Pass `run_id`, `call_id`, tenant identity, trace context, deadline, and idempotency key to the MCP gateway.
- Restrict tool outputs before adding them back into model context; tools are untrusted input from the model's perspective.
- Store structured tool results separately from the shortened model-facing summary.

---

## 10. LLM, context, and policy controls

- Version all system prompts, skill instructions, model policy, and tool schemas.
- Persist the exact model name and prompt/policy version for each run.
- Use provider structured output for router/skill selection instead of Markdown-fenced JSON parsing.
- Treat selected skills as a request, not authority; deterministic policy and RBAC decide final tool permissions.
- Bound context by token budget, not only message count.
- Build context with tenant-scoped records and redact secrets/PII according to policy.
- Keep generated text, extracted facts, tool outputs, and human annotations distinguishable in the event/history model.
- Use a small, fast model for routing or moderation only when its false-negative/false-positive behavior has been measured.

---

## 11. Security and multi-tenancy checklist

- [ ] Derive `user_id` and `tenant_id` from the verified principal, not request JSON.
- [ ] Include `tenant_id` in all database primary access paths and indexes.
- [ ] Enforce tenant scope in MCP gateway calls as well as runtime calls.
- [ ] Use short-lived, audience-scoped service tokens between services.
- [ ] Use a JWKS/issuer rotation strategy in production; do not rely on one unrotated shared secret.
- [ ] Enforce per-tenant quotas for concurrent runs, model tokens, tools, and storage.
- [ ] Encrypt recordings/files at rest and set retention/deletion policies.
- [ ] Redact prompts, tool arguments, and tool outputs before sending them to logs/traces where required.
- [ ] Record approvals with actor, timestamp, arguments approved, and policy version.
- [ ] Use an explicit CORS origin allowlist when credentials are enabled.

---

## 12. Observability and SLOs

### Required run telemetry

- `run_id`, tenant, user, skill, model, prompt version, worker ID, attempt number.
- Queue delay, total runtime, model latency, tool latency, retry count, checkpoint count.
- Token usage and cost attribution.
- Cancellation reason and crash-recovery reason.
- Approval wait duration.
- Stream disconnect/reconnect count.

### Initial SLOs

| Metric | Initial target |
|---|---|
| Create-run API p95 | under 300 ms |
| Checkpoint persistence p95 | under 200 ms |
| Run recovery after lease expiry | under 60 seconds |
| Duplicate side-effecting tool executions | zero |
| Event loss after acknowledged state change | zero |
| Voice final turn → first TTS byte | define and measure; start under 2 seconds |

Add alerts for failed checkpoints, lease-expiry recovery spikes, tool idempotency conflicts, dead-lettered jobs, stuck approvals, and model/tool error-rate changes.

---

## 13. Failure testing and chaos checklist

### Unit and integration tests

- [ ] Resume after every checkpoint phase.
- [ ] Reject concurrent resume/claim attempts.
- [ ] Tool argument validation and output sanitization.
- [ ] Approval accepts only the exact pending call ID and approved arguments.
- [ ] Cancellation before/after model/tool boundaries.
- [ ] Retry honors deadline and does not retry non-retryable errors.
- [ ] Event replay after a supplied sequence cursor.
- [ ] Tenant isolation for run, history, checkpoint, event, and tool access.

### Chaos tests

- [ ] Kill a pod before and after each checkpoint boundary.
- [ ] Kill a pod while a tool is executing; verify idempotent reconciliation.
- [ ] Drop the database connection during checkpoint persistence.
- [ ] Drop the broker connection after outbox commit.
- [ ] Simulate a slow/disconnected event consumer.
- [ ] Simulate a model timeout, 429, 5xx, malformed tool arguments, and malformed structured output.
- [ ] Expire worker leases while another worker is still alive; verify only one can proceed.
- [ ] Restart a voice/media pod mid-session and verify the defined recovery or graceful-end policy.

---

## 14. Production implementation roadmap

### Phase 1 — make the current run durable

- [ ] Add `agent_runs`, `tool_invocations`, and `outbox_events` tables.
- [ ] Generate run IDs server-side and add per-tenant idempotency keys.
- [ ] Implement run claim/lease/heartbeat/recovery worker.
- [ ] Make cancellation durable and return `202 Accepted`.
- [ ] Persist event transitions through an outbox.
- [ ] Pass idempotency keys through the MCP gateway.

### Phase 2 — make delivery and operations reliable

- [ ] Add a broker and outbox publisher.
- [ ] Add SSE/WebSocket replay by event cursor.
- [ ] Add dead-letter queues and run retry policy.
- [ ] Add OpenTelemetry correlation across API, worker, MCP gateway, and tool server.
- [ ] Add dashboards, alerts, rate limits, quotas, and cost controls.

### Phase 3 — make agent behavior safe and evaluable

- [ ] Add versioned prompt/model/tool policy records.
- [ ] Move skill routing to provider structured output.
- [ ] Add offline evaluation sets for routing, tools, safety, and final responses.
- [ ] Add approval UX and audit views.
- [ ] Add load tests and chaos tests to CI/staging.

### Phase 4 — real-time interviewer integration

- [ ] Add a LiveKit session adapter around the durable run system.
- [ ] Store final transcript turns as durable interview events.
- [ ] Define a bounded, deterministic next-question policy.
- [ ] Add low-latency fallback questions.
- [ ] Run recording, integrity, and evaluation pipelines off the live media path.
- [ ] Add consent, retention, redaction, and human-review policy for interview media and integrity signals.

---

## 15. Production-release gate

Do not call the runtime production-ready until all items below are true:

- [ ] A pod crash cannot lose an acknowledged run.
- [ ] A pod crash cannot duplicate a side-effecting tool action.
- [ ] A cancellation survives process restart and is observed before the next side effect.
- [ ] A reconnecting client can replay every event since its last cursor.
- [ ] Two workers cannot actively advance the same run.
- [ ] All run data and tool access are tenant-scoped.
- [ ] Every external side effect has an idempotency/reconciliation plan.
- [ ] Alerts exist for checkpoint failures, stuck runs, failed recovery, and tool error spikes.
- [ ] Load and chaos tests cover the crash matrix.
- [ ] Voice/interview paths meet measured latency and interruption targets.

---

## Further references

- LiveKit Agent Starter: https://github.com/livekit-examples/agent-starter-python
- OpenAI Agents SDK patterns: https://github.com/openai/openai-agents-python/tree/main/examples/agent_patterns
- Microsoft Multi-Agent Reference Architecture: https://github.com/microsoft/multi-agent-reference-architecture

CREATE TABLE IF NOT EXISTS llm_message (
    id BIGSERIAL PRIMARY KEY,
    run_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    request VARCHAR(255) NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT (now() AT TIME ZONE 'Asia/Kolkata'),
    agent_id INTEGER NOT NULL,
    agent_name VARCHAR(255) NOT NULL
);

CREATE TABLE IF NOT EXISTS agentrun_events (
    id BIGSERIAL PRIMARY KEY,
    run_id INTEGER NOT NULL,
    event_type VARCHAR(32) NOT NULL CHECK (
        event_type IN ('queued', 'running', 'completed', 'failed', 'cancelled')
    ),
    payload JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT (now() AT TIME ZONE 'Asia/Kolkata')
);

CREATE INDEX IF NOT EXISTS agentrun_events_run_id_id_idx
    ON agentrun_events (run_id, id);

CREATE TABLE IF NOT EXISTS agentrun_checkpoints (
    run_id INTEGER NOT NULL,
    seq INTEGER NOT NULL,
    phase VARCHAR(32) NOT NULL,
    checkpoint JSONB NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (run_id, seq)
);

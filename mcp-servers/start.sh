#!/usr/bin/env bash
# Start every MCP server in this directory. Ctrl+C stops them all.
set -euo pipefail

root="$(cd "$(dirname "$0")" && pwd)"
cd "$root"

venv_python="$root/../apps/agent-runtime/.venv/bin/python"
if [[ -x "$venv_python" ]]; then
  python="$venv_python"
else
  python="${PYTHON:-python3}"
fi

servers=()
for dir in "$root"/*/; do
  name="$(basename "$dir")"
  if [[ -f "$dir/server.py" ]]; then
    servers+=("$name")
  fi
done

if [[ ${#servers[@]} -eq 0 ]]; then
  echo "No MCP servers found in $root" >&2
  exit 1
fi

IFS=$'\n' servers=($(printf '%s\n' "${servers[@]}" | sort))
unset IFS

pids=()
cleanup() {
  if [[ ${#pids[@]} -gt 0 ]]; then
    kill "${pids[@]}" 2>/dev/null || true
    wait "${pids[@]}" 2>/dev/null || true
  fi
}
trap cleanup INT TERM EXIT

for name in "${servers[@]}"; do
  port="$("$python" -c 'import sys; from common.ports import PORTS; print(PORTS.get(sys.argv[1], "unknown"))' "$name")"
  echo "Starting $name on port $port"
  "$python" -m "$name.server" &
  pids+=("$!")
done

echo "MCP servers are running. Press Ctrl+C to stop them."
wait

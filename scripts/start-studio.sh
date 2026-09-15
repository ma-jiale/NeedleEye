#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
WORKSPACE_ROOT="$(cd -- "$SCRIPT_DIR/.." && pwd)"
H3_ENV="${H3_ENV:-/mnt/data/majiale/conda-envs/h3-sglang}"

export PYTHONPATH="$WORKSPACE_ROOT:${PYTHONPATH:-}"
export PATH="$H3_ENV/bin:$PATH"

PORT="${VSTUDIO_PORT:-7860}"
HOST="${VSTUDIO_HOST:-0.0.0.0}"

printf "Starting V-Studio Manager on http://%s:%s ...\n" "$HOST" "$PORT"
exec "$H3_ENV/bin/python" -m uvicorn vstudio.server:app --host "$HOST" --port "$PORT"

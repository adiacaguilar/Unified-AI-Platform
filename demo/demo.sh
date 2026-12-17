#!/usr/bin/env bash
# Scripted terminal demo for the README cast. Real commands, real output.
#   asciinema rec demo/demo.cast --cols 110 --rows 32 -c "bash demo/demo.sh"
set -uo pipefail
cd "$(dirname "$0")/.."
export UV_NO_PROGRESS=1 PYTHONWARNINGS=ignore

type_cmd() {  # print a prompt and "type" the command, then run it
  printf '\033[1;32m$\033[0m '
  local s="$1"; for ((i = 0; i < ${#s}; i++)); do printf '%s' "${s:i:1}"; sleep 0.02; done
  printf '\n'; sleep 0.3
  eval "$1" 2>/dev/null
  local code=$?; sleep 1.5; return $code
}
say() { printf '\n\033[1;36m# %s\033[0m\n' "$1"; sleep 1.5; }

say "The primary provider is down. Watch the router retry, fall back, then open the circuit."
type_cmd "uv run python examples/fallback_demo.py"

say "Offline, through the CLI: the attempt trail shows every call the router made."
type_cmd "uv run unified-ai --config examples/offline.toml chat 'hello' | python3 -c 'import json,sys; r=json.load(sys.stdin); [print(a[\"provider\"], a[\"ok\"], a[\"error\"]) for a in r[\"attempts\"]]'"

say "Measured: 10,000 requests per cell, seeded fault injection, virtual time."
type_cmd "uv run python benchmarks/b1_transient_faults.py | grep -E 'config|20%'"

say "A 15-minute hard outage where every call to the primary hangs for 10 s:"
type_cmd "uv run python benchmarks/b2_outage.py | grep -E 'config|timeout'"

say "The breaker cuts p95 from 32 s to 1.5 s. The cost: ~17 s before the primary is trusted again."
sleep 2

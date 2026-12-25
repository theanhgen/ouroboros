#!/bin/bash
# The pipeline before, repaired, and with the new solver, on the 29 dev bugs, in one command:
#
#     bench/first-comparison.sh            # shows the cost, asks, then runs
#     bench/first-comparison.sh --yes      # does not ask
#
# Run the same command again each day until it says Done. It stops by itself at
# BENCH_DAILY_CAP requests a day (default 300; shared, through the ledger in
# bench/results/, with every other bench run in this checkout) and goes on where it
# stopped. Other options go to bench/compare.py (--runs 3, --split smoke, ...).
#
# The key comes from Bitwarden at run time and is only held in this process's
# environment. If BENCH_LLM_API_KEY is already set, that is used instead (a dummy will
# do where an HTTPS proxy adds the real one).
set -euo pipefail
set +x
cd "$(dirname "$0")/.."
root="$(pwd -P)"

yes=""
args=()
for a in "$@"; do
  case "$a" in
    --yes) yes=1 ;;
    --go) ;;
    *) args+=("$a") ;;
  esac
done

case "$root/" in
  "$(cd "$HOME" && pwd -P)"/*)
    echo "This checkout is under \$HOME, which the sandbox hides from the agent. Use the bench's" >&2
    echo "checkout outside it (which also has today's ledger), or make one:" >&2
    echo "  git clone '$root' /Users/Shared/ouroboros-bench && /Users/Shared/ouroboros-bench/bench/first-comparison.sh" >&2
    exit 2 ;;
esac

# Its own environment, without ouroboros installed in it: that would hand the agent the fixes.
venv="$root/.venv-compare"
py="$venv/bin/python"
if ! "$py" -c 'import openai, pydantic, numpy, pytest, xdist' 2>/dev/null; then
  base=""
  for c in python3.13 python3.12 python3.11 python3; do
    if command -v "$c" >/dev/null && "$c" -c 'import sys; sys.exit(sys.version_info < (3, 11))'; then
      base="$c"; break
    fi
  done
  [ -n "$base" ] || { echo "Python 3.11 or newer is needed" >&2; exit 2; }
  echo "setting up $venv"
  "$base" -m venv --clear "$venv"
  "$base" -c 'import tomllib
p = tomllib.load(open("pyproject.toml", "rb"))["project"]
print("\n".join(p["dependencies"] + p["optional-dependencies"]["test"]))' > "$venv/requirements.txt"
  "$py" -m pip install -q --disable-pip-version-check -r "$venv/requirements.txt"
fi

"$py" bench/compare.py ${args[@]+"${args[@]}"}
if [ -z "$yes" ]; then
  printf 'Start? [y/N] '
  read -r answer
  case "$answer" in y|Y|yes) ;; *) echo "Nothing was sent."; exit 0 ;; esac
fi

# Free check that this machine can score at all: known fixes must pass. Once per commit.
stamp="bench/results/harness-ok-$(git rev-parse --short HEAD)"
if [ ! -e "$stamp" ]; then
  echo "checking the harness with known fixes (no requests, a few minutes)"
  log="bench/results/harness-check.log"
  mkdir -p bench/results
  "$py" bench/run.py --mode gold --split smoke --no-row > "$log" 2>&1 || { tail -5 "$log" >&2; exit 2; }
  if grep -q '^  unresolved' "$log"; then
    echo "a known fix does not score as one here, so nothing else would mean anything:" >&2
    grep '^  unresolved' "$log" >&2
    exit 2
  fi
  touch "$stamp"
fi

if [ -z "${BENCH_LLM_API_KEY:-}" ]; then
  for tool in bw jq; do
    command -v "$tool" >/dev/null || { echo "$tool is not installed" >&2; exit 2; }
  done
  if [ -z "${BW_SESSION:-}" ]; then
    BW_SESSION="$("$HOME/.agents/skills/custom/bitwarden-cli/scripts/bw-session.sh")"
  fi
  BENCH_LLM_API_KEY="$(BW_SESSION="$BW_SESSION" bw get item 'OmniRoute / openrouter' \
    | jq -r .notes | sed -n 's/^API_KEY=//p')"
  [ -n "$BENCH_LLM_API_KEY" ] || { echo "no API_KEY= line in the notes of 'OmniRoute / openrouter'" >&2; exit 2; }
fi
export BENCH_LLM_API_KEY
unset BW_SESSION

awake=""
command -v caffeinate >/dev/null && awake="caffeinate -i"
exec $awake "$py" bench/compare.py ${args[@]+"${args[@]}"} --go

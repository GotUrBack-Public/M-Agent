#!/usr/bin/env bash
# M-Agent installer for Linux / macOS.
#
#   ./install.sh                 set up the Python app (venv + deps) and MForce
#   ./install.sh --ollama        also install Ollama if it is missing
#   ./install.sh --model NAME    pull an Ollama model after install (e.g. llama3.1:8b)
#   ./install.sh --yes           assume "yes" to prompts
#
# It never installs the security toolkit itself here — do that from the dashboard
# (Skills & Tools -> Toolkit), which shows each command and asks you to confirm.
set -euo pipefail
cd "$(cd -- "$(dirname -- "${BASH_SOURCE[0]:-$0}")" && pwd -P)"

ASSUME_YES=0; WITH_OLLAMA=0; MODEL=""
while [[ $# -gt 0 ]]; do case "$1" in
  --yes|-y) ASSUME_YES=1 ;;
  --ollama) WITH_OLLAMA=1 ;;
  --model) MODEL="${2:-}"; shift ;;
  -h|--help) sed -n '2,12p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
  *) echo "unknown option: $1"; exit 2 ;;
esac; shift; done

say(){ printf '\033[1;36m==>\033[0m %s\n' "$*"; }
ok(){ printf '  \033[32m*\033[0m %s\n' "$*"; }
warn(){ printf '  \033[33m!\033[0m %s\n' "$*"; }
ask(){ [[ $ASSUME_YES -eq 1 ]] && return 0; read -r -p "$1 [y/N] " a; [[ "$a" =~ ^[Yy] ]]; }

# --- python -----------------------------------------------------------
PY=""
for c in python3 python; do command -v "$c" >/dev/null 2>&1 && { PY="$c"; break; }; done
[[ -z "$PY" ]] && { echo "Python 3 is required. Install it and re-run."; exit 1; }
PYVER="$("$PY" -c 'import sys;print("%d.%d"%sys.version_info[:2])')"
say "Using Python $PYVER ($PY)"

say "Creating virtual environment (.venv)"
"$PY" -m venv .venv
# shellcheck disable=SC1091
source .venv/bin/activate
python -m pip install --quiet --upgrade pip
say "Installing Python dependencies"
python -m pip install --quiet -r requirements.txt
ok "dependencies installed"

mkdir -p data skills
ok "runtime directories ready"

# --- mforce -----------------------------------------------------------
say "Checking the bundled MForce engine"
if (cd tools/mforce && python3 -m src.mforce version >/dev/null 2>&1); then
  ok "MForce $(cd tools/mforce && python3 -m src.mforce version)"
  (cd tools/mforce && python3 -m src.mforce repair >/dev/null 2>&1) || true
else
  warn "MForce did not run — check tools/mforce"
fi

# --- ollama -----------------------------------------------------------
if command -v ollama >/dev/null 2>&1; then
  ok "Ollama found: $(ollama --version 2>/dev/null | head -1)"
elif [[ $WITH_OLLAMA -eq 1 ]] || ask "Ollama not found. Install it now (official script)?"; then
  if [[ "$(uname)" == "Darwin" ]]; then
    warn "On macOS, download Ollama from https://ollama.com/download"
  else
    say "Installing Ollama"
    curl -fsSL https://ollama.com/install.sh | sh
  fi
else
  warn "Skipping Ollama. Install it later from https://ollama.com and set the URL in Settings."
fi

if [[ -n "$MODEL" ]] && command -v ollama >/dev/null 2>&1; then
  say "Pulling model $MODEL"; ollama pull "$MODEL" || warn "model pull failed"
fi

# --- done -------------------------------------------------------------
cat <<EOF

$(say "M-Agent is ready.")
  Start it with:
      source .venv/bin/activate
      python -m m_agent

  Then open http://127.0.0.1:8077/ (it opens automatically).
  Install the security toolkit from the dashboard: Skills & Tools -> Toolkit.
  Authorized security testing only.
EOF

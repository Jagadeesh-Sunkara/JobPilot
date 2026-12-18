#!/bin/bash
# Double-click to start JobPilot on macOS. First time: right-click > Open (to get past Gatekeeper).
cd "$(dirname "$0")"
echo ""
echo "  JobPilot - starting up..."
echo ""
# Use the newest Python 3.11+ available (the python3 that comes with older Macs is too old)
PY=""
for c in python3.13 python3.12 python3.11 python3; do
  if command -v "$c" >/dev/null 2>&1 && "$c" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)' 2>/dev/null; then PY="$c"; break; fi
done
if [ -z "$PY" ]; then
  echo "  JobPilot needs Python 3.11 or newer. Install the latest Python from https://www.python.org/downloads/"
  echo "  (the macOS installer), then double-click this file again."
  open "https://www.python.org/downloads/"
  read -n 1 -s -r -p "Press any key to close"
  exit 1
fi
if [ ! -x ".venv/bin/python" ]; then
  echo "  First-time setup: this takes 2-5 minutes, only once."
  "$PY" -m venv .venv || { echo "Could not create the virtual environment."; exit 1; }
fi
# Reinstall packages when an update changed requirements.txt
[ -f ".venv/.installed" ] && ! cmp -s requirements.txt .venv/.installed && rm -f .venv/.installed
if [ ! -f ".venv/.installed" ]; then
  .venv/bin/python -m pip install --upgrade pip -q
  .venv/bin/python -m pip install -r requirements.txt -q || { echo "Install failed - check your internet connection."; exit 1; }
  .venv/bin/python -m playwright install chromium || { echo "Browser download failed - check your internet connection."; exit 1; }
  cp requirements.txt .venv/.installed
fi

# ---------------- Free local AI (Ollama): install once, then make sure it is running ----------------
if ! command -v ollama >/dev/null 2>&1 && [ ! -d "/Applications/Ollama.app" ]; then
  echo "  Installing free local AI (Ollama) - one time, about 1-2 minutes..."
  if curl -fsSL "https://ollama.com/download/Ollama-darwin.zip" -o /tmp/Ollama-darwin.zip; then
    unzip -q -o /tmp/Ollama-darwin.zip -d /Applications && rm -f /tmp/Ollama-darwin.zip
  fi
fi
if [ -d "/Applications/Ollama.app" ] || command -v ollama >/dev/null 2>&1; then
  if ! curl -fs http://127.0.0.1:11434/api/version >/dev/null 2>&1; then
    open -a Ollama 2>/dev/null || (ollama serve >/dev/null 2>&1 &)
  fi
  echo "  Free local AI is installed. On first run JobPilot downloads the AI model in the background (a few GB)."
else
  echo "  Could not install Ollama automatically. JobPilot still works with built-in rules; install it later from https://ollama.com/download"
fi

.venv/bin/python -m app.main

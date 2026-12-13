#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
PYTHON_BIN="${PYTHON_BIN:-$(command -v python3.12 || command -v python3 || true)}"
[ -n "$PYTHON_BIN" ] || { echo 'Install Python 3.10–3.13'; exit 1; }
if ! command -v tesseract >/dev/null; then echo 'Install Tesseract OCR first: macOS brew install tesseract | Ubuntu sudo apt install tesseract-ocr'; exit 1; fi
if [ ! -d .venv ]; then "$PYTHON_BIN" -m venv .venv; fi
source .venv/bin/activate
python -m pip install -r requirements.txt
printf '\nOpen http://localhost:8000\nFirst-run credentials: data/initial_credentials.txt\n'
exec python -m uvicorn app:app --host 0.0.0.0 --port "${PORT:-8000}"

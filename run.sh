#!/usr/bin/env bash
# Convenience launcher for RepoPulse.
# .\.venv\Scripts\Activate.ps1
set -e
cd "$(dirname "$0")"
if [ ! -d ".venv" ]; then
  python -m venv .venv
fi
source .venv/bin/activate
pip install -q -r requirements.txt
echo "Starting RepoPulse at http://127.0.0.1:8000"
python -m uvicorn api.main:app --reload --port 8000
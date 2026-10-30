#!/usr/bin/env bash
# SessionStart hook: make sure the plugin's venv exists and matches requirements.txt.
# Idempotent and silent on success (SessionStart stdout would land in the model's context).
set -euo pipefail
ROOT="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/.." && pwd)"
VENV="$ROOT/.venv"
REQ="$ROOT/requirements.txt"
STAMP="$VENV/.requirements.sha"

PY="$VENV/bin/python"; [ -x "$VENV/Scripts/python.exe" ] && PY="$VENV/Scripts/python.exe"

want="$(shasum -a 256 "$REQ" | cut -d' ' -f1)"
if [ -x "$PY" ] && [ -f "$STAMP" ] && [ "$(cat "$STAMP")" = "$want" ]; then
    exit 0
fi
python3 -m venv "$VENV" >/dev/null
PY="$VENV/bin/python"; [ -x "$VENV/Scripts/python.exe" ] && PY="$VENV/Scripts/python.exe"
"$PY" -m pip install --quiet --disable-pip-version-check -r "$REQ" >/dev/null
echo "$want" > "$STAMP"

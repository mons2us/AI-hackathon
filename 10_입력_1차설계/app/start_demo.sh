#!/bin/sh
# FormProof 실시간 데모 (결선 영상 v35 와 같은 화면) -> 사전 점검 후 http://localhost:8765/?ui=pro&video
cd "$(dirname "$0")/.."
PY=python3; [ -x .venv/bin/python ] && PY=.venv/bin/python
$PY app/demo_check.py || { echo "[점검 실패] 위 항목을 고친 뒤 다시 실행하세요. (그래도 띄우려면 Enter)"; read _; }
exec $PY app/server.py --no-fill --open "?ui=pro&video" "$@"

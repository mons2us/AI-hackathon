#!/bin/sh
# FormProof 실시간 데모 · 사내망 공유 -> 다른 PC 에서 http://<이 PC IP>:8765/?ui=pro&video (브라우저만 있으면 됨)
cd "$(dirname "$0")/.."
PY=python3; [ -x .venv/bin/python ] && PY=.venv/bin/python
$PY app/demo_check.py || { echo "[점검 실패] 위 항목을 고친 뒤 다시 실행하세요. (그래도 띄우려면 Enter)"; read _; }
exec $PY app/server.py --share --no-fill --open "?ui=pro&video" "$@"

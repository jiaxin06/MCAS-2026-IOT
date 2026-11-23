#!/bin/bash
# 重新啟動網站（開發測試用）
cd "$(dirname "$0")/.."
PID=$(ss -ltnp 2>/dev/null | grep ":${PORT:-3000} " | grep -o 'pid=[0-9]*' | cut -d= -f2 | head -1)
[ -n "$PID" ] && kill "$PID" && sleep 1
mkdir -p data
nohup ./venv/bin/python app.py > data/app.log 2>&1 &
sleep 5; head -1 data/app.log

#!/bin/bash
# 一鍵啟動：./run.sh        （實體硬體：HW_MODE=auto ./run.sh）
cd "$(dirname "$0")"
[ -d venv ] || { python3 -m venv --system-site-packages venv && ./venv/bin/pip install -r requirements.txt; }
[ -f .env ] || cp .env.template .env
[ -f models/digit_cnn.onnx ] || ./venv/bin/python training/train_mnist.py
exec ./venv/bin/python app.py

#!/bin/bash
# 主网实盘 24小时监控脚本

set -a
source /etc/quant-sosofl/env.mainnet
set +a

cd /opt/quant-sosofl
mkdir -p reports_mainnet_live

LOG_FILE="reports_mainnet_live/live.log"
echo "[$(date)] === 主网实盘监控启动 ===" >> "$LOG_FILE"

while true; do
    python3 run_executor.py >> "$LOG_FILE" 2>&1
    echo "[$(date)] 循环完成" >> "$LOG_FILE"
    sleep 15
done
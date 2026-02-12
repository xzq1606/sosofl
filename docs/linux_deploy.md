# Ubuntu 部署与远程调试（推荐）

目标：把 QuantSoSoFl 跑在一台长期在线的 Linux 服务器上，支持 24×7 运行、可远程排障，并且便于后续切到 testnet live 下单验证。

## 服务器建议（最优默认）

- Ubuntu 24.04 LTS（或 22.04 LTS）
- 2 vCPU / 8GB RAM / 80GB SSD 起步
- 固定公网 IP（便于后续 IP 白名单与审计）
- 禁用休眠，开启 NTP 时间同步

## 安装步骤（/opt 部署）

1. 安装基础依赖

```bash
sudo apt update
sudo apt install -y git python3 python3-venv python3-pip
```

2. 拉取代码

```bash
sudo mkdir -p /opt/quant-sosofl
sudo chown -R $USER:$USER /opt/quant-sosofl
git clone <YOUR_REPO_URL> /opt/quant-sosofl
```

3. 初始化虚拟环境

```bash
cd /opt/quant-sosofl
bash scripts/bootstrap_ubuntu.sh
```

4. 配置环境变量（建议放 /etc）

```bash
sudo mkdir -p /etc/quant-sosofl
sudo cp /opt/quant-sosofl/deploy/env.example /etc/quant-sosofl/env
sudo chmod 600 /etc/quant-sosofl/env
sudo nano /etc/quant-sosofl/env
```

5. 安装 systemd 单元

```bash
sudo cp /opt/quant-sosofl/deploy/systemd/*.service /etc/systemd/system/
sudo cp /opt/quant-sosofl/deploy/systemd/*.timer /etc/systemd/system/
sudo systemctl daemon-reload
```

6. 启动服务与定时器

```bash
sudo systemctl enable --now quant-sosofl-supervisor.service
sudo systemctl enable --now quant-sosofl-auto-remediate.timer
sudo systemctl enable --now quant-sosofl-daily-status.timer
```

## 日常查看（远程调试核心命令）

- 查看 supervisor 日志：

```bash
sudo journalctl -u quant-sosofl-supervisor.service -n 200 --no-pager
sudo journalctl -u quant-sosofl-supervisor.service -f
```

- 查看定时器运行情况：

```bash
systemctl list-timers --all | grep quant-sosofl
```

- 查看业务侧产物：

```bash
tail -n 50 /opt/quant-sosofl/reports/alerts.jsonl
cat /opt/quant-sosofl/reports/daily_status_simple.md
```

## 远程调试方式（推荐）

- 使用 VS Code Remote - SSH 直接连到服务器目录 `/opt/quant-sosofl`
- 需要临时交互排障时，手动在 SSH 会话中运行：

```bash
cd /opt/quant-sosofl
. .venv/bin/activate
python tools/binance_connectivity_check.py --testnet --output-dir reports_testnet
python tools/testnet_live_smoke.py
```


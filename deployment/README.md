# Deployment Guide for QuantSoSoFl

This guide helps you deploy the `quant-sosofl` trading system to a Linux server (e.g., AWS EC2, DigitalOcean Droplet running Ubuntu 22.04+).

## Prerequisites

1.  **Server**: A Linux server (Ubuntu 22.04 LTS recommended).
    - AWS EC2: `t3.medium` or larger recommended.
    - Region: **Tokyo (ap-northeast-1)** for best Binance latency.
2.  **SSH Access**: You must be able to SSH into your server.

## Installation Steps

### 1. Upload Code
Upload the entire project folder to your server. You can use `scp` or `sftp`.

```bash
# Example (run from your local machine):
scp -r E:\quant-sosofl ubuntu@your-server-ip:~/quant-sosofl
```

### 2. Setup Environment
SSH into your server and run the setup script.

```bash
ssh ubuntu@your-server-ip
cd quant-sosofl

# Make the setup script executable
chmod +x deployment/setup_linux.sh

# Run setup (installs Python, venv, dependencies)
./deployment/setup_linux.sh
```

### 3. Configure Secrets
Provide Binance API credentials via environment variables (recommended) or a secrets file path.

```bash
export BINANCE_API_KEY="..."
export BINANCE_API_SECRET="..."

# Alternatively:
export BINANCE_SECRETS_FILE="/path/to/binance.json"
```
Format:
```json
{
  "BINANCE_API_KEY": "your_api_key",
  "BINANCE_API_SECRET": "your_api_secret"
}
```

If you run via `nohup` or `systemd`, prefer using an env file so the runtime context is consistent after reboots or restarts.

Example:
```bash
sudo install -m 600 -o root -g root /path/to/binance.json /etc/quant-sosofl/binance.json
sudo mkdir -p /etc/quant-sosofl
sudo tee /etc/quant-sosofl/env >/dev/null <<'EOF'
BINANCE_SECRETS_FILE=/etc/quant-sosofl/binance.json
OUTPUT_DIR=/var/lib/quant-sosofl/phase_e_current
EXECUTOR_MODE=LIVE
EOF

export QUANT_ENV_FILE=/etc/quant-sosofl/env
nohup ./deployment/scripts/autorun_24x7.sh > autorun.log 2>&1 &
```

### 4. Start the System
Use `nohup` or `tmux` to keep it running after you disconnect.

```bash
# Run the 24x7 autorun script
nohup ./deployment/scripts/autorun_24x7.sh > autorun.log 2>&1 &

# Check if it's running
tail -f autorun.log
```

## Maintenance

- **Logs**: Check `logs/` directory.
- **Alerts**: Check `reports/alerts.jsonl`.
- **Stop**: Find the process ID and kill it, or use `pkill -f autorun_24x7`.

## Troubleshooting

- **Python missing**: `sudo apt update && sudo apt install python3 python3-venv python3-pip`
- **bc missing** (for disk check): `sudo apt install bc`
- **jq missing** (for json parsing): `sudo apt install jq`

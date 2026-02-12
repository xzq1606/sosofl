#!/usr/bin/env bash
set -euo pipefail

repo_dir="/opt/quant-sosofl"
env_file="/etc/quant-sosofl/env"
output_dir="/var/lib/quant-sosofl"
venv_dir="/opt/quant-sosofl/.venv"
start_services="1"
backup_root="/var/backups/quant-sosofl"
backup_dir=""
did_backup="0"
did_deploy="0"

while [[ $# -gt 0 ]]; do
  case "$1" in
    --repo)
      repo_dir="$2"
      shift 2
      ;;
    --env-file)
      env_file="$2"
      shift 2
      ;;
    --output-dir)
      output_dir="$2"
      shift 2
      ;;
    --venv-dir)
      venv_dir="$2"
      shift 2
      ;;
    --no-start)
      start_services="0"
      shift 1
      ;;
    --backup-root)
      backup_root="$2"
      shift 2
      ;;
    *)
      echo "Usage: $0 [--repo <dir>] [--env-file <path>] [--output-dir <dir>] [--venv-dir <dir>] [--backup-root <dir>] [--no-start]" 1>&2
      exit 2
      ;;
  esac
done

if [[ $EUID -ne 0 ]]; then
  echo "ERROR: must run as root" 1>&2
  exit 2
fi

if [[ ! -d "$repo_dir" ]]; then
  echo "ERROR: repo_dir not found: $repo_dir" 1>&2
  exit 2
fi

stop_quant_services() {
  systemctl stop 'quant-sosofl-*.service' 2>/dev/null || true
  systemctl stop 'quant-sosofl-*.timer' 2>/dev/null || true
  sleep 2 || true
  pkill -f 'run_executor_loop' 2>/dev/null || true
  pkill -f 'tools\\.supervisor' 2>/dev/null || true
}

backup_state() {
  local ts
  ts="$(date +%Y%m%d%H%M%S)"
  backup_dir="$backup_root/$ts"
  mkdir -p "$backup_dir"
  mkdir -p "$backup_dir/etc_systemd"
  mkdir -p "$backup_dir/etc_quant"
  if [[ -f "$env_file" ]]; then
    cp -a "$env_file" "$backup_dir/etc_quant/env"
  fi
  cp -a /etc/systemd/system/quant-sosofl-*.service "$backup_dir/etc_systemd/" 2>/dev/null || true
  cp -a /etc/systemd/system/quant-sosofl-*.timer "$backup_dir/etc_systemd/" 2>/dev/null || true
  did_backup="1"
  echo "BACKUP_DIR=$backup_dir"
}

rollback() {
  if [[ "$did_backup" != "1" ]]; then
    return 0
  fi
  echo "Rolling back..."
  stop_quant_services
  if [[ -f "$backup_dir/etc_quant/env" ]]; then
    mkdir -p "$(dirname "$env_file")"
    cp -a "$backup_dir/etc_quant/env" "$env_file"
  fi
  shopt -s nullglob
  local svc_files=("$backup_dir"/etc_systemd/quant-sosofl-*.service)
  if (( ${#svc_files[@]} )); then
    cp -a "${svc_files[@]}" /etc/systemd/system/
  fi
  local timer_files=("$backup_dir"/etc_systemd/quant-sosofl-*.timer)
  if (( ${#timer_files[@]} )); then
    cp -a "${timer_files[@]}" /etc/systemd/system/
  fi
  shopt -u nullglob
  systemctl daemon-reload || true
  if [[ "$start_services" == "1" ]]; then
    systemctl restart quant-sosofl-supervisor.service || true
    systemctl start quant-sosofl-daily-status.timer 2>/dev/null || true
    systemctl start quant-sosofl-auto-remediate.timer 2>/dev/null || true
    systemctl start quant-sosofl-binance-change-watch.timer 2>/dev/null || true
    systemctl start quant-sosofl-testnet-smoke.timer 2>/dev/null || true
  fi
  echo "Rollback complete"
}

on_error() {
  echo "ERROR: bootstrap failed" 1>&2
  rollback
}

trap on_error ERR

backup_state

mkdir -p "$(dirname "$env_file")"
mkdir -p "$output_dir"
chmod 700 "$output_dir" || true

set_env_kv() {
  local k v
  k="$1"
  v="$2"
  if [[ -f "$env_file" ]] && grep -q "^${k}=" "$env_file"; then
    sed -i "s|^${k}=.*|${k}=${v}|" "$env_file"
  else
    echo "${k}=${v}" >> "$env_file"
  fi
}

if [[ "$output_dir" != "$repo_dir/reports" ]]; then
  mkdir -p "$repo_dir"
  if [[ -e "$repo_dir/reports" && ! -L "$repo_dir/reports" ]]; then
    mv "$repo_dir/reports" "$repo_dir/reports.bak.$(date +%Y%m%d%H%M%S)" || true
  fi
  ln -sfn "$output_dir" "$repo_dir/reports"
fi

if [[ ! -f "$env_file" ]]; then
  if [[ -f "$repo_dir/deploy/systemd/env.example" ]]; then
    cp -f "$repo_dir/deploy/systemd/env.example" "$env_file"
  elif [[ -f "$repo_dir/deploy/env.example" ]]; then
    cp -f "$repo_dir/deploy/env.example" "$env_file"
  else
    echo "ERROR: missing env template in repo" 1>&2
    exit 2
  fi
  chmod 600 "$env_file" || true
fi

set_env_kv "OUTPUT_DIR" "$output_dir"
set_env_kv "OUTPUT_DIR_STRICT" "1"
set_env_kv "LOCK_DIR" "$output_dir"

if [[ "$start_services" == "1" ]]; then
  stop_quant_services
fi

python_bin=""
if [[ -x "$repo_dir/.venv/bin/python" ]]; then
  python_bin="$repo_dir/.venv/bin/python"
elif [[ -x "$venv_dir/bin/python" ]]; then
  python_bin="$venv_dir/bin/python"
else
  if command -v python3 >/dev/null 2>&1; then
    python3 -m venv "$venv_dir"
    python_bin="$venv_dir/bin/python"
  else
    echo "ERROR: python3 not found" 1>&2
    exit 2
  fi
fi

compute_content_hash() {
  if [[ -n "${python_bin:-}" ]]; then
    local py_hash
    py_hash="$("$python_bin" -m tools.repo_fingerprint --repo-dir "$repo_dir" 2>/dev/null || true)"
    py_hash="$(echo "$py_hash" | head -n 1 | tr -d '\r' | tr -d ' ')"
    if [[ -n "$py_hash" ]]; then
      echo "$py_hash"
      return 0
    fi
  fi
  if ! command -v sha256sum >/dev/null 2>&1; then
    echo "unknown"
    return 0
  fi
  local tmp
  tmp="$(mktemp)"
  find "$repo_dir" -maxdepth 3 -type f \( \
    -name '*.py' -o \
    -path "$repo_dir/deploy/systemd/*" -o \
    -path "$repo_dir/scripts/*" -o \
    -name 'requirements.txt' \
  \) -print0 \
    | sort -z \
    | xargs -0 sha256sum >"$tmp" 2>/dev/null || true
  if [[ ! -s "$tmp" ]]; then
    rm -f "$tmp"
    echo "unknown"
    return 0
  fi
  sha256sum "$tmp" | awk '{print $1}'
  rm -f "$tmp"
}

generate_build_info() {
  local version ts git_hash content_hash deployed_by hostname env_hash req_hash
  version="$(date +%Y%m%d%H%M%S)"
  ts="$(date -Iseconds)"
  deployed_by="${SUDO_USER:-${USER:-unknown}}"
  hostname="$(hostname 2>/dev/null || echo unknown)"
  if command -v git >/dev/null 2>&1 && [[ -d "$repo_dir/.git" ]]; then
    git_hash="$(cd "$repo_dir" && git rev-parse --short HEAD 2>/dev/null || echo unknown)"
  else
    git_hash="unknown"
  fi
  content_hash="$(compute_content_hash)"
  env_hash="unknown"
  if command -v sha256sum >/dev/null 2>&1 && [[ -f "$env_file" ]]; then
    env_hash="$(sha256sum "$env_file" | awk '{print $1}' || echo unknown)"
  fi
  req_hash="unknown"
  if command -v sha256sum >/dev/null 2>&1 && [[ -f "$repo_dir/requirements.txt" ]]; then
    req_hash="$(sha256sum "$repo_dir/requirements.txt" | awk '{print $1}' || echo unknown)"
  fi
  cat >"$repo_dir/build_info.json" <<EOF
{
  "version": "$version",
  "git_hash": "$git_hash",
  "content_hash": "$content_hash",
  "deploy_ts": "$ts",
  "deployed_by": "$deployed_by",
  "hostname": "$hostname",
  "output_dir": "$output_dir",
  "env_file": "$env_file",
  "env_hash": "$env_hash",
  "requirements_hash": "$req_hash"
}
EOF
  cp -f "$repo_dir/build_info.json" "$output_dir/build_info.json" 2>/dev/null || true
}

"$python_bin" -m pip install -U pip >/dev/null
if [[ -f "$repo_dir/requirements.txt" ]]; then
  "$python_bin" -m pip install -r "$repo_dir/requirements.txt"
fi

generate_build_info

systemd_dir="/etc/systemd/system"
install -m 0644 "$repo_dir/deploy/systemd/"*.service "$systemd_dir/"
install -m 0644 "$repo_dir/deploy/systemd/"*.timer "$systemd_dir/"
did_deploy="1"

if [[ -d "$repo_dir/deploy/logrotate" ]]; then
  if [[ -d "/etc/logrotate.d" ]]; then
    install -m 0644 "$repo_dir/deploy/logrotate/quant-sosofl" "/etc/logrotate.d/quant-sosofl" || true
  fi
fi

systemctl daemon-reload

systemctl enable quant-sosofl-supervisor.service
systemctl enable quant-sosofl-daily-status.timer
systemctl enable quant-sosofl-auto-remediate.timer
systemctl enable quant-sosofl-binance-change-watch.timer
systemctl enable quant-sosofl-testnet-smoke.timer || true

if [[ "$start_services" == "1" ]]; then
  systemctl restart quant-sosofl-supervisor.service
  systemctl start quant-sosofl-daily-status.timer
  systemctl start quant-sosofl-auto-remediate.timer
  systemctl start quant-sosofl-binance-change-watch.timer
  systemctl start quant-sosofl-testnet-smoke.timer || true
fi

cd "$repo_dir"
OUTPUT_DIR="$output_dir" OUTPUT_DIR_STRICT=1 LOCK_DIR="$output_dir" "$python_bin" tools/qa_check.py

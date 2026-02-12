#!/usr/bin/env bash
set -euo pipefail

release_id="${1:?release_id}"
zip_path="${2:?zip_path}"
sha_path="${3:?sha256sum_path}"
build_info_path="${4:?build_info_path}"
enable_phasee_timers="${ENABLE_PHASEE_TIMERS:-0}"
start_phasee_timers="${START_PHASEE_TIMERS:-0}"

base="/opt/quant-sosofl_releases/${release_id}"
repo="${base}/repo"

mkdir -p "${base}"
rm -rf "${repo}"
mkdir -p "${repo}"

prev_target="$(readlink -f /opt/quant-sosofl 2>/dev/null || true)"
prev_ts="$(date +%Y%m%d_%H%M%S)"
prev_link="/opt/quant-sosofl_prev_${prev_ts}"
if [ -n "${prev_target}" ] && [ -e "${prev_target}" ]; then
  ln -sfn "${prev_target}" "${prev_link}"
fi

rollback() {
  if [ -n "${prev_target}" ] && [ -e "${prev_target}" ]; then
    ln -sfn "${prev_target}" /opt/quant-sosofl
    systemd_dir="/etc/systemd/system"
    if [ -d "${systemd_dir}" ]; then
      install -m 0644 "${prev_target}/deploy/systemd/"*.service "${systemd_dir}/" 2>/dev/null || true
      install -m 0644 "${prev_target}/deploy/systemd/"*.timer "${systemd_dir}/" 2>/dev/null || true
      systemctl daemon-reload 2>/dev/null || true
    fi
    echo "ROLLED_BACK to ${prev_target}" >&2
  else
    echo "ROLLBACK_SKIPPED prev_target_missing=${prev_target}" >&2
  fi
}

trap 'code=$?; if [ "$code" != "0" ]; then rollback; fi; exit "$code"' ERR

python_bin="${PYTHON_BIN:-}"
if [ -z "${python_bin}" ] && [ -n "${prev_target}" ] && [ -e "${prev_target}/.venv/bin/python" ]; then
  python_bin="${prev_target}/.venv/bin/python"
fi
if [ -z "${python_bin}" ]; then
  python_bin="/opt/quant-sosofl/.venv/bin/python"
fi
if [ ! -x "${python_bin}" ]; then
  python_bin="$(ls -1d /opt/quant-sosofl_prev_*/.venv/bin/python 2>/dev/null | tail -n 1 || true)"
fi
if [ -z "${python_bin}" ] || [ ! -x "${python_bin}" ]; then
  echo "missing python venv: set PYTHON_BIN or ensure a working .venv/bin/python exists" >&2
  exit 2
fi

"${python_bin}" -m zipfile -e "${zip_path}" "${repo}"

cp -f "${sha_path}" "${repo}/sha256sum.txt"
cp -f "${build_info_path}" "${repo}/build_info.json"

_resolve_reuse_target() {
  local p="$1"
  local repo_real="$2"
  local raw=""
  local resolved=""

  if [ -L "${p}" ]; then
    raw="$(readlink "${p}" 2>/dev/null || true)"
    case "${raw}" in
      /opt/quant-sosofl|/opt/quant-sosofl/*) return 0 ;;
    esac
  fi

  resolved="$(readlink -f "${p}" 2>/dev/null || true)"
  if [ -z "${resolved}" ] || [ ! -d "${resolved}" ]; then
    return 0
  fi
  case "${resolved}" in
    /opt/quant-sosofl/*) return 0 ;;
  esac
  case "${resolved}" in
    "${repo_real}"/*) return 0 ;;
  esac
  echo "${resolved}"
}

repo_real="$(readlink -f "${repo}" 2>/dev/null || true)"
if [ -z "${repo_real}" ]; then
  repo_real="${repo}"
fi

if [ -n "${prev_target}" ] && [ -e "${prev_target}" ] && [ ! -e "${repo}/.venv" ]; then
  python_venv_guess="$(dirname "$(dirname "${python_bin}")")"
  reuse_venv="$(_resolve_reuse_target "${python_venv_guess}" "${repo_real}")"
  if [ -z "${reuse_venv:-}" ]; then
    reuse_venv="$(_resolve_reuse_target "${prev_target}/.venv" "${repo_real}")"
  fi
  if [ -n "${reuse_venv:-}" ]; then
    ln -sfn "${reuse_venv}" "${repo}/.venv"
  fi
fi
if [ -n "${prev_target}" ] && [ -e "${prev_target}" ] && [ ! -e "${repo}/secrets" ]; then
  reuse_secrets="$(_resolve_reuse_target "${prev_target}/secrets" "${repo_real}")"
  if [ -n "${reuse_secrets:-}" ]; then
    ln -sfn "${reuse_secrets}" "${repo}/secrets"
  fi
fi

ln -sfn "${repo}" /opt/quant-sosofl

report_dir="/var/lib/quant-sosofl/phase_e_current/daily_reports"
mkdir -p "${report_dir}"
cp -f /opt/quant-sosofl/build_info.json /var/lib/quant-sosofl/phase_e_current/build_info.json 2>/dev/null || true
PYTHONPATH=/opt/quant-sosofl "${python_bin}" -m tools.release_verify \
  --repo-dir /opt/quant-sosofl \
  --sha256sum /opt/quant-sosofl/sha256sum.txt \
  --write-report "${report_dir}/release_verify_${release_id}.json"

contract_timer_report="${report_dir}/phasee_contract_timer_check_${release_id}.json"
set +e
PYTHONPATH=/opt/quant-sosofl "${python_bin}" -m tools.phasee_contract_timer_check >"${contract_timer_report}"
ct_rc="$?"
set -e
if [ "${ct_rc}" != "0" ]; then
  echo "CONTRACT_TIMER_CHECK_FAIL report=${contract_timer_report}" >&2
  exit "${ct_rc}"
fi

systemd_dir="/etc/systemd/system"
if [ -d "${systemd_dir}" ]; then
  install -m 0644 /opt/quant-sosofl/deploy/systemd/*.service "${systemd_dir}/" 2>/dev/null || true
  install -m 0644 /opt/quant-sosofl/deploy/systemd/*.timer "${systemd_dir}/" 2>/dev/null || true
  systemctl daemon-reload 2>/dev/null || true
  if [ "${enable_phasee_timers}" = "1" ] || [ "${start_phasee_timers}" = "1" ]; then
    systemctl disable --now quant-sosofl-phasee-plan-publish.timer quant-sosofl-phasee-strategy-refresh.timer 2>/dev/null || true
  fi
  if [ "${enable_phasee_timers}" = "1" ]; then
    systemctl enable \
      quant-sosofl-phasee-alert-notifier.timer \
      quant-sosofl-phasee-auto-remediate.timer \
      quant-sosofl-phasee-auto-rollback.timer \
      quant-sosofl-phasee-auto-upgrade.timer \
      quant-sosofl-phasee-capital-readiness.timer \
      quant-sosofl-phasee-cost-deviation-report.timer \
      quant-sosofl-phasee-daily-attribution.timer \
      quant-sosofl-phasee-daily-gate.timer \
      quant-sosofl-phasee-daily-status.timer \
      quant-sosofl-phasee-error-budget.timer \
      quant-sosofl-phasee-multi-symbol-evidence.timer \
      quant-sosofl-phasee-official-alignment.timer \
      quant-sosofl-phasee-overlay-calibration.timer \
      quant-sosofl-phasee-pipeline-controller.timer \
      quant-sosofl-phasee-production-gate.timer \
      quant-sosofl-phasee-production-gate-evidence.timer \
      quant-sosofl-phasee-profitability-soft-gate.timer \
      quant-sosofl-phasee-status-snapshot.timer \
      quant-sosofl-phasee-unattended-ops-check.timer \
      quant-sosofl-phasee-weekly-profit-review.timer \
      2>/dev/null || true
  fi
  if [ "${start_phasee_timers}" = "1" ]; then
    systemctl start \
      quant-sosofl-phasee-alert-notifier.timer \
      quant-sosofl-phasee-auto-remediate.timer \
      quant-sosofl-phasee-auto-rollback.timer \
      quant-sosofl-phasee-auto-upgrade.timer \
      quant-sosofl-phasee-capital-readiness.timer \
      quant-sosofl-phasee-cost-deviation-report.timer \
      quant-sosofl-phasee-daily-attribution.timer \
      quant-sosofl-phasee-daily-gate.timer \
      quant-sosofl-phasee-daily-status.timer \
      quant-sosofl-phasee-error-budget.timer \
      quant-sosofl-phasee-multi-symbol-evidence.timer \
      quant-sosofl-phasee-official-alignment.timer \
      quant-sosofl-phasee-overlay-calibration.timer \
      quant-sosofl-phasee-pipeline-controller.timer \
      quant-sosofl-phasee-production-gate.timer \
      quant-sosofl-phasee-production-gate-evidence.timer \
      quant-sosofl-phasee-profitability-soft-gate.timer \
      quant-sosofl-phasee-status-snapshot.timer \
      quant-sosofl-phasee-unattended-ops-check.timer \
      quant-sosofl-phasee-weekly-profit-review.timer \
      2>/dev/null || true
  fi
fi

evidence_dir="/var/lib/quant-sosofl/phase_e_current/evidence/releases"
mkdir -p "${evidence_dir}"
PYTHONPATH=/opt/quant-sosofl "${python_bin}" -m tools.release_evidence \
  --repo-dir /opt/quant-sosofl \
  --write "${evidence_dir}/release_evidence_${release_id}.json" \
  --release-id "${release_id}"

bundle_json="${report_dir}/oneclick_bundle_release_${release_id}.json"
bundle_txt="${report_dir}/oneclick_bundle_release_${release_id}.txt"
set +e
PYTHONPATH=/opt/quant-sosofl "${python_bin}" -m tools.oneclick_bundle --output-dir /var/lib/quant-sosofl/phase_e_current --format json >"${bundle_json}"
PYTHONPATH=/opt/quant-sosofl "${python_bin}" -m tools.oneclick_bundle --output-dir /var/lib/quant-sosofl/phase_e_current --format text >"${bundle_txt}"
set -e

echo "DEPLOY_OK release_id=${release_id} prev_link=${prev_link} current=$(readlink -f /opt/quant-sosofl)"

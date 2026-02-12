#!/usr/bin/env bash
set -euo pipefail

prev_path="${1:?prev_path}"

if [ ! -e "${prev_path}" ]; then
  echo "missing prev_path=${prev_path}" >&2
  exit 2
fi

target="$(readlink -f "${prev_path}")"
ln -sfn "${target}" /opt/quant-sosofl

echo "ROLLBACK_OK current=$(readlink -f /opt/quant-sosofl)"

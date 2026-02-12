#!/usr/bin/env bash
set -euo pipefail

repo_dir="${1:?repo_dir}"
relpaths_file="${2:?relpaths_file}"
out_file="${3:?out_file}"

cd "$repo_dir"

tmp_in="$(mktemp)"
tr -d '\r' < "$relpaths_file" > "$tmp_in"

rm -f "$out_file"
while IFS= read -r rel; do
  if [ -z "${rel:-}" ]; then
    continue
  fi
  if [ ! -f "$rel" ]; then
    printf '%s  %s\n' "missing" "$rel" >> "$out_file"
    continue
  fi
  h="$(sha256sum "$rel" | cut -d' ' -f1)"
  printf '%s  %s\n' "$h" "$rel" >> "$out_file"
done < "$tmp_in"

rm -f "$tmp_in"

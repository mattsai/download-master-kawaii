#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
APP_VARIANT="${APP_VARIANT:-private}"

export PATH="${HOME}/.local/bin:${PATH}"

if [ -n "${HTTP_PROXY:-}" ] && [ -z "${HTTPS_PROXY:-}" ]; then
  export HTTPS_PROXY="${HTTP_PROXY}"
fi
if [ -n "${http_proxy:-}" ] && [ -z "${https_proxy:-}" ]; then
  export https_proxy="${http_proxy}"
fi

python3 "${SCRIPT_DIR}/write_build_variant.py" "${APP_VARIANT}"

cd "${REPO_ROOT}"
buildozer android debug

APK_PATH="$(find "${REPO_ROOT}/bin" -maxdepth 1 -type f -name 'downloadvisualalt-*-debug.apk' ! -name '*patched.apk' -printf '%T@ %p\n' | sort -n | tail -n 1 | cut -d' ' -f2-)"
if [ -z "${APK_PATH}" ]; then
  echo "Could not find the expected debug APK in ${REPO_ROOT}/bin" >&2
  exit 1
fi
VARIANT_ALIAS="${REPO_ROOT}/bin/downloadvisualalt-${APP_VARIANT}-latest.apk"
cp "${APK_PATH}" "${VARIANT_ALIAS}"
echo "Variant APK copied to ${VARIANT_ALIAS}"

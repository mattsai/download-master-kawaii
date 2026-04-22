#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"

bash "${SCRIPT_DIR}/prepare_android_16kb_build.sh"

cd "${REPO_ROOT}"
buildozer android debug

APK_PATH="$(find "${REPO_ROOT}/bin" -maxdepth 1 -name '*.apk' | sort | tail -n 1)"
python3 "${SCRIPT_DIR}/verify_apk_16kb.py" "${APK_PATH}"

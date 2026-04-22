#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"

export PATH="${HOME}/.local/bin:${PATH}"

if [ -n "${HTTP_PROXY:-}" ] && [ -z "${HTTPS_PROXY:-}" ]; then
  export HTTPS_PROXY="${HTTP_PROXY}"
fi
if [ -n "${http_proxy:-}" ] && [ -z "${https_proxy:-}" ]; then
  export https_proxy="${http_proxy}"
fi

bash "${SCRIPT_DIR}/prepare_android_16kb_build.sh"

cd "${REPO_ROOT}"
buildozer android debug
bash "${SCRIPT_DIR}/stage_android_ffmpeg.sh"
buildozer android debug

APK_PATH="$(find "${REPO_ROOT}/bin" -maxdepth 1 -name '*.apk' | sort | tail -n 1)"
python3 "${SCRIPT_DIR}/verify_apk_16kb.py" "${APK_PATH}"
python3 - "${APK_PATH}" <<'PY'
import io
import sys
import tarfile
import zipfile

apk_path = sys.argv[1]
required = {
    "android_bins/arm64-v8a/ffmpeg.bin",
    "android_bins/arm64-v8a/ffprobe.bin",
    "android_bins/armeabi-v7a/ffmpeg.bin",
    "android_bins/armeabi-v7a/ffprobe.bin",
}

with zipfile.ZipFile(apk_path) as archive:
    data = archive.read("assets/private.tar")
with tarfile.open(fileobj=io.BytesIO(data)) as bundle:
    names = set(bundle.getnames())

missing = sorted(required - names)
if missing:
    raise SystemExit("APK is missing bundled FFmpeg files:\n" + "\n".join(missing))

print("APK includes bundled FFmpeg binaries for arm64-v8a and armeabi-v7a")
PY

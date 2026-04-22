#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
BUILD_ROOT="${BUILD_ROOT:-/home/alosorio/apk-build-download-python-visual/.buildozer/android/platform/build-arm64-v8a_armeabi-v7a/build/other_builds/ffmpeg}"
ABIS=("arm64-v8a" "armeabi-v7a")

for abi in "${ABIS[@]}"; do
  source_dir="${BUILD_ROOT}/${abi}__ndk_target_21/ffmpeg/bin"
  target_dir="${REPO_ROOT}/android_bins/${abi}"

  if [ ! -x "${source_dir}/ffmpeg" ] || [ ! -x "${source_dir}/ffprobe" ]; then
    echo "Missing built FFmpeg binaries for ${abi} in ${source_dir}" >&2
    exit 1
  fi

  mkdir -p "${target_dir}"
  install -m 755 "${source_dir}/ffmpeg" "${target_dir}/ffmpeg.bin"
  install -m 755 "${source_dir}/ffprobe" "${target_dir}/ffprobe.bin"
done

find "${REPO_ROOT}/android_bins" -maxdepth 2 -type f -name '*.bin' -print

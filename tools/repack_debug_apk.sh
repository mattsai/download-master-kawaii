#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
INPUT_APK="${1:-${REPO_ROOT}/downloadvisualalt-debug.apk}"
OUTPUT_APK="${2:-${REPO_ROOT}/downloadvisualalt-debug-fixed.apk}"
WORK_ROOT="${REPO_ROOT}/apk_repack"
PRIVATE_TREE="${WORK_ROOT}/private_tree"
PATCH_DIR="${WORK_ROOT}/patch"
MODIFIED_APK="${WORK_ROOT}/modified.apk"

ZIPALIGN="$(find "${HOME}/.buildozer/android/platform/android-sdk" -path '*/build-tools/*/zipalign' | head -n 1)"
APKSIGNER="$(find "${HOME}/.buildozer/android/platform/android-sdk" -path '*/build-tools/*/apksigner' | head -n 1)"
DEBUG_KEYSTORE="${HOME}/.android/debug.keystore"
HOSTPYTHON="$(find /home/alosorio/apk-build-download-python-visual/.buildozer \
  -path '*hostpython3/native-build/root/usr/local/bin/python3' \
  -type f | head -n 1)"

if [[ -z "${PYTHON_BIN:-}" ]]; then
  if [[ -n "${HOSTPYTHON}" ]]; then
    PYTHON_BIN="${HOSTPYTHON}"
  elif command -v python3.11 >/dev/null 2>&1; then
    PYTHON_BIN="$(command -v python3.11)"
  elif [[ -x "/mnt/c/Users/Alvaro Narmer/AppData/Local/Programs/Python/Python311/python.exe" ]]; then
    PYTHON_BIN="/mnt/c/Users/Alvaro Narmer/AppData/Local/Programs/Python/Python311/python.exe"
  else
    PYTHON_BIN="$(command -v python3)"
  fi
fi

rm -rf "${WORK_ROOT}"
trap 'rm -rf "${WORK_ROOT}"' EXIT
mkdir -p "${PRIVATE_TREE}" "${PATCH_DIR}/assets"

export REPO_ROOT INPUT_APK PRIVATE_TREE PATCH_DIR
if [[ "${PYTHON_BIN}" == /mnt/c/* ]]; then
  export WSLENV="REPO_ROOT/p:INPUT_APK/p:PRIVATE_TREE/p:PATCH_DIR/p:${WSLENV:-}"
fi

"${PYTHON_BIN}" - <<'PY'
from pathlib import Path
from datetime import datetime, timezone
import io
import os
import py_compile
import shutil
import tarfile
import zipfile

repo = Path(os.environ["REPO_ROOT"])
input_apk = Path(os.environ["INPUT_APK"])
private_tree = Path(os.environ["PRIVATE_TREE"])
patch_dir = Path(os.environ["PATCH_DIR"])

with zipfile.ZipFile(input_apk) as source_zip:
    private_bytes = source_zip.read("assets/private.tar")

with tarfile.open(fileobj=io.BytesIO(private_bytes)) as private_tar:
    private_tar.extractall(private_tree)

for relative_path in [
    "README_android.md",
    "README_usage.md",
    "history.json",
    "requirements.txt",
    "src/app_tmp.pyc",
    "src/history.json",
    "src/sess.txt",
]:
    target = private_tree / relative_path
    if target.exists():
        target.unlink()

android_bins_source = repo / "android_bins"
if android_bins_source.exists():
    shutil.copytree(android_bins_source, private_tree / "android_bins", dirs_exist_ok=True)

ui_assets_source = repo / "ui_assets"
if ui_assets_source.exists():
    shutil.copytree(ui_assets_source, private_tree / "ui_assets", dirs_exist_ok=True)

for source_name, relative_path in [
    ("launcher_mdpi.png", "res/drawable-mdpi-v4/ic_launcher.png"),
    ("launcher_hdpi.png", "res/drawable-hdpi-v4/ic_launcher.png"),
    ("launcher_xhdpi.png", "res/drawable-xhdpi-v4/ic_launcher.png"),
    ("launcher_xxhdpi.png", "res/drawable-xxhdpi-v4/ic_launcher.png"),
    ("launcher_mipmap.png", "res/mipmap/icon.png"),
]:
    source = repo / "ui_assets" / source_name
    if source.exists():
        target = patch_dir / relative_path
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)

for source_path, output_path in [
    (repo / "main.py", private_tree / "main.pyc"),
    (repo / "src" / "build_variant.py", private_tree / "build_variant.pyc"),
    (repo / "src" / "app.py", private_tree / "app.pyc"),
    (repo / "src" / "android_app.py", private_tree / "android_app.pyc"),
    (repo / "src" / "download_core.py", private_tree / "download_core.pyc"),
    (repo / "src" / "i18n.py", private_tree / "i18n.pyc"),
    (repo / "src" / "vault_index.py", private_tree / "vault_index.pyc"),
    (repo / "src" / "vault_crypto.py", private_tree / "vault_crypto.pyc"),
    (repo / "src" / "vault_streaming.py", private_tree / "vault_streaming.pyc"),
    (repo / "src" / "__init__.py", private_tree / "src" / "__init__.pyc"),
    (repo / "src" / "build_variant.py", private_tree / "src" / "build_variant.pyc"),
    (repo / "src" / "app.py", private_tree / "src" / "app.pyc"),
    (repo / "src" / "android_app.py", private_tree / "src" / "android_app.pyc"),
    (repo / "src" / "download_core.py", private_tree / "src" / "download_core.pyc"),
    (repo / "src" / "i18n.py", private_tree / "src" / "i18n.pyc"),
    (repo / "src" / "vault_index.py", private_tree / "src" / "vault_index.pyc"),
    (repo / "src" / "vault_crypto.py", private_tree / "src" / "vault_crypto.pyc"),
    (repo / "src" / "vault_streaming.py", private_tree / "src" / "vault_streaming.pyc"),
]:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    py_compile.compile(str(source_path), cfile=str(output_path), doraise=True)

variant_config = repo / "build_variant.json"
if variant_config.exists():
    shutil.copy2(variant_config, private_tree / "build_variant.json")

# Force python-for-android to refresh the private tree on upgrade installs.
(private_tree / "private.version").write_text(
    datetime.now(timezone.utc).isoformat(),
    encoding="utf-8",
)

with tarfile.open(patch_dir / "assets" / "private.tar", "w:gz") as rebuilt_tar:
    for path in sorted(private_tree.rglob("*")):
        rebuilt_tar.add(path, arcname=path.relative_to(private_tree).as_posix(), recursive=False)
PY

cp "${INPUT_APK}" "${MODIFIED_APK}"
zip -q -d "${MODIFIED_APK}" \
  "META-INF/*.RSA" \
  "META-INF/*.SF" \
  "META-INF/MANIFEST.MF" \
  "res/drawable-mdpi-v4/ic_launcher.png" \
  "res/drawable-hdpi-v4/ic_launcher.png" \
  "res/drawable-xhdpi-v4/ic_launcher.png" \
  "res/drawable-xxhdpi-v4/ic_launcher.png" \
  "res/mipmap/icon.png" \
  "META-INF/com/android/build/gradle/app-metadata.properties" >/dev/null || true
pushd "${PATCH_DIR}" >/dev/null
zip -q "${MODIFIED_APK}" "assets/private.tar"
if [[ -d "res" ]]; then
  zip -q -r "${MODIFIED_APK}" "res"
fi
popd >/dev/null

"${ZIPALIGN}" -P 16 -f -v 4 "${MODIFIED_APK}" "${WORK_ROOT}/aligned.apk"
"${APKSIGNER}" sign \
  --ks "${DEBUG_KEYSTORE}" \
  --ks-key-alias androiddebugkey \
  --ks-pass pass:android \
  --key-pass pass:android \
  --out "${OUTPUT_APK}" \
  "${WORK_ROOT}/aligned.apk"

"${APKSIGNER}" verify --verbose --print-certs "${OUTPUT_APK}"

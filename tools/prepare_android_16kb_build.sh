#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
BUILD_ROOT="${P4A_BUILD_ROOT:-${HOME}/apk-build-download-python-visual/.buildozer}"
PLATFORM_DIR="${BUILD_ROOT}/android/platform"
P4A_DIR="${PLATFORM_DIR}/python-for-android"
BUILD_DIR="${PLATFORM_DIR}/build-arm64-v8a_armeabi-v7a"
CACHE_ROOT="${P4A_CACHE_ROOT:-${HOME}/apk-build-download-python-visual/.buildozer/android/platform}"

mkdir -p "${PLATFORM_DIR}"

if [[ ! -d "${P4A_DIR}" ]]; then
  if [[ -d "${CACHE_ROOT}/python-for-android" && "${CACHE_ROOT}" != "${PLATFORM_DIR}" ]]; then
    cp -a "${CACHE_ROOT}/python-for-android" "${P4A_DIR}"
  else
    echo "Missing cached python-for-android source at ${CACHE_ROOT}/python-for-android" >&2
    exit 1
  fi
fi

if [[ ! -d "${BUILD_DIR}" ]]; then
  if [[ -d "${CACHE_ROOT}/build-arm64-v8a_armeabi-v7a" && "${CACHE_ROOT}" != "${PLATFORM_DIR}" ]]; then
    cp -a "${CACHE_ROOT}/build-arm64-v8a_armeabi-v7a" "${BUILD_DIR}"
  else
    mkdir -p "${BUILD_DIR}"
  fi
fi

export P4A_DIR BUILD_DIR
python3 - <<'PY'
import os
import re
import shutil
from pathlib import Path

p4a_dir = Path(os.environ["P4A_DIR"])

p4a_archs = p4a_dir / "pythonforandroid" / "archs.py"
text = p4a_archs.read_text(encoding="utf-8")

marker = "    PAGE_SIZE_16KB_LINKER_FLAGS = [\n        '-Wl,-z,max-page-size=16384',\n        '-Wl,-z,common-page-size=16384',\n    ]\n\n"
text = re.sub(
    r"^[ \t]*PAGE_SIZE_16KB_LINKER_FLAGS = \[\n[ \t]*'-Wl,-z,max-page-size=16384',\n[ \t]*'-Wl,-z,common-page-size=16384',\n[ \t]*\]\n\n",
    marker,
    text,
    flags=re.MULTILINE,
)
if "PAGE_SIZE_16KB_LINKER_FLAGS" not in text:
    anchor = "    common_cppflags = [\n        '-DANDROID',\n        '-I{ctx.ndk.sysroot_include_dir}',\n        '-I{python_includes}',\n    ]\n\n"
    text = text.replace(anchor, anchor + marker)

common_ldflags_old = "    common_ldflags = ['-L{ctx_libs_dir}']\n"
common_ldflags_new = "    common_ldflags = ['-L{ctx_libs_dir}', *PAGE_SIZE_16KB_LINKER_FLAGS]\n"
text = text.replace(common_ldflags_old, common_ldflags_new)

common_ldshared_old = "    common_ldshared = [\n        '-pthread',\n        '-shared',\n        '-Wl,-O1',\n        '-Wl,-Bsymbolic-functions',\n    ]\n"
common_ldshared_new = "    common_ldshared = [\n        '-pthread',\n        '-shared',\n        '-Wl,-O1',\n        '-Wl,-Bsymbolic-functions',\n        *PAGE_SIZE_16KB_LINKER_FLAGS,\n    ]\n"
text = text.replace(common_ldshared_old, common_ldshared_new)

p4a_archs.write_text(text, encoding="utf-8")

sdl_application_mk = p4a_dir / "pythonforandroid" / "bootstraps" / "sdl2" / "build" / "jni" / "Application.mk"
sdl_text = sdl_application_mk.read_text(encoding="utf-8")
app_ldflags = "APP_LDFLAGS += -Wl,-z,max-page-size=16384 -Wl,-z,common-page-size=16384\n"
if "APP_LDFLAGS +=" not in sdl_text:
    sdl_text = sdl_text.rstrip() + "\n" + app_ldflags
    sdl_application_mk.write_text(sdl_text, encoding="utf-8")

sqlite_mk = p4a_dir / "pythonforandroid" / "recipes" / "sqlite3" / "Android.mk"
sqlite_text = sqlite_mk.read_text(encoding="utf-8")
sqlite_ldflags = "LOCAL_LDFLAGS += -Wl,-z,max-page-size=16384 -Wl,-z,common-page-size=16384\n"
if "LOCAL_LDFLAGS +=" not in sqlite_text:
    sqlite_text = sqlite_text.replace(
        "LOCAL_CFLAGS := -DSQLITE_ENABLE_FTS4 -D_FILE_OFFSET_BITS=32 -DSQLITE_ENABLE_JSON1\n",
        "LOCAL_CFLAGS := -DSQLITE_ENABLE_FTS4 -D_FILE_OFFSET_BITS=32 -DSQLITE_ENABLE_JSON1\n"
        + sqlite_ldflags,
    )
    sqlite_mk.write_text(sqlite_text, encoding="utf-8")

build_dir = Path(os.environ["BUILD_DIR"])
for child in ["build", "dists"]:
    shutil.rmtree(build_dir / child, ignore_errors=True)
PY

#!/usr/bin/env bash
set -euo pipefail

TMP_DIR="$(mktemp -d)"
trap 'rm -rf "${TMP_DIR}"' EXIT

cat > "${TMP_DIR}/test.c" <<'EOF'
int test_value(void) { return 42; }
EOF

NDK="${HOME}/.buildozer/android/platform/android-ndk-r25b"
CLANG="${NDK}/toolchains/llvm/prebuilt/linux-x86_64/bin/aarch64-linux-android31-clang"

echo "WITH_16KB_FLAGS"
"${CLANG}" -shared -fPIC "${TMP_DIR}/test.c" -o "${TMP_DIR}/libtest_16k.so" \
  -Wl,-z,max-page-size=16384 -Wl,-z,common-page-size=16384
readelf -W -l "${TMP_DIR}/libtest_16k.so"

echo
echo "WITHOUT_16KB_FLAGS"
"${CLANG}" -shared -fPIC "${TMP_DIR}/test.c" -o "${TMP_DIR}/libtest_default.so"
readelf -W -l "${TMP_DIR}/libtest_default.so"

from __future__ import annotations

import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path


def main() -> int:
    if len(sys.argv) != 2:
        print("usage: verify_apk_16kb.py <apk>", file=sys.stderr)
        return 2

    apk_path = Path(sys.argv[1]).resolve()
    if not apk_path.is_file():
        print(f"missing apk: {apk_path}", file=sys.stderr)
        return 2

    failures: list[str] = []
    with tempfile.TemporaryDirectory() as tmp_dir:
        tmp_path = Path(tmp_dir)
        with zipfile.ZipFile(apk_path) as apk:
            arm64_libs = sorted(
                name for name in apk.namelist()
                if name.startswith("lib/arm64-v8a/") and name.endswith(".so")
            )
            if not arm64_libs:
                failures.append("no arm64-v8a shared libraries found")
            for name in arm64_libs:
                out_path = tmp_path / Path(name).name
                out_path.write_bytes(apk.read(name))
                if out_path.read_bytes()[:4] != b"\x7fELF":
                    continue
                readelf = subprocess.run(
                    ["readelf", "-W", "-l", str(out_path)],
                    check=True,
                    capture_output=True,
                    text=True,
                ).stdout
                load_lines = [line for line in readelf.splitlines() if "LOAD" in line]
                if any("0x4000" not in line for line in load_lines):
                    failures.append(f"{name} has non-16KB LOAD alignment")

    zipalign_cmd = (
        "~/.buildozer/android/platform/android-sdk/build-tools/37.0.0/zipalign"
        f" -c -P 16 -v 4 '{apk_path}'"
    )
    zipalign = subprocess.run(
        ["bash", "-lc", zipalign_cmd],
        capture_output=True,
        text=True,
    )
    if zipalign.returncode != 0:
        failures.append("zipalign -P 16 verification failed")

    if failures:
        print("APK 16KB verification failed:")
        for failure in failures:
            print(f"- {failure}")
        if zipalign.stdout:
            print(zipalign.stdout.strip())
        if zipalign.stderr:
            print(zipalign.stderr.strip(), file=sys.stderr)
        return 1

    print(f"{apk_path.name}: arm64 ELF LOAD segments are 16KB-aligned")
    if zipalign.stdout:
        print(zipalign.stdout.strip())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

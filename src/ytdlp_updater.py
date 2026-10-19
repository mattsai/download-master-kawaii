"""Keep yt-dlp's extractors fresh without rebuilding the APK.

Instagram, TikTok and Facebook change their pages every few weeks, so the
yt-dlp baked into the APK goes stale (the 2026.3.17 build failed every
Instagram link that 2026.08.19 handles). yt-dlp is pure Python and a wheel
is a zip, so zipimport can load it straight from a downloaded wheel:
``activate`` puts the newest verified wheel first on sys.path before
yt_dlp is imported, and ``update`` fetches a newer one for the next launch.
"""

from __future__ import annotations

import hashlib
import json
import re
import ssl
import sys
import time
import urllib.request
import zipfile
from pathlib import Path

PYPI_URL = "https://pypi.org/pypi/yt-dlp/json"
CHECK_INTERVAL_SECONDS = 12 * 60 * 60
WHEEL_GLOB = "yt_dlp-*-py3-none-any.whl"


def version_key(version: str) -> tuple[int, ...]:
    # "2026.08.19" and PyPI's "2026.8.19" must compare equal.
    return tuple(int(part) for part in re.findall(r"\d+", version or ""))


def _wheel_version(path: Path) -> str:
    return path.name.split("-")[1]


def _bundled_version() -> str:
    try:
        from importlib.metadata import version

        return version("yt-dlp")
    except Exception:
        return ""


def _is_valid_wheel(path: Path) -> bool:
    try:
        with zipfile.ZipFile(path) as wheel:
            return "yt_dlp/__init__.py" in wheel.namelist() and wheel.testzip() is None
    except (OSError, zipfile.BadZipFile):
        return False


def activate(cache_dir: Path, bundled_version: str | None = None) -> str | None:
    """Put the newest cached wheel on sys.path if it beats the bundled yt-dlp.

    Returns the activated version, or None when the bundled copy is used.
    Must run before anything imports yt_dlp.
    """
    bundled = _bundled_version() if bundled_version is None else bundled_version
    wheels = sorted(cache_dir.glob(WHEEL_GLOB), key=lambda p: version_key(_wheel_version(p)))
    for wheel in reversed(wheels):
        if version_key(_wheel_version(wheel)) <= version_key(bundled):
            # An APK rebuild shipped something at least as new: drop stale wheels.
            wheel.unlink(missing_ok=True)
            continue
        if not _is_valid_wheel(wheel):
            wheel.unlink(missing_ok=True)
            continue
        sys.path.insert(0, str(wheel))
        return _wheel_version(wheel)
    return None


def _ssl_context() -> ssl.SSLContext:
    try:
        import certifi

        return ssl.create_default_context(cafile=certifi.where())
    except Exception:
        return ssl.create_default_context()


def pick_wheel(release: dict) -> dict | None:
    for item in release.get("urls") or []:
        if str(item.get("filename", "")).endswith("-py3-none-any.whl") and item.get("digests", {}).get("sha256"):
            return item
    return None


def update(cache_dir: Path, current_version: str, *, force: bool = False) -> str | None:
    """Download a newer yt-dlp wheel for the next launch. Never raises."""
    stamp = cache_dir / ".last_check"
    try:
        cache_dir.mkdir(parents=True, exist_ok=True)
        if not force and stamp.exists() and time.time() - stamp.stat().st_mtime < CHECK_INTERVAL_SECONDS:
            return None
        context = _ssl_context()
        with urllib.request.urlopen(PYPI_URL, timeout=20, context=context) as response:
            release = json.load(response)
        stamp.touch()
        latest = str(release.get("info", {}).get("version", ""))
        if version_key(latest) <= version_key(current_version):
            return None
        wheel_info = pick_wheel(release)
        if wheel_info is None:
            return None
        target = cache_dir / str(wheel_info["filename"])
        if target.exists():
            return latest
        tmp = target.with_suffix(".tmp")
        digest = hashlib.sha256()
        with urllib.request.urlopen(str(wheel_info["url"]), timeout=60, context=context) as response, tmp.open("wb") as out:
            for chunk in iter(lambda: response.read(256 * 1024), b""):
                digest.update(chunk)
                out.write(chunk)
        if digest.hexdigest() != wheel_info["digests"]["sha256"] or not _is_valid_wheel(tmp):
            tmp.unlink(missing_ok=True)
            return None
        tmp.replace(target)
        for old in cache_dir.glob(WHEEL_GLOB):
            if old != target:
                old.unlink(missing_ok=True)
        return latest
    except Exception as exc:  # noqa: BLE001
        print(f"[YTDLP] update check failed: {exc}")
        return None

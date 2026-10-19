"""Download every file of one or more gofile folders, routed through Tor.

    python tools/gofile_tor.py https://gofile.io/d/3uwPPk05 [more links...] [--out DIR] [--no-tor]

Tor starts on its own (src/tor_proxy.py). Each folder gets a fresh exit IP, and
so does a retry after a refusal (429/403).
Subfolders keep their structure. Re-running skips files already on disk intact
(same size and md5 as gofile reports); a cut-off or corrupted copy is fetched again.
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from download_core import download_listed_file  # noqa: E402
from host_resolvers import gofile_files  # noqa: E402
from tor_proxy import ensure_tor, new_identity  # noqa: E402


def download_folder(url: str, out: Path, proxy: str | None) -> tuple[int, int]:
    code = re.search(r"/d/([\w-]+)", url)
    dest = out / (code.group(1) if code else "gofile")
    files = []
    for attempt in range(3):
        files = gofile_files(url, proxy=proxy)
        if files or not proxy:
            break
        new_identity()
    print(f"[GOFILE] {url}: {len(files)} file(s) -> {dest}")
    saved = 0
    for i, entry in enumerate(files, 1):
        print(f"  [{i}/{len(files)}] {entry['path']}")
        for attempt in range(3):
            if download_listed_file(entry, dest, proxy):
                saved += 1
                break
            print(f"  [{i}/{len(files)}] failed, attempt {attempt + 1}/3")
            if proxy:
                new_identity()
    return saved, len(files)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("urls", nargs="+")
    parser.add_argument("--out", type=Path, default=ROOT / "downloads")
    parser.add_argument("--no-tor", action="store_true", help="direct connection")
    args = parser.parse_args()
    sys.stdout.reconfigure(errors="replace")  # Japanese file names on a cp1252 console

    try:
        proxy = None if args.no_tor else ensure_tor()
    except RuntimeError as exc:
        raise SystemExit(f"[TOR] {exc}")
    failed = 0
    for n, url in enumerate(args.urls):
        if proxy and n:
            new_identity()
        saved, total = download_folder(url, args.out, proxy)
        print(f"[GOFILE] {saved}/{total} saved from {url}")
        failed += total - saved if total else 1
    sys.exit(1 if failed else 0)  # scripts and schedulers can tell a partial run


if __name__ == "__main__":
    main()

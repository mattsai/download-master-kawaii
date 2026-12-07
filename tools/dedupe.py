"""Move duplicate files into duplicated/ so you can review them before deleting.

    python tools/dedupe.py            # the folder you run it from, subfolders included
    python tools/dedupe.py E:\\kawaii-downloads

Duplicates = same bytes (SHA-256), whatever their names. Per group the file with the
shortest name stays (x.mp4 over "x (2).mp4"), oldest on a tie. Copies are grouped by the
folder they came from AND the folder their originals are in:

    duplicated/4K8K7UKP/                   same folders as the copies had (a plain mv)
        QgqAHsxI (2)/                      one subfolder per folder holding originals, (n) = copies in it
            00 ORIGINALES - QgqAHsxI.lnk   double-click: opens the folder holding the originals
            IMG_0793.mov                   the copy, same name as in 4K8K7UKP
            foo.mp4  [OG = bar.mp4]        a copy whose original has another name

    python tools/dedupe.py E:\\kawaii-downloads --fix-layout   # one-shot: sort an old flat duplicated/ into that layout

Nothing is deleted: check, then delete duplicated/ yourself.

Fake downloads (a throttled CDN's error text saved as the video: under 1 KB, or
.unknown_video) move to <folder>/junk/ the same way.

    python tools/dedupe.py E:\\kawaii-downloads                  # junk + byte twins + visual duplicates
    python tools/dedupe.py E:\\kawaii-downloads --visual-report  # visual matches only reported, not moved
    python tools/dedupe.py E:\\kawaii-downloads --no-visual      # old behavior: bytes only

The visual pass compares videos by content (src/visual_dedup.py, docs/visual_dedup.md): picture
sequences plus sound, never names or metadata. It finds re-encodes, other resolutions, black bars,
mirrored copies, added intros/outros, cuts and reordered parts. Fingerprints and pair results
are cached in <folder>/.vhashes.db, so a second run only decodes new videos and only aligns pairs
that involve them; Ctrl+C loses at most the videos in progress.
Sure duplicates (see should_park) move to duplicated/ like byte twins (same folders + .lnk), one keeper per group (the biggest
file); everything else is only printed to the console.
Fingerprints are also kept in one shared cache (SHARED_CACHE, or the DEDUP_CACHE env var), so
videos moved to another folder are never decoded again.

Double-clicked, the window stays open at the end until you press Enter (--no-pause skips that).
"""
from __future__ import annotations

import hashlib
import os
import re
import shutil
import sys
import time
import traceback
from collections import Counter, defaultdict
from pathlib import Path

SKIP_SUFFIXES = {".part", ".ytdl", ".tmp", ".py", ".db", ".db-wal", ".db-shm"}  # unfinished downloads are not duplicates yet; .py = this launcher
# Fingerprints by content key, for every folder ever scanned: survives moving videos between folders.
SHARED_CACHE = Path(os.environ.get("DEDUP_CACHE") or ("E:/dev/cache/dedup" if Path("E:/").exists() else Path.home() / ".cache" / "dedup"))
PARKED = {"duplicated", "junk"}  # our own output folders: never rescanned
JUNK_MAX_BYTES = 1024  # ponytail: a real video is never this small; raise it if junk slips past
# Only media can be a fake download: a tiny cookies.json or .txt is a real file.
MEDIA_SUFFIXES = {".mp4", ".mkv", ".webm", ".mov", ".avi", ".flv", ".m4v", ".ts", ".wmv", ".mp3", ".m4a", ".jpg", ".jpeg", ".png", ".gif", ".webp"}


def _files(root: Path):
    for path in root.rglob("*"):
        if path.is_file() and not PARKED & set(path.relative_to(root).parts[:1]) and path.suffix.lower() not in SKIP_SUFFIXES:
            yield path


NAME_MAX = 240  # NTFS allows 255 UTF-16 units per path component (WinError 123 past it); margin for " (n)"


def _fit(stem: str, tail: str = "", limit: int = NAME_MAX) -> str:
    """stem + tail, the stem shortened so the whole name is a valid Windows path component."""
    units = lambda s: len(s.encode("utf-16-le")) // 2  # noqa: E731 - emoji count as 2
    while stem and units(stem + tail) > limit:
        stem = stem[:-1]
    return (stem.rstrip(" .") or "_") + tail  # a component may not end in a space or dot


def _park(root: Path, path: Path, folder: str) -> Path:
    target = root / folder / path.relative_to(root)
    target.parent.mkdir(parents=True, exist_ok=True)
    n = 1
    while target.exists():  # an earlier run already parked a file there
        target = target.with_name(_fit(path.stem, f" ({n}){path.suffix}"))
        n += 1
    shutil.move(str(path), str(target))
    return target


def _move_failed(root: Path, path: Path, exc: OSError) -> None:
    """One unmovable file (path too long, locked by a player, permissions) must not stop the run."""
    print(f"SKIPPED {path.relative_to(root)}: could not move it ({exc.strerror or exc})")


def move_junk(root: Path) -> int:
    moved = 0
    for path in list(_files(root)):
        suffix = path.suffix.lower()
        if suffix == ".unknown_video" or (suffix in MEDIA_SUFFIXES and path.stat().st_size < JUNK_MAX_BYTES):
            size = path.stat().st_size
            try:
                target = _park(root, path, "junk")
            except OSError as exc:
                _move_failed(root, path, exc)
                continue
            print(f"JUNK {path.relative_to(root)} ({size} B) -> {target.relative_to(root)}")
            moved += 1
    return moved


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def find_duplicates(root: Path) -> list[list[Path]]:
    """Groups of identical files, the one to keep first."""
    by_size: dict[int, list[Path]] = defaultdict(list)
    for path in _files(root):
        by_size[path.stat().st_size].append(path)
    groups = []
    for same_size in by_size.values():
        if len(same_size) < 2:
            continue  # a unique size can't have a twin: skip hashing it
        by_hash: dict[str, list[Path]] = defaultdict(list)
        for path in same_size:
            by_hash[sha256(path)].append(path)
        groups += [sorted(g, key=lambda p: (len(p.name), p.stat().st_mtime)) for g in by_hash.values() if len(g) > 1]
    return groups


def _folder_label(root: Path, folder: Path) -> str:
    return " - ".join(folder.relative_to(root).parts) or "raiz"


def _make_shortcuts(links: dict[Path, Path]) -> None:
    """Real Windows .lnk files (a .url with file:/// won't open), through the Unicode IShellLinkW:
    WScript.Shell can't save names outside the ANSI code page (Chinese, emoji) and fails on them."""
    if not links or sys.platform != "win32":
        return
    try:
        import pythoncom
        from win32com.shell import shell
    except ImportError:
        print("Shortcuts skipped: pywin32 is missing. Fix: python -m pip install pywin32")
        return
    for at, target in links.items():
        try:
            link = pythoncom.CoCreateInstance(shell.CLSID_ShellLink, None, pythoncom.CLSCTX_INPROC_SERVER, shell.IID_IShellLink)
            link.SetPath(str(target))
            link.QueryInterface(pythoncom.IID_IPersistFile).Save(str(at), 0)
        except pythoncom.com_error as exc:  # one bad shortcut must not stop the others
            print(f"SHORTCUT FAILED {at.name}: {exc}")


LINK_PREFIX = "00 ORIGINALES - "
COUNTED = re.compile(r"^(.*) \(\d+\)$")  # "<label> (n)": n added by _label_counts


def _is_group(folder: Path, label: str) -> bool:
    m = COUNTED.match(folder.name)
    return folder.name == label or bool(m and m.group(1) == label)


def _og_group(parent: Path, label: str) -> Path:
    """The subfolder for one originals' folder; reuses the "<label> (n)" an earlier run left."""
    if parent.is_dir():
        for folder in sorted(parent.iterdir()):
            if folder.is_dir() and _is_group(folder, label):
                return folder
    return parent / label


def _label_counts(groups) -> None:
    """Renames each originals' subfolder this run filled to "<label> (n)", n = copies in it (the .lnk
    not counted). Only these: a copy folder can share its name with an originals' folder."""
    for lnk in groups:
        folder, label = lnk.parent, lnk.stem[len(LINK_PREFIX):]
        if not folder.is_dir():
            continue
        n = sum(1 for f in folder.iterdir() if f.is_file() and f.suffix.lower() != ".lnk")
        named = folder.with_name(f"{label} ({n})")
        if named != folder:
            try:
                folder.rename(named)
            except OSError as exc:
                print(f"SKIPPED renaming {folder.name}: {exc.strerror or exc}")


def _park_copy(root: Path, path: Path, keep: Path, links: dict[Path, Path]) -> Path:
    """A plain mv: duplicated/ mirrors the copy's own folders, one subfolder per folder of originals,
    its .lnk opening that folder. Byte twins and visual duplicates land the same way. Raises OSError."""
    og_dir = keep.parent
    label = _fit(_folder_label(root, og_dir), limit=200)  # room left for "00 ORIGINALES - " + ".lnk"
    group = _og_group(root / "duplicated" / path.parent.relative_to(root), label)
    og = _fit(keep.stem, keep.suffix, limit=110)  # capped so the copy's own name keeps room too
    name = path.name if path.name == keep.name else _fit(path.stem, f"  [OG = {og}]{path.suffix}")
    stem = Path(name).stem
    group.mkdir(parents=True, exist_ok=True)
    target = group / name
    n = 1
    while target.exists():
        target = group / _fit(stem, f" ({n}){path.suffix}")
        n += 1
    shutil.move(str(path), str(target))
    links[group / f"{LINK_PREFIX}{label}.lnk"] = og_dir.resolve()
    return target


def _read_shortcut(lnk: Path) -> Path | None:
    try:
        import pythoncom
        from win32com.shell import shell
        link = pythoncom.CoCreateInstance(shell.CLSID_ShellLink, None, pythoncom.CLSCTX_INPROC_SERVER, shell.IID_IShellLink)
        link.QueryInterface(pythoncom.IID_IPersistFile).Load(str(lnk))
        return Path(link.GetPath(shell.SLGP_RAWPATH)[0])
    except Exception as exc:  # ImportError or com_error: that shortcut's copies stay put
        print(f"UNREADABLE SHORTCUT {lnk}: {exc}")
        return None


OG_TAG = re.compile(r"  \[OG = (.*)\](?: \(\d+\))?$")


def _has_original(folder: Path, copy: Path) -> bool:
    """The original's name is in the [OG = ...] tag, else it is the copy's own name. The tag may be
    cut short (_fit, 110 units), so a shortened stem matches by prefix."""
    m = OG_TAG.search(copy.stem)
    og = Path(m.group(1) if m else copy.name)
    if (folder / og.name).exists():
        return True
    return bool(m) and any(f.suffix == og.suffix and f.stem.startswith(og.stem) for f in folder.iterdir())


def fix_layout(root: Path) -> int:
    """One-shot: an old flat duplicated/<x>/ (copies of several folders + several .lnk side by side)
    is sorted into one subfolder per .lnk. A copy whose original is found in 0 or 2+ of the shortcut
    targets stays put and is printed. Only the then-redundant loose .lnk files are deleted."""
    flat: dict[Path, dict[str, tuple[Path, Path]]] = defaultdict(dict)
    done: list[Path] = []
    for lnk in sorted((root / "duplicated").rglob(f"{LINK_PREFIX}*.lnk")):
        label = lnk.stem[len(LINK_PREFIX):]
        folder = lnk.parent
        if _is_group(folder, label) and not any(f.is_dir() or (f.suffix.lower() == ".lnk" and f != lnk) for f in folder.iterdir()):
            # ponytail: a flat folder X holding only copies of X's own originals looks the same and stays flat
            done.append(lnk)  # already the new layout (one .lnk, no subfolders): only its count is refreshed
            continue
        target = _read_shortcut(lnk)
        if target is not None and target.is_dir():
            flat[lnk.parent][label] = (lnk, target)
    moved, links = 0, {}
    for folder, targets in flat.items():
        for copy in sorted(f for f in folder.iterdir() if f.is_file() and f.suffix.lower() != ".lnk"):
            hits = [label for label, (_, t) in targets.items() if _has_original(t, copy)]
            if len(hits) != 1:
                print(f"LEFT {copy.relative_to(root)}: original found in {len(hits)} of the shortcut folders")
                continue
            group = _og_group(folder, hits[0])
            group.mkdir(exist_ok=True)
            try:
                shutil.move(str(copy), str(group / copy.name))
            except OSError as exc:
                _move_failed(root, copy, exc)
                continue
            links[group / f"{LINK_PREFIX}{hits[0]}.lnk"] = targets[hits[0]][1]
            moved += 1
        if not any(f.is_file() and f.suffix.lower() != ".lnk" for f in folder.iterdir()):
            for lnk, _ in targets.values():
                lnk.unlink()
    _make_shortcuts(links)
    _label_counts([*links, *done])
    return moved


def move_duplicates(root: Path) -> int:
    moved = 0
    links: dict[Path, Path] = {}
    for keep, *extras in find_duplicates(root):
        for path in extras:
            try:
                target = _park_copy(root, path, keep, links)
            except OSError as exc:
                _move_failed(root, path, exc)
                continue
            print(f"{path.relative_to(root)}  ->  {target.relative_to(root)}")
            moved += 1
    _make_shortcuts(links)
    _label_counts(links)
    return moved


def _ident(path: Path) -> str:
    return os.path.normcase(os.path.abspath(path))


def _show(root: Path, path: Path) -> str:
    try:
        return str(path.relative_to(root))
    except ValueError:
        return str(path)


def _clock(seconds: float) -> str:
    minutes, sec = divmod(int(seconds), 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours}h{minutes:02d}m" if hours else f"{minutes}m{sec:02d}s"


def _plan_parking(found: list, vd, cfg, rank) -> list[tuple[Path, Path, object]]:
    """(copy, keeper, match) to move. Sure matches are grouped (A=B, B=C -> one group); the keeper is
    the best-ranked file, and only files that matched the keeper DIRECTLY are moved, so a chain
    of borderline links never parks something unlike the video kept."""
    edges: dict[frozenset, tuple[Path, object]] = {}
    for path, match in found:
        if vd.should_park(match, cfg):
            edges[frozenset((_ident(path), _ident(match.other)))] = (path, match)
    parent: dict[str, str] = {}

    def find(x: str) -> str:
        parent.setdefault(x, x)
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    files: dict[str, Path] = {}
    for path, match in edges.values():
        a, b = _ident(path), _ident(match.other)
        files[a], files[b] = path, match.other
        parent[find(a)] = find(b)
    groups: dict[str, list[str]] = defaultdict(list)
    for x in files:
        groups[find(x)].append(x)
    plan = []
    for members in groups.values():
        keeper = max(members, key=lambda x: (rank(files[x]), x))
        for x in sorted(members):
            edge = edges.get(frozenset((x, keeper)))
            if x != keeper and edge is not None:
                plan.append((files[x], files[keeper], edge[1]))
    return plan


def move_visual_duplicates(root: Path, move: bool = True) -> int:
    """move=False: fingerprint + report only, nothing is moved (first run / calibration)."""
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
    from concurrent.futures import ThreadPoolExecutor
    import visual_dedup as vd  # needs numpy>=2 + ffmpeg/ffprobe on PATH (or FFMPEG_LOCATION)

    location = os.environ.get("FFMPEG_LOCATION")
    index = vd.VisualIndex(root, Path(location) if location else None)
    shared = vd.VisualIndex(SHARED_CACHE, index.ffmpeg_dir)
    # 0 = auto: enough ffmpeg processes (each `threads` wide) to fill every core. They run below
    # normal priority, so the PC stays usable; set "workers" in config.json to cap it.
    workers = index.cfg.workers or max(2, (os.cpu_count() or 4) // max(1, index.cfg.threads))
    print(f"Visual check: {workers} video(s) at a time")
    pool = ThreadPoolExecutor(workers)
    try:
        return _visual_pass(root, index, pool, vd, move, shared)
    except KeyboardInterrupt:
        print("\nInterrupted: fingerprints and comparisons so far are saved, run again to continue.")
        raise SystemExit(130)
    finally:
        pool.shutdown(wait=False, cancel_futures=True)  # queued work is dropped; finished work is saved
        index.close()
        shared.close()


def _visual_pass(root: Path, index, pool, vd, move: bool, shared) -> int:
    cfg = index.cfg
    if not vd.ffmpeg_available(index.ffmpeg_dir):
        print("\nVisual check skipped: ffmpeg/ffprobe not found (install ffmpeg or set FFMPEG_LOCATION).")
        return 0
    videos = sorted((p for p in _files(root) if p.suffix.lower() in vd.VIDEO_SUFFIXES),
                    key=lambda p: -p.stat().st_size)

    # 1. Identity: known files answer from the DB; new ones read 3 MB each, never the whole file.
    keys: dict[Path, str | None] = {p: index.cached_key(p) for p in videos}
    unknown = [p for p in videos if keys[p] is None]

    def key_of(path: Path) -> str | None:
        try:
            return vd.content_key(path)
        except OSError as exc:
            print(f"unreadable, skipped: {_show(root, path)} ({exc})")
            return None

    if unknown:
        print(f"Identifying {len(unknown)} new video(s)...")
    for path, key in zip(unknown, pool.map(key_of, unknown)):
        keys[path] = key
    videos = [p for p in videos if keys[p]]

    # 2. Fingerprints: only videos never seen with these settings are decoded.
    #    The shared cache knows every video seen in ANY folder: moved videos are never decoded again.
    todo, queued, adopted = [], set(), 0
    for path in videos:
        key = keys[path]
        if key in queued or index.has(key) or index.failed(key):
            continue
        if shared.has(key):
            index.store(path, key, shared.load(key))
            adopted += 1
            continue
        todo.append(path)
        queued.add(key)
    print(f"{len(videos)} video(s): {len(videos) - len(todo)} fingerprint(s) reused ({adopted} from the shared cache), {len(todo)} to compute")

    def work(path: Path):
        try:
            return path, vd.compute_fingerprint(path, index.ffmpeg_dir, cfg), None
        except Exception as exc:  # one odd file is skipped, never the whole run
            return path, None, f"{type(exc).__name__}: {exc}"

    start = time.monotonic()
    for n, (path, fp, error) in enumerate(pool.map(work, todo), 1):
        tag = f"[{n}/{len(todo)}, ~{_clock((time.monotonic() - start) / n * (len(todo) - n))} left]"
        if fp is None:
            index.store_failure(keys[path], error)
            print(f"{tag} skipped (not decodable: {error[:120]}): {_show(root, path)}")
        else:
            index.store(path, keys[path], fp)  # stored one by one: an interrupted run keeps these
            shared.store(path, keys[path], fp)
            print(f"{tag} fingerprinted {_show(root, path)}")
    for path in videos:
        if path.exists() and index.has(keys[path]):
            index.touch(path, keys[path])  # moved/renamed files point at their place now
    forgotten = index.prune_missing()
    if forgotten:
        print(f"Forgot {forgotten} fingerprint(s) of videos no longer on disk.")

    # 3. Matching: each pair is aligned once per run (and cached for the next runs).
    print(f"\nComparing {len(videos)} video(s) by content (picture sequences + sound)...")
    seen: set = set()
    found: list = []
    for n, path in enumerate(videos, 1):
        if path.exists():
            found += [(path, m) for m in index.matches(path, keys[path], skip=seen, pool=pool)]
        if n % 25 == 0 or n == len(videos):
            print(f"  [{n}/{len(videos)}] compared, {len(found)} match(es) so far")

    # 4. Decide and print.
    key_by_ident = {_ident(p): k for p, k in keys.items()}

    def rank(path: Path) -> tuple:
        try:
            size = path.stat().st_size
        except OSError:
            size = -1
        fp = index.load(key_by_ident.get(_ident(path), "")) if cfg.auto_move_contained else None
        return (fp.duration if fp is not None else 0.0, size)  # longest cut first when cuts are parked

    plan = _plan_parking(found, vd, cfg, rank)
    order = {"visual": 0, "minimal": 1, "contained": 2, "very_high": 3, "possible": 4, "partial": 5}
    moved = 0
    for path, match in sorted(found, key=lambda pm: (order.get(pm[1].kind, 9), -pm[1].score)):
        print(f"\n{_show(root, path)}\n{match.report()}")
    if not found:
        print("No visual matches.")
    if plan:
        print(f"\n--- {'Moving' if move else 'Would move (report only)'} {len(plan)} copy(ies) to duplicated/ ---")
    links: dict[Path, Path] = {}
    for copy, keeper, match in plan:
        if not move:
            print(f"would move {_show(root, copy)}  (keeps {_show(root, keeper)}; {match.label}, {int(match.score)}%)")
            continue
        if not copy.exists() or not keeper.exists():
            continue
        try:
            target = _park_copy(root, copy, keeper, links)
        except OSError as exc:
            _move_failed(root, copy, exc)
            continue
        key = key_by_ident.get(_ident(copy))
        if key:
            index.touch(target, key)
        print(f"-> moved {_show(root, copy)} to {_show(root, target)}  (kept {_show(root, keeper)})")
        moved += 1
    _make_shortcuts(links)
    _label_counts(links)
    counts = Counter(match.kind for _, match in found)
    if counts:
        print("\nSummary: " + ", ".join(f"{vd.LABELS[k]}: {n}" for k, n in counts.most_common()))
    return moved


def main(argv: list[str]) -> int:
    args = [a for a in argv if not a.startswith("--")]
    folder = Path(args[0] if args else ".").resolve()
    if not folder.is_dir():
        print(f"Not a folder: {folder}")
        return 2
    if "--fix-layout" in argv:
        print(f"\n{fix_layout(folder)} copy(ies) sorted into per-original subfolders.")
        return 0
    junk = move_junk(folder)  # first: twelve-byte fakes would otherwise be each other's "duplicates"
    count = move_duplicates(folder)
    print(f"\n{junk} fake download(s) moved to {folder / 'junk'}" if junk else "\nNo fake downloads.")
    print(f"{count} duplicate(s) moved to {folder / 'duplicated'}" if count else "No duplicates found.")
    if "--no-visual" not in argv:  # on by default: the double-click launcher passes no flags
        try:
            visual = move_visual_duplicates(folder, move="--visual-report" not in argv)
        except ImportError as exc:  # numpy missing/old, or src/ not next to tools/
            hint = ("python -m pip install -U numpy" if "numpy" in str(exc)
                    else "run tools/dedupe.py from the project folder (it needs src/ next to tools/)")
            print(f"\nVisual check skipped ({exc}). Fix: {hint}")
        else:
            print(f"{visual} visual duplicate(s) moved to {folder / 'duplicated'}" if visual
                  else "No visual duplicates moved.")
    print("\nDone.")
    return 0


def _hold_window() -> None:
    """A double-clicked script's console closes the instant Python exits, taking the summary
    with it: wait for Enter. Piped/redirected runs and --no-pause never wait."""
    if "--no-pause" in sys.argv or sys.stdin is None or not sys.stdin.isatty():
        return
    try:
        input("\nPress Enter to close...")
    except (EOFError, KeyboardInterrupt):
        pass


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # cp1252 console dies on CJK/emoji names
    code = 1
    try:
        code = main(sys.argv[1:])
    except KeyboardInterrupt:
        print("\nInterrupted.")
        code = 130
    except SystemExit as exc:
        code = exc.code if isinstance(exc.code, int) else 1
    except Exception:  # shown, not a vanishing window
        traceback.print_exc()
        print("\nDedupe stopped on the error above. Files moved before it stay where they were moved.")
    finally:
        _hold_window()
    sys.exit(code)

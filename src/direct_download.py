"""Resilient downloader for URLs that already point at a media file.

yt-dlp's generic extractor is the wrong tool for a direct file URL: it re-runs
the whole extraction plus every format fallback, then sniffs the response body
as if it were an HTML page, and it reports a transport error when the server
deliberately stops the transfer. This module fetches such URLs itself and tells
apart the three cases that matter:

* the network broke mid-file -> resume from the bytes already on disk;
* the server caps how much it serves per request -> keep asking for the next
  range, which completes the file whenever the cap is per-request;
* the link itself is capped (the limit is signed into the URL) -> stop at the
  limit, keep the bytes that are real, and say so instead of "network error".
"""

from __future__ import annotations

import hashlib
import re
import time
from dataclasses import dataclass
from http.client import IncompleteRead
from pathlib import Path
from typing import Callable
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, unquote, urlparse
from urllib.request import ProxyHandler, Request, build_opener

# Progressive containers only. HLS/DASH manifests stay on yt-dlp, which already
# handles segments, keys and live playlists properly.
MEDIA_EXTENSIONS = frozenset({
    "mp4", "m4v", "webm", "mov", "mkv", "avi", "flv", "wmv",
    "mp3", "m4a", "aac", "opus", "ogg", "wav", "flac",
})

CONTENT_TYPE_EXTENSIONS = {
    "video/mp4": ".mp4",
    "video/webm": ".webm",
    "video/quicktime": ".mov",
    "video/x-matroska": ".mkv",
    "video/x-msvideo": ".avi",
    "video/mpeg": ".mp4",
    "audio/mp4": ".m4a",
    "audio/mpeg": ".mp3",
    "audio/mpeg3": ".mp3",
    "audio/webm": ".webm",
    "audio/ogg": ".ogg",
    "audio/wav": ".wav",
    "audio/x-wav": ".wav",
    "audio/flac": ".flac",
}

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/140.0.0.0 Safari/537.36"
)

MAX_NAME_BYTES = 150
RETRY_DELAYS = (0.0, 1.5, 3.0, 6.0, 12.0, 20.0)
READ_CHUNK = 256 * 1024
_TRANSPORT_ERRORS = (URLError, IncompleteRead, OSError, TimeoutError)


class DirectMediaError(RuntimeError):
    """A direct media URL could not be downloaded."""


class CappedMediaError(DirectMediaError):
    """The link is capped and not one byte of the file was served."""

    def __init__(self, url: str, total_size: int | None) -> None:
        self.url = url
        self.total_size = total_size
        detail = f" ({_human(total_size)})" if total_size else ""
        super().__init__(
            "The server would not serve a single byte of this file"
            f"{detail}. A signed link that caps the response at zero cannot "
            "download anything: open the post and copy a fresh link."
        )


@dataclass(frozen=True)
class MediaProbe:
    url: str
    total_size: int | None
    accepts_ranges: bool
    content_type: str
    suggested_name: str


@dataclass(frozen=True)
class DirectDownloadResult:
    path: Path
    total_size: int | None
    downloaded: int
    truncated: bool
    cap_offset: int | None
    content_type: str
    resumed_from: int

    @property
    def complete(self) -> bool:
        return not self.truncated


def _human(size: int | None) -> str:
    if not size or size <= 0:
        return "unknown size"
    value = float(size)
    for unit in ("B", "KB", "MB", "GB"):
        if value < 1024:
            return f"{value:.1f} {unit}"
        value /= 1024
    return f"{value:.1f} TB"


def _truncate_bytes(text: str, limit: int = MAX_NAME_BYTES) -> str:
    """Cap a name on a utf-8 boundary so Android's 255-byte limit holds."""
    encoded = text.encode("utf-8")
    if len(encoded) <= limit:
        return text
    return encoded[:limit].decode("utf-8", "ignore").rstrip(" .")


def sanitize_filename(name: str) -> str:
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name)
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" .")
    return _truncate_bytes(cleaned) or "video"


def _extension_from(name: str) -> str:
    suffix = Path(name).suffix.lstrip(".").lower()
    return suffix if suffix in MEDIA_EXTENSIONS else ""


def looks_like_media_url(url: str) -> bool:
    """True when the path already names a media file we can fetch directly."""
    path = urlparse(url).path
    return bool(_extension_from(unquote(path)))


# Hover previews, trailers and thumbnails clips: playable files, just not the video.
_PREVIEW_PATH = re.compile(r"preview|trailer|teaser|thumb|sample|promo", re.IGNORECASE)


def is_preview_url(url: str) -> bool:
    """True when the path reads like a short preview rather than the full video."""
    return bool(_PREVIEW_PATH.search(unquote(urlparse(url).path)))


def derive_media_filename(url: str, *, content_type: str = "") -> str:
    """Best file name for a direct URL: explicit name, then path, then host+hash."""
    parsed = urlparse(url)
    query = parse_qs(parsed.query)
    stem_source = ""
    for key in ("filename", "file", "name", "download"):
        values = query.get(key)
        if values and values[0].strip():
            stem_source = unquote(values[0].strip())
            break
    if not stem_source:
        stem_source = unquote(parsed.path.rsplit("/", 1)[-1]) if parsed.path else ""
    extension = _extension_from(stem_source)
    if not extension:
        extension = _extension_from(parsed.path)
    if not extension:
        extension = CONTENT_TYPE_EXTENSIONS.get(content_type.split(";")[0].strip().lower(), "")
    if not stem_source.strip():
        digest = hashlib.sha1(url.encode("utf-8")).hexdigest()[:10]
        stem_source = f"{parsed.netloc or 'media'}_{digest}"
    if extension and stem_source.lower().endswith(f".{extension}"):
        stem_source = stem_source[: -(len(extension) + 1)]
    return sanitize_filename(f"{stem_source}.{extension}" if extension else stem_source)


def file_is_intact(path: Path, size: int | None = None, md5: str | None = None) -> bool:
    """True when path holds the whole file: not empty, the expected size, and the expected md5.

    A cut-off or corrupted download (a song that stops halfway, a PDF that won't
    open) fails one of these, so it gets downloaded again instead of skipped.
    Without a size or md5 to compare, only "exists and not empty" is checked.
    """
    if not path.is_file() or path.stat().st_size == 0:
        return False
    if size is not None and path.stat().st_size != int(size):
        return False
    if md5:
        digest = hashlib.md5()
        with path.open("rb") as handle:
            for block in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(block)
        return digest.hexdigest() == md5.lower()
    return True


def _unique_path(path: Path) -> Path:
    if not path.exists():
        return path
    stem, suffix = path.stem, path.suffix
    for index in range(1, 1000):
        candidate = path.with_name(f"{stem} ({index}){suffix}")
        if not candidate.exists():
            return candidate
    return path.with_name(f"{stem}-{int(time.time())}{suffix}")


def _build_opener(proxy: str | None):
    if proxy and proxy.lower().startswith(("socks5://", "socks5h://")):
        return _SocksRequestsOpener(proxy)
    if proxy:
        return build_opener(ProxyHandler({"http": proxy, "https": proxy}))
    return build_opener()


class _RequestsResponse:
    """Expose requests' streamed response through urllib's read/context interface."""

    def __init__(self, response, session) -> None:
        self._response = response
        self._session = session
        self.status = response.status_code
        self.headers = response.headers

    def read(self, size: int = -1) -> bytes:
        try:
            return self._response.raw.read(size)
        except Exception as exc:  # noqa: BLE001
            raise URLError(exc) from exc

    def close(self) -> None:
        self._response.close()
        self._session.close()

    def __enter__(self):
        return self

    def __exit__(self, *_exc) -> None:
        self.close()


class _SocksRequestsOpener:
    """requests supports remote-DNS SOCKS via PySocks; urllib does not."""

    def __init__(self, proxy: str) -> None:
        self.proxy = proxy

    def open(self, request: Request, timeout: float = 30.0):
        import requests

        session = requests.Session()
        session.trust_env = False
        proxies = {"http": self.proxy, "https": self.proxy}
        headers = dict(request.header_items())
        try:
            response = session.request(
                request.get_method(), request.full_url, headers=headers, data=request.data,
                proxies=proxies, timeout=timeout, stream=True,
            )
        except requests.exceptions.RequestException as exc:
            session.close()
            raise URLError(exc) from exc
        if response.status_code >= 400:
            error = HTTPError(request.full_url, response.status_code, response.reason, response.headers, None)
            response.close()
            session.close()
            raise error
        return _RequestsResponse(response, session)


def _refusal_message(code: int) -> str:
    """Say what an HTTP status means here, not just the number."""
    if code in (401, 403):
        return (
            f"The server rejected the link (HTTP {code}). Signed media links expire, "
            "and some hosts only serve a session: open the post, copy a fresh link, "
            "and pick your browser under 'Use cookies from browser'."
        )
    if code in (404, 410):
        return f"The file is not on the server any more (HTTP {code})."
    return f"The server refused the request (HTTP {code})."


def _request(url: str, headers: dict[str, str] | None, byte_range: str | None) -> Request:
    merged = {
        "User-Agent": USER_AGENT,
        # Byte math is only valid if the body is stored as sent.
        "Accept-Encoding": "identity",
    }
    if byte_range:
        merged["Range"] = byte_range
    if headers:
        merged.update(headers)
    return Request(url, headers=merged)


def _total_from_content_range(value: str) -> int | None:
    match = re.match(r"bytes\s+\d+-\d+/(\d+)", value.strip(), re.IGNORECASE)
    return int(match.group(1)) if match else None


def _content_length(response) -> int | None:
    raw = response.headers.get("Content-Length")
    try:
        return int(raw) if raw is not None else None
    except ValueError:
        return None


def _name_from_disposition(value: str) -> str:
    match = re.search(r"filename\*\s*=\s*[^']*''([^;]+)", value, re.IGNORECASE)
    if not match:
        match = re.search(r'filename\s*=\s*"?([^";]+)"?', value, re.IGNORECASE)
    return unquote(match.group(1)).strip() if match else ""


def probe_media(
    url: str,
    *,
    headers: dict[str, str] | None = None,
    proxy: str | None = None,
    timeout: float = 30.0,
) -> MediaProbe:
    """Size / range support / type of a media URL. Never raises on refusal."""
    opener = _build_opener(proxy)
    total: int | None = None
    accepts_ranges = False
    content_type = ""
    disposition = ""

    try:
        with opener.open(_request(url, headers, None), timeout=timeout) as response:
            if response.status == 206:
                # A 206 answers one range: Content-Length is that range, and
                # only Content-Range knows how big the whole file is.
                total = _total_from_content_range(response.headers.get("Content-Range", "") or "")
            else:
                total = _content_length(response)
            accepts_ranges = response.headers.get("Accept-Ranges", "").lower() == "bytes"
            content_type = response.headers.get("Content-Type", "")
            disposition = response.headers.get("Content-Disposition", "") or ""
    except HTTPError as exc:
        if exc.code not in (403, 405, 501):
            raise DirectMediaError(_refusal_message(exc.code)) from exc
    except _TRANSPORT_ERRORS as exc:
        raise DirectMediaError(f"Could not reach the server: {exc}") from exc

    if total is None or not accepts_ranges:
        # HEAD is optional and often untruthful: confirm with a 1-byte range.
        try:
            with opener.open(_request(url, headers, "bytes=0-0"), timeout=timeout) as response:
                if response.status == 206:
                    accepts_ranges = True
                    total = _total_from_content_range(response.headers.get("Content-Range", "") or "") or total
                    content_type = content_type or response.headers.get("Content-Type", "")
                    disposition = disposition or response.headers.get("Content-Disposition", "") or ""
        except HTTPError:
            pass
        except _TRANSPORT_ERRORS:
            pass

    suggested = _name_from_disposition(disposition) or derive_media_filename(url, content_type=content_type)
    return MediaProbe(
        url=url,
        total_size=total,
        accepts_ranges=accepts_ranges,
        content_type=content_type.split(";")[0].strip().lower(),
        suggested_name=suggested,
    )


def download_direct_media(
    url: str,
    dest_dir: Path,
    *,
    filename: str | None = None,
    progress_hook: Callable[[int, int | None], None] | None = None,
    headers: dict[str, str] | None = None,
    proxy: str | None = None,
    timeout: float = 30.0,
    probe: MediaProbe | None = None,
    keep_partial: bool = True,
) -> DirectDownloadResult:
    """Download a direct media URL, resuming and chunking through server caps.

    Returns the finished file. When the link itself is capped the readable
    prefix is kept on disk (MP4s with a leading ``moov`` index stay playable)
    and the result comes back with ``truncated=True``. With keep_partial=False (one-shot
    links: a cut means the link is spent) it stays .part and DirectMediaError is raised,
    so the caller can resume it with a fresh link.
    """
    dest_dir = Path(dest_dir)
    dest_dir.mkdir(parents=True, exist_ok=True)
    opener = _build_opener(proxy)
    probe = probe or probe_media(url, headers=headers, proxy=proxy, timeout=timeout)

    name = sanitize_filename(filename) if filename else (probe.suggested_name or derive_media_filename(url))
    target = _unique_path(dest_dir / name)
    part = target.with_name(target.name + ".part")
    total = probe.total_size

    have = part.stat().st_size if part.exists() else 0
    if total is not None and have > total:
        part.unlink()
        have = 0
    if have and progress_hook:
        progress_hook(have, total)
    resumed_from = have

    attempt = 0
    while total is None or have < total:
        if attempt >= len(RETRY_DELAYS):
            raise DirectMediaError(
                f"Transfer stopped after {_human(have)} and the server did not "
                "recover after several retries."
            )
        delay = RETRY_DELAYS[attempt]
        attempt += 1
        if delay:
            time.sleep(delay)

        end = total - 1 if total is not None else ""
        try:
            response = opener.open(_request(url, headers, f"bytes={have}-{end}"), timeout=timeout)
        except HTTPError as exc:
            if exc.code == 416 and have:
                # Range not satisfiable: the file ends where we stopped.
                break
            if exc.code >= 500:
                continue
            raise DirectMediaError(_refusal_message(exc.code)) from exc
        except _TRANSPORT_ERRORS as exc:
            if have:
                continue
            raise DirectMediaError(f"Could not reach the server: {exc}") from exc

        # An error, hotlink or ad page answered instead of the file: saving it as
        # .mp4 would count as a success and stop the caller trying the next candidate.
        served_type = (response.headers.get("Content-Type") or "").split(";")[0].strip().lower()
        if served_type in ("text/html", "application/json", "text/plain"):
            response.close()
            raise DirectMediaError(f"The server answered with a {served_type} page, not the file.")

        if total is None:  # a blind start (no probe): the answer says the size
            if response.status == 206:
                total = _total_from_content_range(response.headers.get("Content-Range", "") or "")
            else:
                total = _content_length(response)
        if response.status == 200 and have:
            # Range ignored: this body restarts from zero, so the .part does too. Read
            # this answer rather than asking again: a one-shot link has no second answer.
            part.unlink(missing_ok=True)
            have = 0

        written = 0
        try:
            with response, part.open("ab") as handle:
                while True:
                    block = response.read(READ_CHUNK)
                    if not block:
                        break
                    handle.write(block)
                    have += len(block)
                    written += len(block)
                    if progress_hook:
                        progress_hook(have, total)
        except _TRANSPORT_ERRORS as exc:
            if written:
                # Real progress survived the failure: resume instead of erroring.
                attempt = 0
                continue
            if attempt < len(RETRY_DELAYS):
                continue
            raise DirectMediaError(
                f"Transfer stopped after {_human(have)}: {exc}"
            ) from exc

        if written == 0:
            # A successful but empty answer at a valid offset is the server
            # refusing to serve more, not a flaky connection.
            if have == 0:
                raise CappedMediaError(url, total)
            break
        attempt = 0

    truncated = total is not None and have < total
    if truncated and not keep_partial:
        raise DirectMediaError(f"The transfer was cut at {_human(have)} of {_human(total)}: kept as .part to resume.")
    if have == 0:
        if total == 0:
            raise DirectMediaError("The file on the server is empty.")
        raise CappedMediaError(url, total)
    part.replace(target)
    return DirectDownloadResult(
        path=target,
        total_size=total,
        downloaded=have,
        truncated=truncated,
        cap_offset=have if truncated else None,
        content_type=probe.content_type,
        resumed_from=resumed_from,
    )


def describe_limit(result: DirectDownloadResult) -> str:
    """Message for a link that only served part of the file."""
    served = _human(result.downloaded)
    if result.total_size:
        whole = _human(result.total_size)
        share = f"{result.downloaded / result.total_size * 100:.0f}%"
    else:
        whole, share = "unknown size", "an unknown share"
    return (
        f"This is a limited link: the server serves {served} ({share} of {whole}) "
        "and answers with zero bytes for every offset after that. The limit is signed "
        "into the link, so the rest of the file cannot be fetched with this URL. "
        f"Kept what was served: {result.path.name}"
    )

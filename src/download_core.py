from __future__ import annotations

import html as html_lib
import json
import os
import random
import re
import shutil
import string
import time
from pathlib import Path
from urllib.parse import urljoin, urlparse

try:
    from .direct_download import (
        DirectDownloadResult,
        DirectMediaError,
        MediaProbe,
        derive_media_filename,
        describe_limit,
        download_direct_media,
        file_is_intact,
        is_preview_url,
        looks_like_media_url,
        probe_media,
        sanitize_filename,
    )
    from .browser_sniff import catch_media, leech_in_browser
    from .host_resolvers import (
        KatfileAccessError,
        decode_page,
        gofile_files,
        is_file_locker,
        is_katfile_url,
        is_twitter_status,
        list_dood_folder,
        list_landing_folder,
        multiup_mirrors,
        PROXY_KEY,
        resolve_link,
        twitter_media,
        unobfuscate,
    )
except ImportError:  # running src/download_core.py directly
    from direct_download import (
        DirectDownloadResult,
        DirectMediaError,
        MediaProbe,
        derive_media_filename,
        describe_limit,
        download_direct_media,
        file_is_intact,
        is_preview_url,
        looks_like_media_url,
        probe_media,
        sanitize_filename,
    )
    from browser_sniff import catch_media, leech_in_browser
    from host_resolvers import (
        KatfileAccessError,
        decode_page,
        gofile_files,
        is_file_locker,
        is_katfile_url,
        is_twitter_status,
        list_dood_folder,
        list_landing_folder,
        multiup_mirrors,
        PROXY_KEY,
        resolve_link,
        twitter_media,
        unobfuscate,
    )


ROOT = Path(__file__).resolve().parent.parent
DOWNLOAD_DIR = ROOT / "downloads"
DOWNLOAD_DIR.mkdir(parents=True, exist_ok=True)

# yt-dlp's KnownPiracyIE refuses whole sites with a hard "[Piracy] ... no longer
# supported" error before this app (which resolves those links itself) ever runs.
# The whole blocklist is dropped here: URLS cleared and _VALID_URL nulled so it
# never matches, and the normal extractors + page fallbacks get their chance.
def _drop_ytdlp_piracy_blocklist() -> None:
    """Disable yt-dlp's "[Piracy] site not supported" refusal for every listed host."""
    try:
        from yt_dlp.extractor import unsupported
    except ImportError:  # yt-dlp moved its layouts before; nothing to patch
        return
    cls = getattr(unsupported, "KnownPiracyIE", None)
    if cls is None:
        return
    cls.URLS = ()
    cls._VALID_URL = False  # yt-dlp's own "never matches" sentinel
    if "_VALID_URL_RE" in cls.__dict__:  # drop any regex cached before this patch
        delattr(cls, "_VALID_URL_RE")


_drop_ytdlp_piracy_blocklist()

HISTORY_FILE = ROOT / "history.json"
MAX_HISTORY = 500

FORMATS = {
    # Prefer MP4 video + M4A audio because Android playback/sharing
    # tends to be more reliable with those containers/codecs than WebM.
    "Best": {
        "ffmpeg": "bv*[ext=mp4]+ba[ext=m4a]/b[ext=mp4]/best",
        "direct": "b[ext=mp4]/best[ext=mp4]/b/best",
    },
    "Video <= 480p": {
        "ffmpeg": "bv*[height<=480][ext=mp4]+ba[ext=m4a]/b[height<=480][ext=mp4]/b[height<=480]/best[height<=480]/best",
        "direct": "b[height<=480][ext=mp4]/best[height<=480][ext=mp4]/b[height<=480]/best[height<=480]/b/best",
    },
    "Video <= 360p": {
        "ffmpeg": "bv*[height<=360][ext=mp4]+ba[ext=m4a]/b[height<=360][ext=mp4]/b[height<=360]/best[height<=360]/best",
        "direct": "b[height<=360][ext=mp4]/best[height<=360][ext=mp4]/b[height<=360]/best[height<=360]/b/best",
    },
    "Audio only": {
        "ffmpeg": "bestaudio[ext=m4a]/bestaudio[acodec^=mp4a]/bestaudio/best",
        "direct": "bestaudio[ext=m4a]/bestaudio[acodec^=mp4a]/bestaudio/best",
    },
    "Audio only (.mp3)": {
        "ffmpeg": "bestaudio/best",
        "direct": None,
    },
    "Video <= 720p": {
        "ffmpeg": "bv*[height<=720][ext=mp4]+ba[ext=m4a]/b[height<=720][ext=mp4]/b[height<=720]/best",
        "direct": "b[height<=720][ext=mp4]/best[height<=720][ext=mp4]/b[height<=720]/best[height<=720]/b/best",
    },
}

TIKTOK_SHORT_HOSTS = {
    "vm.tiktok.com",
    "vt.tiktok.com",
}

TIKTOK_PATH_PREFIXES = (
    "/video/",
    "/t/",
)

FACEBOOK_HOST_TOKENS = (
    "facebook",
    "fb.watch",
)

INSTAGRAM_HOST_TOKENS = (
    "instagram.com",
)

TIKTOK_FORMATS = {
    # Prefer extractor variants whose format id is not the TikTok
    # download endpoint. yt-dlp's TikTok extractor marks the direct
    # download formats as watermarked.
    "Best": {
        "ffmpeg": (
            "bv*[format_id!^=download][ext=mp4]+ba[ext=m4a]/"
            "b[format_id!^=download][ext=mp4]/"
            "bv*[format_id!^=download]+ba/"
            "b[format_id!^=download]/"
            "bv*[ext=mp4]+ba[ext=m4a]/"
            "b[ext=mp4]/best"
        ),
        "direct": (
            "b[format_id!^=download][ext=mp4]/"
            "b[format_id!^=download]/"
            "b[ext=mp4]/best"
        ),
    },
    "Video <= 720p": {
        "ffmpeg": (
            "bv*[height<=720][format_id!^=download][ext=mp4]+ba[ext=m4a]/"
            "b[height<=720][format_id!^=download][ext=mp4]/"
            "bv*[height<=720][format_id!^=download]+ba/"
            "b[height<=720][format_id!^=download]/"
            "bv*[height<=720][ext=mp4]+ba[ext=m4a]/"
            "b[height<=720][ext=mp4]/best[height<=720]/best"
        ),
        "direct": (
            "b[height<=720][format_id!^=download][ext=mp4]/"
            "b[height<=720][format_id!^=download]/"
            "b[height<=720][ext=mp4]/best[height<=720]/best"
        ),
    },
    "Video <= 480p": {
        "ffmpeg": (
            "bv*[height<=480][format_id!^=download][ext=mp4]+ba[ext=m4a]/"
            "b[height<=480][format_id!^=download][ext=mp4]/"
            "bv*[height<=480][format_id!^=download]+ba/"
            "b[height<=480][format_id!^=download]/"
            "bv*[height<=480][ext=mp4]+ba[ext=m4a]/"
            "b[height<=480][ext=mp4]/best[height<=480]/best"
        ),
        "direct": (
            "b[height<=480][format_id!^=download][ext=mp4]/"
            "b[height<=480][format_id!^=download]/"
            "b[height<=480][ext=mp4]/best[height<=480]/best"
        ),
    },
    "Video <= 360p": {
        "ffmpeg": (
            "bv*[height<=360][format_id!^=download][ext=mp4]+ba[ext=m4a]/"
            "b[height<=360][format_id!^=download][ext=mp4]/"
            "bv*[height<=360][format_id!^=download]+ba/"
            "b[height<=360][format_id!^=download]/"
            "bv*[height<=360][ext=mp4]+ba[ext=m4a]/"
            "b[height<=360][ext=mp4]/best[height<=360]/best"
        ),
        "direct": (
            "b[height<=360][format_id!^=download][ext=mp4]/"
            "b[height<=360][format_id!^=download]/"
            "b[height<=360][ext=mp4]/best[height<=360]/best"
        ),
    },
}

WATERMARK_FILTERS = {
    "TikTok": ["-vf", "delogo=x=900:y=100:w=200:h=200:show=0"],
    "Instagram": ["-vf", "delogo=x=820:y=80:w=160:h=160:show=0"],
    "Facebook": ["-vf", "delogo=x=850:y=60:w=220:h=180:show=0"],
}

WATERMARK_CHOICES = ["Auto", "TikTok", "Instagram", "Facebook", "None"]
VISIBLE_FORMAT_ORDER = ("Best", "Video <= 480p", "Video <= 360p")


def get_available_formats(*, ffmpeg_available: bool) -> tuple[str, ...]:
    available: list[str] = []
    for label, selectors in FORMATS.items():
        if ffmpeg_available or selectors["direct"] is not None:
            available.append(label)
    return tuple(available)


def get_visible_formats(*, ffmpeg_available: bool) -> tuple[str, ...]:
    visible: list[str] = []
    for label in VISIBLE_FORMAT_ORDER:
        selectors = FORMATS[label]
        if ffmpeg_available or selectors["direct"] is not None:
            visible.append(label)
    return tuple(visible)


def publish_result_succeeded(result: dict | None) -> bool:
    if not isinstance(result, dict):
        return False
    if "ok" in result:
        return bool(result["ok"])
    return bool(str(result.get("uri", "")).strip())


def vault_item_succeeded(item: dict | None) -> bool:
    if not isinstance(item, dict):
        return False
    path_value = str(item.get("path", "")).strip()
    return bool(path_value) and Path(path_value).exists()


def resolve_format_selector(
    selected_format: str,
    *,
    ffmpeg_available: bool,
    platform: str | None = None,
) -> str:
    selectors = FORMATS[selected_format]
    if platform == "TikTok" and selected_format in TIKTOK_FORMATS:
        selectors = TIKTOK_FORMATS[selected_format]
    selector_key = "ffmpeg" if ffmpeg_available else "direct"
    selector = selectors[selector_key]
    if selector is None:
        raise RuntimeError("FFmpeg is required to convert audio downloads to MP3 but was not detected.")
    return selector


def load_history(history_file: Path = HISTORY_FILE) -> list[dict]:
    if not history_file.exists():
        return []
    try:
        history = json.loads(history_file.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return []
    # Newest entries are appended last: keep the tail, like save_history.
    return history[-MAX_HISTORY:] if isinstance(history, list) else []


def save_history(history: list[dict], history_file: Path = HISTORY_FILE) -> None:
    history_file.write_text(json.dumps(history[-MAX_HISTORY:], indent=2), encoding="utf-8")


def normalize_url(url: str) -> str:
    parsed = urlparse(url)
    host = parsed.netloc.lower()
    path = (parsed.path or "").lower()

    if "tiktok" in host:
        # Only a bare profile page ("/@user") is rejected; video, photo,
        # embed, /v/ and short links all go to yt-dlp.
        if host in TIKTOK_SHORT_HOSTS or path.startswith(TIKTOK_PATH_PREFIXES):
            return url
        if not re.fullmatch(r"/?(@[^/]+/?)?", path):
            return url
        raise ValueError(
            "TikTok link must be the video link, not the profile. Use a URL like /@user/video/<id>."
        )
    if any(token in host for token in INSTAGRAM_HOST_TOKENS):
        # Instagram media URLs can resolve through several shapes:
        # /p/, /reel/, /reels/, /tv/, /stories/, highlights, profile
        # pages, and app-generated share links that may redirect before
        # landing on the final media URL. Let yt-dlp decide which ones
        # are directly downloadable instead of rejecting valid links in
        # pre-validation.
        return url
    if any(token in host for token in FACEBOOK_HOST_TOKENS):
        # Facebook media comes in many URL shapes: reels, story.php,
        # posts with attached video, watch links, fb.watch short links,
        # events, group posts, and other redirects. Let yt-dlp decide
        # whether a specific Facebook URL resolves to downloadable media
        # instead of rejecting valid links in our own pre-validation.
        return url

    return url


def resolve_watermark_choice(choice: str, platform: str) -> str | None:
    if choice == "Auto":
        return None
    if choice == "None":
        return None
    return choice if choice in WATERMARK_FILTERS else None


def named_outtmpl(download_dir: Path, title: str | None = None) -> str:
    """Output template; a known title replaces the one yt-dlp would pick (a bare
    manifest is always "playlist", a CDN file a hash)."""
    if not title:
        return str(download_dir / "%(title).150B [%(id).40B].%(ext)s")
    from yt_dlp.utils import sanitize_filename

    # Captions carry newlines/emoji: one line, 150 bytes, like the normal outtmpl.
    name = sanitize_filename(" ".join(title.split())).encode()[:150].decode(errors="ignore").replace("%", "%%")
    return str(download_dir / f"{name} [%(id).40B].%(ext)s")


def build_yt_dlp_options(
    *,
    download_dir: Path,
    selected_format: str,
    platform: str | None = None,
    format_selector_override: str | None = None,
    proxy_value: str | None = None,
    subtitles: bool = False,
    thumbnails: bool = False,
    watermark_filter_key: str | None = None,
    ffmpeg_location: Path | None = None,
    prefer_mp4_merge: bool = True,
    cookies_from_browser: str | None = None,
    title: str | None = None,
) -> dict:
    ffmpeg_available = ffmpeg_location is not None
    options: dict = {
        "format": format_selector_override
        or resolve_format_selector(
            selected_format,
            ffmpeg_available=ffmpeg_available,
            platform=platform,
        ),
        # TikTok/IG/FB titles are the full caption (emoji, hashtags); cap the
        # name in bytes so it stays under Android's 255-byte filename limit.
        # The id keeps carousel items (same title) from skipping each other
        # as "already downloaded", and is capped too: for a direct media URL
        # yt-dlp's id is the whole signed query string, which pushed paths past
        # the 260-char Windows limit.
        "outtmpl": named_outtmpl(download_dir, title),
        # IG/FB serve DASH fragments: fetch several at once.
        "concurrent_fragment_downloads": 4,
        "noplaylist": True,
        "overwrites": False,
        "quiet": False,
        "socket_timeout": 25,
        "retries": 3,
        "fragment_retries": 3,
        "extractor_retries": 2,
    }
    if proxy_value:
        options["proxy"] = proxy_value
    if cookies_from_browser:
        # Some hosts (filestore.app etc.) sign a byte-capped "limited_view" URL
        # for anonymous visitors and a full "full_view" URL for the logged-in
        # owner. Reusing the owner's browser session lets the page mint the full
        # link. Accepts "chrome" or "chrome:Profile 1"; yt-dlp wants a tuple.
        parts = tuple(cookies_from_browser.split(":", 1))
        options["cookiesfrombrowser"] = parts
    if thumbnails:
        options["writethumbnail"] = True
    if subtitles:
        options.update({
            "writesubtitles": True,
            "writeautomaticsub": True,
            "allsubtitles": True,
        })
    if ffmpeg_location:
        options["ffmpeg_location"] = str(ffmpeg_location)

    if selected_format == "Audio only (.mp3)":
        options["postprocessors"] = [{
            "key": "FFmpegExtractAudio",
            "preferredcodec": "mp3",
            "preferredquality": "192",
        }]
        return options

    if selected_format != "Audio only" and ffmpeg_location and prefer_mp4_merge:
        options["merge_output_format"] = "mp4"

    if watermark_filter_key and watermark_filter_key in WATERMARK_FILTERS:
        if not ffmpeg_location:
            raise RuntimeError("FFmpeg is required for watermark removal but was not detected.")
        options.setdefault("postprocessor_args", {})
        options["postprocessor_args"].setdefault("default", []).extend(WATERMARK_FILTERS[watermark_filter_key])

    return options


def build_download_attempts(
    selected_format: str,
    *,
    ffmpeg_available: bool,
    platform: str | None = None,
) -> tuple[dict[str, object], ...]:
    attempts: list[dict[str, object]] = []
    video_fallback_chains = {
        "Best": ("Best", "Video <= 720p", "Video <= 480p", "Video <= 360p"),
        "Video <= 480p": ("Video <= 480p", "Video <= 360p"),
        "Video <= 360p": ("Video <= 360p",),
    }

    def add_attempt(
        attempt_format: str,
        *,
        attempt_ffmpeg_available: bool,
        prefer_mp4_merge: bool,
        is_fallback: bool,
    ) -> None:
        selector = resolve_format_selector(
            attempt_format,
            ffmpeg_available=attempt_ffmpeg_available,
            platform=platform,
        )
        candidate = {
            "selected_format": attempt_format,
            "format_selector_override": selector,
            "prefer_mp4_merge": prefer_mp4_merge,
            "is_fallback": is_fallback,
        }
        for existing in attempts:
            if (
                existing["selected_format"] == candidate["selected_format"]
                and existing["format_selector_override"] == candidate["format_selector_override"]
                and bool(existing["prefer_mp4_merge"]) == bool(candidate["prefer_mp4_merge"])
            ):
                return
        attempts.append(candidate)

    add_attempt(
        selected_format,
        attempt_ffmpeg_available=ffmpeg_available,
        prefer_mp4_merge=ffmpeg_available and selected_format != "Audio only",
        is_fallback=False,
    )

    if selected_format == "Audio only (.mp3)":
        add_attempt(
            "Audio only",
            attempt_ffmpeg_available=ffmpeg_available,
            prefer_mp4_merge=False,
            is_fallback=True,
        )
        return tuple(attempts)

    if selected_format in video_fallback_chains:
        direct_selected_selector = resolve_format_selector(
            selected_format,
            ffmpeg_available=False,
            platform=platform,
        )
        first_attempt = attempts[0]
        if (
            first_attempt["format_selector_override"] != direct_selected_selector
            or bool(first_attempt["prefer_mp4_merge"])
        ):
            add_attempt(
                selected_format,
                attempt_ffmpeg_available=False,
                prefer_mp4_merge=False,
                is_fallback=True,
            )

        for fallback_format in video_fallback_chains[selected_format][1:]:
            add_attempt(
                fallback_format,
                attempt_ffmpeg_available=False,
                prefer_mp4_merge=False,
                is_fallback=True,
            )

    return tuple(attempts)


# Errors where the post itself can't be fetched: a different format selector
# re-extracts the same page and fails the same way, just slower.
FINAL_DOWNLOAD_ERROR_TOKENS = (
    "unsupported url",
    "login required",
    "private",
    "cannot parse data",
    "content is not available",
    "video unavailable",
    "rate-limit",
    "429",
    "404",
    "has been removed",
)


def should_try_next_attempt(exc: BaseException) -> bool:
    message = str(exc).lower()
    if "requested format" in message:
        return True
    return not any(token in message for token in FINAL_DOWNLOAD_ERROR_TOKENS)


# yt-dlp saying "Unsupported URL" means it has no extractor for the host, not
# that the link is broken. A 404 or a network error is a real failure and must
# still surface as an error instead of being queued.
# A Cloudflare challenge also counts: download_from_page retries it impersonating a browser.
_UNEXTRACTABLE_TOKENS = ("unsupported url", "no suitable extractor", "unable to extract", "anti-bot challenge")


def is_unextractable(exc: BaseException) -> bool:
    """True when yt-dlp simply has no extractor for this URL."""
    return any(token in str(exc).lower() for token in _UNEXTRACTABLE_TOKENS)


def guess_platform(url: str) -> str:
    host = urlparse(url).netloc.lower()
    if "tiktok" in host:
        return "TikTok"
    if "instagram" in host:
        return "Instagram"
    if "facebook" in host or "fb.watch" in host:
        return "Facebook"
    if "youtube" in host or "youtu.be" in host:
        return "YouTube"
    if "twitter" in host or host == "x.com" or host.endswith(".x.com"):
        return "X (Twitter)"
    return "Unknown"


def format_size(size: int | None) -> str:
    if not size or size <= 0:
        return "?"
    value = float(size)
    for unit in ["B", "KB", "MB", "GB"]:
        if value < 1024:
            return f"{value:.1f} {unit}"
        value /= 1024
    return f"{value:.1f} TB"


def extract_urls(text: str) -> list[str]:
    """Every http(s) URL in pasted/shared text, in order.

    Share text wraps one link in a caption, but users also paste several links at
    once, separated by one or more spaces (or newlines/tabs): every link is kept
    so a batch can be queued in one go. Also split: links glued together
    ("…/d/Ahttps://…") and ones joined by , ; | or their full-width forms. A link
    inside a query ("?url=https://…") stays whole: "=" is not a letter or digit.
    """
    # Only cut where another link starts: a comma inside one (CDN "w_100,h_100") stays.
    text = re.sub(r"(?:[,;|，；、｜]|(?<=[A-Za-z0-9/]))(?=https?://)", " ", text or "")
    return [match.rstrip(".,;:!?)]}>\"'，；。、") for match in re.findall(r"https?://\S+", text)]


def extract_url(text: str) -> str:
    """First http(s) URL in pasted/shared text ("Mira esto https://vm.tiktok.com/x/ #fyp")."""
    urls = extract_urls(text)
    return urls[0] if urls else ""


# Page JSON keys that hold the playable file (TikTok, FB, IG, JSON-LD, players).
_MEDIA_KEYS = r"playAddr|downloadAddr|playable_url_quality_hd|playable_url|browser_native_hd_url|browser_native_sd_url|video_url|contentUrl|playUrl|embedUrl|file"
_MEDIA_EXT = r"\.(?:mp4|m3u8|mpd|webm|mov)(?:[?#][^\s\"'<>\\|]*)?"
# Iframes that are never the player (captcha, comments, share widgets, ads): each
# one would burn a candidate slot and a nested page fetch before the real video.
# ponytail: hand list, extend when a new widget shows up in [SNIFF] logs
_NOT_A_PLAYER = re.compile(
    r"^https?://(?:[^/]*\.)?(?:google\.com/recaptcha|recaptcha\.net|hcaptcha\.com|challenges\.cloudflare\.com"
    r"|googletagmanager\.com|doubleclick\.net|googlesyndication\.com|disqus\.com|facebook\.com/plugins"
    r"|platform\.twitter\.com|addthis\.com|sharethis\.com)"
    # Bot-check pages under any name (challenge.magnific.com on videvo): the browser fallback gets past them.
    r"|^https?://[^/]*(?:challenge|captcha)[^/]*/",
    re.IGNORECASE,
)


def _unpack(html: str) -> str:
    """Page plus its hidden code: packed players and atob() blobs, decoded."""
    from yt_dlp.utils import decode_packed_codes

    # Packed players (luluvdo, filelions, streamwish, mixdrop...) hide the jwplayer
    # sources inside eval(function(p,a,c,k,e,d){...}): unpack them first.
    for chunk in html.split("eval(function(p,a,c,k,e,d)")[1:]:
        try:
            html = decode_packed_codes(chunk) + "\n" + html
        except Exception:  # noqa: BLE001 - not a real packer block
            pass
    return unobfuscate(html)


def sniff_media(html: str, base_url: str = "") -> tuple[str, list[str]]:
    """(page title, direct video URLs) found in a page, best guess first."""
    html = _unpack(html)
    # Undo JSON/HTML escaping so "https:\/\/x.mp4?a=1&b=2" becomes a real URL.
    text = re.sub(r"\\u002[fF]", "/", html).replace("\\/", "/").replace("\\u0026", "&").replace("&amp;", "&")
    # Full MP4s (IG video_versions, FB/TikTok JSON) beat og:video, which can be a video-only DASH track.
    found = re.findall(r"\"video_versions\"\s*:\s*\[\{[^\]]*?\"url\"\s*:\s*\"(https?://[^\"]+)\"", text)
    found += re.findall(rf"\"(?:{_MEDIA_KEYS})\"\s*:\s*\"(https?://[^\"]+)\"", text)
    found += re.findall(r"<meta[^>]+(?:og:video(?::secure_url|:url)?|twitter:player:stream)[\"'][^>]*content=[\"']([^\"']+)", text)
    found += [urljoin(base_url, u) for u in re.findall(r"<(?:video|source)[^>]+src=[\"']([^\"']+)", text)]
    # A jav-noni style WordPress post holds no media at all, only the player
    # page: og:video, JSON-LD embedUrl and the iframe all name the same luluvdo
    # or playmogo page, which download_from_page then resolves.
    found += [urljoin(base_url, u) for u in re.findall(r"<(?:iframe|embed)[^>]+src=[\"']([^\"']+)", text)]
    found += re.findall(rf"https?://[^\s\"'<>\\|]+?{_MEDIA_EXT}", text)
    # jwplayer/videojs/clappr configs often name a same-site path: sources: [{file: "/hls/x.m3u8"}]
    found += [urljoin(base_url, u) for u in re.findall(rf"\b(?:file|src|source|hls)\s*:\s*[\"']([^\"'\s]+?{_MEDIA_EXT})[\"']", text)]
    title = re.search(r"<meta[^>]+og:title[\"'][^>]*content=[\"']([^\"']+)|<title[^>]*>([^<]+)", text)
    urls = [u for u in dict.fromkeys(found) if u.startswith("http") and not re.search(r"\.(?:jpe?g|png|webp|gif|js|css)(?:\?|$)", u) and not _NOT_A_PLAYER.search(u)]
    return (html_lib.unescape(next((g for g in title.groups() if g), "")).strip() if title else ""), urls


def download_from_page(
    url: str,
    options: dict,
    _depth: int = 0,
    status_callback=None,
) -> dict | None:
    """Last resort after every yt-dlp attempt failed: pull a video URL out of the page itself.

    Also follows indirection: jav-noni.live and similar WordPress fronts publish
    no media at all, only a link to the real player page (luluvdo, luluvid,
    playmogo, vidara.to), so a candidate that yt-dlp cannot handle is retried as
    a page instead of being given up on.

    Order, cheapest and most precise first: share-link APIs and Real-Debrid
    (host_resolvers.resolve_link), known player decoders (decode_page), the
    generic page sniff, and finally a real browser (browser_sniff.catch_media).
    File lockers (ddownload, tezfiles...) skip the sniffing: without debrid the
    user finishes the host's free steps in a visible browser (leech_in_browser).
    """
    import yt_dlp

    if _depth > 3:  # WordPress post -> player -> player is already unusual
        print(f"[SNIFF] embed nesting too deep at {url[:100]}")
        return None
    # X/Twitter status: yt-dlp tombstones age-restricted tweets (see
    # download_twitter_status), so read the media from a mirror instead.
    if _depth == 0 and is_twitter_status(url):
        info = download_twitter_status(url, options)
        if info is not None:
            return info
    proxy_value = options.get("proxy")
    # MultiUp: one upload on many hosts. Each live copy is tried as if pasted,
    # no-account hosts (1fichier free, gofile, pixeldrain) first.
    if _depth == 0:
        for mirror in multiup_mirrors(url, proxy=proxy_value):
            info = download_from_page(mirror, options)
            if info is not None:
                return info
    options = {k: v for k, v in options.items() if k != "format"}
    options["http_headers"] = {**options.get("http_headers", {}), "Referer": url}
    # Same YoutubeDL for page and file: TikTok's CDN wants the cookies the page sets.
    with yt_dlp.YoutubeDL(options) as ydl:
        # gofile: every file, subfolders too, each at its own path; intact copies are skipped.
        listed = gofile_files(url, proxy=proxy_value)
        if listed:
            folder = _share_folder(ydl, url)
            infos = [info for info in (download_listed_file(entry, folder, proxy_value) for entry in listed) if info]
            print(f"[RESOLVE] {len(infos)}/{len(listed)} file(s) complete from {url[:80]}")
            if infos:
                return _combine_infos(infos)
        # Debrid only for the link the user pasted, not for every ad iframe on the way.
        # gofile already answered above: asking it again would only repeat the failure.
        resolve_options = {"proxy": proxy_value, "debrid": _depth == 0}
        if status_callback is not None:
            resolve_options["status_callback"] = status_callback
        # Katfile Turnstile errors propagate to the queue as background errors;
        # do not open a visible browser from this resolver.
        resolved = [] if listed or is_gofile_folder(url) else resolve_link(url, **resolve_options)
        if len(resolved) == 1:
            info = _download_resolved(ydl, *resolved[0], proxy_value)
            # A one-shot link (katfile) is spent after one failed or cut transfer: ask for
            # a new one, which resumes the .part (or restarts it: katfile ignores Range).
            retries = 0 if is_katfile_url(url) else (20 if PROXY_KEY in resolved[0][1] else 0)
            for _ in range(retries):  # one-shot links from other hosts may need a fresh copy after a cut transfer
                if info is not None:
                    break
                print("[RESOLVE] one-shot link failed: resolving a new one on another exit")
                resolved = resolve_link(url, proxy=proxy_value, debrid=_depth == 0)
                if len(resolved) != 1:
                    break
                info = _download_resolved(ydl, *resolved[0], proxy_value)
            if info is not None:
                return info
        elif resolved:
            # A share folder (a debrid-unlocked folder) vouched for several
            # files: take them all, not just the first one in the listing.
            folder = _share_folder(ydl, url)
            infos = []
            for media_url, headers in resolved:
                info = _download_resolved(ydl, media_url, headers, proxy_value, folder)
                if info is not None:
                    infos.append(info)
            if infos:
                print(f"[RESOLVE] saved {len(infos)}/{len(resolved)} file(s) from {url[:80]}")
                return _combine_infos(infos)
        if is_file_locker(url):
            # The file only exists behind the free-download steps: nothing to sniff.
            if is_katfile_url(url):
                return None
            return _download_with_user(ydl, url, proxy_value) if _depth == 0 else None
        try:
            html = _fetch_page(ydl, url)
        except Exception as exc:  # noqa: BLE001
            print(f"[SNIFF] page fetch failed: {exc!a}")
            return _download_via_browser(ydl, url, proxy_value) if _depth == 0 else None
        for media_url, headers in decode_page(_unpack(html), url, lambda page: _fetch_page(ydl, page)):
            info = _download_resolved(ydl, media_url, headers, proxy_value)
            if info is not None:
                return info
        title, media_urls = sniff_media(html, url)
        # DoodStream and its mirror domains (playmogo, dood.*, ...): the player JS
        # builds the file URL from /pass_md5/, so no URL is in the page itself.
        pass_md5 = re.search(r"['\"](/pass_md5/[^'\"]+)", html)
        if pass_md5:
            try:
                base = _fetch_page(ydl, urljoin(url, pass_md5.group(1))).strip()
                token = pass_md5.group(1).rsplit("/", 1)[-1]
                noise = "".join(random.choices(string.ascii_letters + string.digits, k=10))
                media_urls.insert(0, f"{base}{noise}?token={token}&expiry={int(time.time() * 1000)}")
            except Exception as exc:  # noqa: BLE001
                print(f"[SNIFF] pass_md5 failed: {exc!a}")
        media_urls = _rank_candidates(media_urls, {"Referer": url}, proxy_value)
        print(f"[SNIFF] {len(media_urls)} candidate(s) in {url}")
        if title:  # CDN file "ids" are 200-char path segments: keep 40 bytes
            outtmpl = ydl.params["outtmpl"]  # yt-dlp turned the string into {"default": ...}
            outtmpl["default"] = named_outtmpl(Path(outtmpl["default"]).parent, title)
        for media_url in media_urls[:4]:  # ponytail: first 4 guesses, rank by resolution if wrong picks show up
            if looks_like_media_url(media_url):
                # Sniffed a bare file URL: yt-dlp's generic extractor cannot get
                # past a server that truncates the response, so fetch it directly.
                info = _download_media_url_direct(media_url, proxy_value=proxy_value, headers=_session_headers(ydl, media_url, {"Referer": url}), dest_dir=_dest_dir(ydl))
                if info is not None:
                    return info
                continue
            try:
                return ydl.extract_info(media_url, download=True)
            except Exception as exc:  # noqa: BLE001
                print(f"[SNIFF] {media_url[:100]} failed: {exc!a}")
                # Purely additive: anything yt-dlp can still handle never
                # reaches this branch, so a bare HLS/php endpoint keeps its
                # existing chance before the page is treated as an embed.
                info = download_from_page(media_url, options, _depth=_depth + 1)
                if info is not None:
                    return info
        if _depth == 0:
            return _download_via_browser(ydl, url, proxy_value)
    return None


def _rank_candidates(urls: list[str], headers: dict[str, str], proxy_value: str | None) -> list[str]:
    """Sniffed URLs in page order, with previews and dead files moved last.

    Pages carry hover previews and trailers next to the video, often earlier in
    the HTML; a name check catches most, and the size catches the rest: a
    preview weighs a few MB, the video hundreds. Size only demotes, it never
    promotes: pages also list related videos (pexels), and a bigger one of those
    is still the wrong video. Manifests and player pages keep their slots.
    """
    urls = sorted(urls, key=is_preview_url)  # stable: page order otherwise
    files = [u for u in urls if looks_like_media_url(u)][:6]  # ponytail: probe 6 at most, one request each
    if len(files) < 2:
        return urls
    sizes = {}
    for file_url in files:
        try:
            sizes[file_url] = probe_media(file_url, headers=headers, proxy=proxy_value, timeout=10).total_size or 0
        except DirectMediaError:
            sizes[file_url] = -1
    biggest = max(sizes.values())
    small = {u for u, size in sizes.items() if size == -1 or 0 < size < biggest / 4}
    ordered = iter(sorted(files, key=lambda u: (is_preview_url(u), u in small)))
    return [next(ordered) if u in sizes else u for u in urls]


def _dest_dir(ydl) -> Path:
    """Folder yt-dlp saves into, so direct downloads land beside them (Android picks its own)."""
    outtmpl = ydl.params.get("outtmpl")
    template = outtmpl.get("default") if isinstance(outtmpl, dict) else outtmpl
    return Path(template).parent if template else DOWNLOAD_DIR


def _options_dest_dir(options: dict) -> Path:
    """Same folder, read from a plain options dict (before a YoutubeDL exists)."""
    outtmpl = options.get("outtmpl")
    template = outtmpl.get("default") if isinstance(outtmpl, dict) else outtmpl
    return Path(template).parent if template else DOWNLOAD_DIR


def download_twitter_status(url: str, options: dict) -> dict | None:
    """Download the video in an X/Twitter status without yt-dlp.

    yt-dlp trusts Twitter's guest GraphQL, which tombstones age-restricted
    ("sensitive") posts and answers "No video could be found in this tweet"
    even when the tweet holds a video. twitter_media reads the same media from a
    FixTweet mirror, with a title worth naming the file after.
    """
    proxy_value = options.get("proxy")
    title, media = twitter_media(url, proxy=proxy_value)
    for media_url, headers in media:
        info = _download_media_url_direct(
            media_url,
            proxy_value=proxy_value,
            headers=headers,
            dest_dir=_options_dest_dir(options),
            filename=f"{title}.mp4" if title else None,
        )
        if info is not None:
            return info
    return None


def is_gofile_folder(url: str) -> bool:
    """A gofile.io/d/<code> share link: download_from_page handles it, not yt-dlp."""
    return re.match(r"https?://(?:www\.)?gofile\.io/d/[\w-]+", url or "") is not None


def _share_folder(ydl, url: str) -> Path:
    """A share folder lands in its own subfolder, named after its code (gofile.io/d/<code>)."""
    return _dest_dir(ydl) / sanitize_filename(urlparse(url).path.rstrip("/").rsplit("/", 1)[-1] or "folder")


def download_listed_file(entry: dict, root: Path, proxy_value: str | None) -> dict | None:
    """One file of a folder listing (gofile_files) saved at root/<its path>.

    Skipped when the copy on disk is complete (size and md5 match); a cut-off or
    corrupted copy is deleted and downloaded again, then checked once more.
    """
    target = root / entry["path"]
    size, md5 = entry.get("size"), entry.get("md5")
    if file_is_intact(target, size, md5):
        print(f"[SKIP] already complete: {target}")
        return {"title": target.stem, "ext": target.suffix.lstrip("."), "filename": str(target),
                "filepath": str(target), "filesize": target.stat().st_size, "skipped": True}
    if target.exists():
        print(f"[REDOWNLOAD] broken copy ({target.stat().st_size} bytes), fetching again: {target}")
        target.unlink()
    info = _download_media_url_direct(entry["link"], proxy_value=proxy_value, headers=entry.get("headers"),
                                      dest_dir=target.parent, filename=target.name)
    if info is not None and not file_is_intact(Path(info["filepath"]), size, md5):
        print(f"[DIRECT] {target.name} arrived damaged (size/md5 mismatch): run it again to retry")
        return None
    return info


def _download_resolved(ydl, media_url: str, headers: dict[str, str], proxy_value: str | None, dest_dir: Path | None = None) -> dict | None:
    """Fetch a URL a resolver vouched for: manifests through yt-dlp, anything else directly."""
    one_shot = None
    if PROXY_KEY in headers:  # bound to the exit IP that resolved it, and served once
        headers = dict(headers)
        proxy_value = headers.pop(PROXY_KEY)
        # A probe request would spend the link: start blind, the answer says the size.
        one_shot = MediaProbe(media_url, None, False, "", derive_media_filename(media_url))
    if re.search(r"\.(?:m3u8|mpd)(?:[?#]|$)", media_url):
        ydl.params["http_headers"].update(headers)
        try:
            return ydl.extract_info(media_url, download=True)
        except Exception as exc:  # noqa: BLE001
            print(f"[RESOLVE] {media_url[:100]} failed: {exc!a}")
            return None
    # No extension check: get_video?id=.., /api/file/<id> are files all the same.
    return _download_media_url_direct(media_url, proxy_value=proxy_value, headers=_session_headers(ydl, media_url, headers), dest_dir=dest_dir or _dest_dir(ydl), probe=one_shot)


def _session_headers(ydl, media_url: str, headers: dict[str, str]) -> dict[str, str]:
    """headers plus the cookies the page fetch left in ydl: direct downloads skip yt-dlp's jar,
    and CDNs (TikTok, Cloudflare clearance) refuse the file without them."""
    cookie = ydl.cookiejar.get_cookie_header(media_url)
    return {"Cookie": cookie, **headers} if cookie else headers


def _combine_infos(infos: list[dict]) -> dict:
    """One item carrying every file a share folder resolved to (gofile, debrid folders).

    The queue keeps one row per item, so the row reports the first file while
    requested_downloads lists them all: Android publishes every one of them.
    """
    first = dict(infos[0])
    first["filesize"] = sum(int(info.get("filesize") or 0) for info in infos)
    first["requested_downloads"] = [
        {"filepath": info.get("filepath"), "_filename": info.get("filepath")}
        for info in infos
        if info.get("filepath")
    ]
    return first


def _download_with_user(ydl, url: str, proxy_value: str | None) -> dict | None:
    path = leech_in_browser(url, _dest_dir(ydl), proxy=proxy_value)
    if path is None:
        return None
    return {
        "title": path.stem,
        "ext": path.suffix.lstrip("."),
        "filename": str(path),
        "filepath": str(path),
        "filesize": path.stat().st_size,
    }


def _download_via_browser(ydl, url: str, proxy_value: str | None) -> dict | None:
    for media_url, headers in catch_media(url, proxy=proxy_value)[:4]:
        if re.search(r"\.(?:m3u8|mpd)(?:[?#]|$)", media_url) or not looks_like_media_url(media_url):
            # A manifest, or a player endpoint: yt-dlp sorts out which it is.
            ydl.params["http_headers"].update(headers)
            try:
                return ydl.extract_info(media_url, download=True)
            except Exception as exc:  # noqa: BLE001
                print(f"[BROWSER] {media_url[:100]} failed: {exc!a}")
                continue
        info = _download_media_url_direct(media_url, proxy_value=proxy_value, headers=headers, dest_dir=_dest_dir(ydl))
        if info is not None:
            return info
    return None


def _fetch_page(ydl, url: str) -> str:
    """GET a page; on failure (Cloudflare 403) retry impersonating a browser via curl_cffi."""
    from yt_dlp.networking import Request
    from yt_dlp.networking.impersonate import ImpersonateTarget

    try:
        return ydl.urlopen(url).read(5_000_000).decode("utf-8", "replace")
    except Exception:  # noqa: BLE001
        request = Request(url, extensions={"impersonate": ImpersonateTarget()})
        return ydl.urlopen(request).read(5_000_000).decode("utf-8", "replace")


def _download_media_url_direct(
    media_url: str,
    *,
    proxy_value: str | None,
    headers: dict[str, str] | None = None,
    dest_dir: Path = DOWNLOAD_DIR,
    filename: str | None = None,
    probe: MediaProbe | None = None,
) -> dict | None:
    """Direct-download a bare media URL and shape it like a yt-dlp info dict."""
    try:
        # A probe-less (one-shot) link is spent after one cut: keep the .part for the next link.
        result = download_direct_media(media_url, dest_dir, proxy=proxy_value, headers=headers, filename=filename, probe=probe, keep_partial=probe is None)
    except (DirectMediaError, OSError) as exc:
        print(f"[DIRECT] {media_url[:100]} failed: {exc}")
        return None
    if result.truncated:
        print(f"[DIRECT] {describe_limit(result)}")
    return {
        "title": result.path.stem,
        "ext": result.path.suffix.lstrip("."),
        "filename": str(result.path),
        "filepath": str(result.path),
        "filesize": result.downloaded,
        "truncated": result.truncated,
    }


def download_media_url_direct(url: str, dest_dir: Path = DOWNLOAD_DIR, **kwargs) -> DirectDownloadResult:
    """Public entry point used by the UI for URLs that already name a file."""
    return download_direct_media(url, dest_dir, **kwargs)


def is_valid_url(url: str) -> bool:
    parsed = urlparse(url)
    return parsed.scheme in {"http", "https"} and bool(parsed.netloc)


def detect_ffmpeg_location() -> Path | None:
    env_location = os.environ.get("FFMPEG_LOCATION")
    candidates: list[Path] = []
    if env_location:
        candidates.append(Path(env_location))

    ffmpeg_path = shutil.which("ffmpeg")
    ffprobe_path = shutil.which("ffprobe")
    if ffmpeg_path and ffprobe_path:
        return Path(ffmpeg_path).resolve().parent

    candidates.extend([
        Path(r"C:\ffmpeg\bin"),
        Path(r"C:\ffmpeg"),
    ])

    for candidate in candidates:
        candidate = candidate.expanduser()
        if candidate.is_file():
            candidate = candidate.parent
        ffmpeg_bin = candidate / "ffmpeg.exe"
        ffprobe_bin = candidate / "ffprobe.exe"
        if ffmpeg_bin.exists() and ffprobe_bin.exists():
            return candidate.resolve()

    return None

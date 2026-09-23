from __future__ import annotations

import json
import os
import shutil
from pathlib import Path
from urllib.parse import urlparse


ROOT = Path(__file__).resolve().parent.parent
DOWNLOAD_DIR = ROOT / "downloads"
DOWNLOAD_DIR.mkdir(parents=True, exist_ok=True)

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
        return json.loads(history_file.read_text(encoding="utf-8"))[:MAX_HISTORY]
    except json.JSONDecodeError:
        return []


def save_history(history: list[dict], history_file: Path = HISTORY_FILE) -> None:
    history_file.write_text(json.dumps(history[-MAX_HISTORY:], indent=2), encoding="utf-8")


def normalize_url(url: str) -> str:
    parsed = urlparse(url)
    host = parsed.netloc.lower()
    path = (parsed.path or "").lower()

    if "tiktok" in host:
        if host in TIKTOK_SHORT_HOSTS or path.startswith(TIKTOK_PATH_PREFIXES):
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
) -> dict:
    ffmpeg_available = ffmpeg_location is not None
    options: dict = {
        "format": format_selector_override
        or resolve_format_selector(
            selected_format,
            ffmpeg_available=ffmpeg_available,
            platform=platform,
        ),
        "outtmpl": str(download_dir / "%(title)s.%(ext)s"),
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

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
CONFIG_FILE = ROOT / "config.json"

DEFAULT_CONFIG = {
    "save_history": False,
}

FORMATS = {
    # Use universal selectors that work for ANY site yt-dlp supports.
    # No hardcoded ext=mp4 filters — those break on sites that serve
    # webm, avi, or other containers. The merge step guarantees an MP4
    # output when ffmpeg is available; otherwise we take the best single
    # file the site offers natively.
    "Best": {
        "ffmpeg": "bv*+ba/b",
        "direct": "b/best",
    },
    "Audio only": {
        "ffmpeg": "ba/bestaudio/best",
        "direct": "bestaudio/best",
    },
    "Audio only (.mp3)": {
        "ffmpeg": "bestaudio/best",
        "direct": None,
    },
    "Video <= 720p": {
        "ffmpeg": "bv*[height<=720]+ba/b[height<=720]",
        "direct": "b[height<=720]/best",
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
}

WATERMARK_FILTERS = {
    "TikTok": ["-vf", "delogo=x=900:y=100:w=200:h=200:show=0"],
    "Instagram": ["-vf", "delogo=x=820:y=80:w=160:h=160:show=0"],
    "Facebook": ["-vf", "delogo=x=850:y=60:w=220:h=180:show=0"],
}

WATERMARK_CHOICES = ["Auto", "TikTok", "Instagram", "Facebook", "None"]


def get_available_formats(*, ffmpeg_available: bool) -> tuple[str, ...]:
    available: list[str] = []
    for label, selectors in FORMATS.items():
        if ffmpeg_available or selectors["direct"] is not None:
            available.append(label)
    return tuple(available)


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


def load_config() -> dict:
    try:
        data = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
        return {**DEFAULT_CONFIG, **data}
    except Exception:
        return dict(DEFAULT_CONFIG)


def save_config(config: dict) -> None:
    try:
        CONFIG_FILE.write_text(json.dumps(config, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception:
        pass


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
    proxy_value: str | None = None,
    subtitles: bool = False,
    thumbnails: bool = False,
    watermark_filter_key: str | None = None,
    ffmpeg_location: Path | None = None,
) -> dict:
    ffmpeg_available = ffmpeg_location is not None
    options: dict = {
        "format": resolve_format_selector(
            selected_format,
            ffmpeg_available=ffmpeg_available,
            platform=platform,
        ),
        "outtmpl": str(download_dir / "%(title)s.%(ext)s"),
        "noplaylist": True,
        "overwrites": False,
        "quiet": False,
        "extractor_retries": 3,
        "ignore_no_formats_error": True,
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

    if selected_format != "Audio only" and ffmpeg_location:
        options["merge_output_format"] = "mp4"

    if watermark_filter_key and watermark_filter_key in WATERMARK_FILTERS:
        if not ffmpeg_location:
            raise RuntimeError("FFmpeg is required for watermark removal but was not detected.")
        options.setdefault("postprocessor_args", {})
        options["postprocessor_args"].setdefault("default", []).extend(WATERMARK_FILTERS[watermark_filter_key])

    return options


PLATFORM_LABELS = {
    "youtube.com": "YouTube",
    "youtu.be": "YouTube",
    "m.youtube.com": "YouTube",
    "music.youtube.com": "YouTube Music",
    "tiktok.com": "TikTok",
    "vm.tiktok.com": "TikTok",
    "vt.tiktok.com": "TikTok",
    "instagram.com": "Instagram",
    "facebook.com": "Facebook",
    "fb.watch": "Facebook Watch",
    "twitter.com": "X (Twitter)",
    "x.com": "X (Twitter)",
    "reddit.com": "Reddit",
    "vimeo.com": "Vimeo",
    "soundcloud.com": "SoundCloud",
    "bandcamp.com": "Bandcamp",
    "twitch.tv": "Twitch",
    "dailymotion.com": "Dailymotion",
    "rumble.com": "Rumble",
    "odysee.com": "Odysee",
    "bilibili.com": "Bilibili",
    "tumblr.com": "Tumblr",
}


def guess_platform(url: str) -> str:
    host = urlparse(url).netloc.lower()
    for domain, label in PLATFORM_LABELS.items():
        if domain in host:
            return label
    return "Universal"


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
    if env_location:
        path = Path(env_location)
        if path.exists():
            return path.resolve()

    ffmpeg_path = shutil.which("ffmpeg")
    ffprobe_path = shutil.which("ffprobe")
    if ffmpeg_path and ffprobe_path:
        location = Path(ffmpeg_path).resolve().parent
        os.environ["FFMPEG_LOCATION"] = str(location)
        return location

    candidates: list[Path] = [
        Path(r"C:\ffmpeg\bin"),
        Path(r"C:\ffmpeg"),
        Path(r"C:\tools\ffmpeg"),
        Path(r"C:\Program Files\ffmpeg\bin"),
    ]

    local_appdata = os.environ.get("LOCALAPPDATA", "")
    if local_appdata:
        winget_root = Path(local_appdata) / "Microsoft" / "WinGet" / "Packages"
        if winget_root.exists():
            for pkg_dir in sorted(winget_root.iterdir(), reverse=True):
                if pkg_dir.is_dir() and "FFmpeg" in pkg_dir.name:
                    for bin_dir in pkg_dir.rglob("bin"):
                        if bin_dir.is_dir():
                            candidates.insert(0, bin_dir)
                    candidates.insert(0, pkg_dir)

    for candidate in candidates:
        candidate = candidate.expanduser()
        if not candidate.exists():
            continue
        if candidate.is_file():
            candidate = candidate.parent
        ffmpeg_bin = candidate / "ffmpeg.exe"
        ffprobe_bin = candidate / "ffprobe.exe"
        if ffmpeg_bin.exists() and ffprobe_bin.exists():
            location = candidate.resolve()
            os.environ["FFMPEG_LOCATION"] = str(location)
            return location

    return None

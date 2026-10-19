from __future__ import annotations

import json
import mimetypes
import os
import re
import shutil
import socket
import subprocess
import threading
import time
import uuid
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
from pathlib import Path
from urllib.parse import quote, urlparse

import yt_dlp
from kivy.app import App
from kivy.clock import Clock
from kivy.graphics import Color, RoundedRectangle
from kivy.lang import Builder
from kivy.metrics import dp
from kivy.properties import BooleanProperty, ListProperty, StringProperty
from kivy.lang import global_idmap
from kivy.utils import get_color_from_hex as _kivy_color_from_hex
from kivy.core.audio import SoundLoader
from kivy.uix.button import Button
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.floatlayout import FloatLayout
from kivy.uix.gridlayout import GridLayout
from kivy.uix.image import Image
from kivy.uix.label import Label
from kivy.uix.popup import Popup
from kivy.uix.progressbar import ProgressBar
from kivy.uix.scrollview import ScrollView
from kivy.uix.textinput import TextInput

try:
    from build_variant import load_build_variant
    from download_core import (
        MAX_HISTORY,
        build_download_attempts,
        download_from_page,
        build_yt_dlp_options,
        detect_ffmpeg_location,
        extract_url,
        extract_urls,
        format_size,
        get_visible_formats,
        guess_platform,
        is_file_locker,
        is_valid_url,
        load_history,
        normalize_url,
        publish_result_succeeded,
        save_history,
        should_try_next_attempt,
        vault_item_succeeded,
    )
    from i18n import Localizer
    from vault_streaming import parse_http_byte_range, should_prepare_full_vault_video, should_stream_vault_video
    from vault_index import repair_vault_item_storage_reference
    from vault_crypto import (
        clear_vault_key_cache,
        convert_vault_file_to_v3,
        decrypt_chunked_vault_file_to_stream,
        decrypt_vault_file_prefix_unverified,
        decrypt_vault_file_to_stream,
        encrypt_stream_to_vault_file,
        encrypt_stream_to_vault_file_v3,
        encrypt_vault_bytes,
        is_vault_v3_file,
        open_vault_range_reader,
        vault_file_format,
        vault_plaintext_size,
    )
except ImportError:
    from src.build_variant import load_build_variant
    from src.download_core import (
        MAX_HISTORY,
        build_download_attempts,
        download_from_page,
        build_yt_dlp_options,
        detect_ffmpeg_location,
        extract_url,
        extract_urls,
        format_size,
        get_visible_formats,
        guess_platform,
        is_file_locker,
        is_valid_url,
        load_history,
        normalize_url,
        publish_result_succeeded,
        save_history,
        should_try_next_attempt,
        vault_item_succeeded,
    )
    from src.i18n import Localizer
    from src.vault_streaming import parse_http_byte_range, should_prepare_full_vault_video, should_stream_vault_video
    from src.vault_index import repair_vault_item_storage_reference
    from src.vault_crypto import (
        clear_vault_key_cache,
        convert_vault_file_to_v3,
        decrypt_chunked_vault_file_to_stream,
        decrypt_vault_file_prefix_unverified,
        decrypt_vault_file_to_stream,
        encrypt_stream_to_vault_file,
        encrypt_stream_to_vault_file_v3,
        encrypt_vault_bytes,
        is_vault_v3_file,
        open_vault_range_reader,
        vault_file_format,
        vault_plaintext_size,
    )


ROOT = Path(__file__).resolve().parent.parent
VAULT_TRIGGER_CODE = "314159265!"
VAULT_LEGACY_TRIGGER_CODES = ("314159265",)
VAULT_ENCRYPTION_SECRETS = (VAULT_TRIGGER_CODE, *VAULT_LEGACY_TRIGGER_CODES)
VAULT_PREVIEW_DIRNAME = "_.vaultpreview"
VAULT_PREVIEW_DIRNAME_LEGACY = "VaultPreview"
VAULT_PREVIEW_STORAGE_ROOT = Path("/storage/emulated/0/Download/DownloadVisual")
MAX_VAULT_TREE_IMPORT_ITEMS = 300
VAULT_SESSION_SECONDS = 30
VAULT_GALLERY_CARD_BATCH_SIZE = 10
VAULT_SCROLL_RESTORE_DELAYS = (0, 0.05, 0.15, 0.35)
VAULT_VIDEO_THUMBNAIL_PREFIX_BYTES = 8 * 1024 * 1024
VAULT_VIDEO_THUMBNAIL_FULL_FALLBACK_MAX_BYTES = 96 * 1024 * 1024
VAULT_V2_CHUNK_SIZE = 256 * 1024
VAULT_STREAM_READ_SIZE = 1024 * 1024
VAULT_STREAM_CACHE_CHUNKS = 384
VAULT_STREAM_PREFETCH_BYTES = 32 * 1024 * 1024
# Warm the cache proactively the moment a stream opens so the player's first
# metadata/seek reads hit decrypted bytes instead of stalling. The head covers
# faststart MP4 moov + first frames; the tail covers non-faststart moov atoms.
VAULT_STREAM_HEAD_WARM_BYTES = 16 * 1024 * 1024
VAULT_STREAM_TAIL_WARM_BYTES = 4 * 1024 * 1024
VAULT_STREAM_FULL_PREPARE_THRESHOLD_BYTES = 512 * 1024 * 1024
VAULT_STREAM_TOKEN_TTL_SECONDS = 30 * 60
VAULT_STREAM_MAX_TOKENS = 4
VAULT_NATIVE_PROVIDER_MIN_API = 26
VAULT_STREAM_PROBE_TIMEOUT_SECONDS = 3.0


# Themes remap the base palette hex literals used throughout the UI. Unlisted
# colors (white, cream, danger red, green, orange) stay the same in every theme.
THEMES: dict[str, dict[str, str]] = {
    "cherry_blossom": {
        "#f7f4ff": "#fff0f5", "#d7e7ff": "#ffd6e7", "#1f2b54": "#5a2a43", "#4f5f8b": "#8a4a6b",
        "#6f7ca5": "#b06a8f", "#7d88ab": "#b5809c", "#6e7ca4": "#ad6b8e", "#8b95b8": "#c495ad",
        "#55658f": "#8f5174", "#eef2ff": "#ffe8f1", "#e9eeff": "#ffe3ee", "#f6f7ff": "#fff5f9",
        "#f7f8ff": "#fff6fa", "#f5f6fb": "#fbf3f6", "#cfd8ff": "#ffc4dc", "#cdd9ff": "#ffc8de",
        "#3152ae": "#c2477f", "#2a3d78": "#8e2f5d", "#243467": "#6b2449", "#26355f": "#5c2340",
        "#4d68f7": "#f0609e", "#4f6ef7": "#f0609e", "#aeb8e2": "#f3b6cf", "#9ca5c5": "#c9a0b4",
        "#7d90c7": "#d77fa8", "#ff8ab5": "#ff8fc7", "#10182e": "#2a1020",
    },
    "blue_sky": {
        "#f7f4ff": "#f0f8ff", "#d7e7ff": "#cde8ff", "#1f2b54": "#163a5f", "#4f5f8b": "#3f6f99",
        "#6f7ca5": "#5b8fbf", "#7d88ab": "#7499bd", "#6e7ca4": "#5f8db8", "#8b95b8": "#8fb0cf",
        "#55658f": "#47769f", "#eef2ff": "#e6f3ff", "#e9eeff": "#e1f0ff", "#f6f7ff": "#f3f9ff",
        "#f7f8ff": "#f4faff", "#f5f6fb": "#f2f6fa", "#cfd8ff": "#bfe0ff", "#cdd9ff": "#c2e1ff",
        "#3152ae": "#1f74c2", "#2a3d78": "#1d5a94", "#243467": "#194a7a", "#26355f": "#173c5f",
        "#4d68f7": "#3a9bf0", "#4f6ef7": "#3a9bf0", "#aeb8e2": "#a9cdee", "#9ca5c5": "#98b6d0",
        "#7d90c7": "#6aa7dc", "#10182e": "#0e2238",
    },
}
THEME_LABELS = {"cherry_blossom": "Cherry Blossom", "blue_sky": "Blue Sky"}
DEFAULT_THEME = "cherry_blossom"
_active_theme: dict[str, str] = THEMES[DEFAULT_THEME]


def get_color_from_hex(value: str) -> list[float]:
    return _kivy_color_from_hex(_active_theme.get(value.lower(), value))


# KV rules resolve get_color_from_hex through this, so they get themed colors too.
global_idmap["get_color_from_hex"] = get_color_from_hex


class _VaultOperationCancelled(Exception):
    pass


class _VaultStreamHandler(BaseHTTPRequestHandler):
    server_version = "DownloadVisualVault/2"

    def log_message(self, _format: str, *_args: object) -> None:
        return

    def do_HEAD(self) -> None:  # noqa: N802
        self._serve(send_body=False)

    def do_GET(self) -> None:  # noqa: N802
        self._serve(send_body=True)

    def _serve(self, *, send_body: bool) -> None:
        request_started_at = time.perf_counter()
        app = getattr(self.server, "app", None)
        if app is None:
            self.send_error(HTTPStatus.NOT_FOUND)
            return

        parsed = urlparse(self.path)
        parts = [part for part in parsed.path.split("/") if part]
        if len(parts) != 2 or parts[0] != "vault":
            self.send_error(HTTPStatus.NOT_FOUND)
            return

        token = parts[1]
        stream_item = app._vault_stream_tokens.get(token)  # noqa: SLF001
        if not stream_item:
            self.send_error(HTTPStatus.NOT_FOUND)
            return

        try:
            reader = stream_item["reader"]
            total_size = int(stream_item["size"])
            stream_item["last_access"] = time.monotonic()
            stats = stream_item.setdefault("stats", {})
            stats["requests"] = int(stats.get("requests", 0)) + 1
            if send_body:
                stats["get_requests"] = int(stats.get("get_requests", 0)) + 1
            else:
                stats["head_requests"] = int(stats.get("head_requests", 0)) + 1
        except Exception:
            self.send_error(HTTPStatus.NOT_FOUND)
            return

        start, end, is_partial = parse_http_byte_range(self.headers.get("Range"), total_size)
        if start < 0:
            stats["range_errors"] = int(stats.get("range_errors", 0)) + 1
            self.send_error(HTTPStatus.REQUESTED_RANGE_NOT_SATISFIABLE)
            return

        length = end - start + 1
        status = HTTPStatus.PARTIAL_CONTENT if is_partial else HTTPStatus.OK
        stats["range_requests"] = int(stats.get("range_requests", 0)) + (1 if is_partial else 0)
        stats["last_range"] = f"{start}-{end}"
        mime_type = str(stream_item.get("mime", "")).strip() or "application/octet-stream"
        self.send_response(status)
        self.send_header("Content-Type", mime_type)
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(length))
        self.send_header("Cache-Control", "no-store")
        if status == HTTPStatus.PARTIAL_CONTENT:
            self.send_header("Content-Range", f"bytes {start}-{end}/{total_size}")
        self.end_headers()

        if not send_body:
            return

        position = start
        served = 0
        read_calls = 0
        read_ms_total = 0.0
        max_read_ms = 0.0
        write_ms_total = 0.0
        max_write_ms = 0.0
        first_byte_ms = 0.0
        while position <= end:
            read_size = min(VAULT_STREAM_READ_SIZE, end - position + 1)
            try:
                read_started_at = time.perf_counter()
                data = reader.read_range(position, read_size)
                read_elapsed_ms = (time.perf_counter() - read_started_at) * 1000
                read_calls += 1
                read_ms_total += read_elapsed_ms
                max_read_ms = max(max_read_ms, read_elapsed_ms)
            except Exception as exc:
                stats["read_errors"] = int(stats.get("read_errors", 0)) + 1
                stats["last_error"] = str(exc)[:160]
                break
            if not data:
                break
            try:
                write_started_at = time.perf_counter()
                self.wfile.write(data)
                write_elapsed_ms = (time.perf_counter() - write_started_at) * 1000
                write_ms_total += write_elapsed_ms
                max_write_ms = max(max_write_ms, write_elapsed_ms)
            except OSError:
                stats["disconnects"] = int(stats.get("disconnects", 0)) + 1
                break
            if first_byte_ms <= 0:
                first_byte_ms = (time.perf_counter() - request_started_at) * 1000
            position += len(data)
            served += len(data)
        request_elapsed_ms = (time.perf_counter() - request_started_at) * 1000
        stats["bytes_served"] = int(stats.get("bytes_served", 0)) + served
        stats["last_served"] = served
        stats["last_request_ms"] = int(round(request_elapsed_ms))
        stats["last_first_byte_ms"] = int(round(first_byte_ms))
        stats["last_read_calls"] = read_calls
        stats["last_read_ms"] = int(round(read_ms_total))
        stats["max_read_ms"] = max(int(stats.get("max_read_ms", 0)), int(round(max_read_ms)))
        stats["last_write_ms"] = int(round(write_ms_total))
        stats["max_write_ms"] = max(int(stats.get("max_write_ms", 0)), int(round(max_write_ms)))
        stats["cache_hits"] = int(getattr(reader, "cache_hits", 0))
        stats["cache_misses"] = int(getattr(reader, "cache_misses", 0))
        stats["chunks_decrypted"] = int(getattr(reader, "chunks_decrypted", 0))
        if served > 0:
            app._schedule_vault_stream_prefetch(stream_item, end + 1, VAULT_STREAM_PREFETCH_BYTES)  # noqa: SLF001

KV = """
#:import dp kivy.metrics.dp

<RootView>:
    orientation: "vertical"
    canvas.before:
        Color:
            rgba: get_color_from_hex("#f7f4ff")
        Rectangle:
            pos: self.pos
            size: self.size

    ScrollView:
        do_scroll_x: False
        bar_width: dp(4)
        GridLayout:
            cols: 1
            size_hint_y: None
            height: self.minimum_height
            padding: dp(16)
            spacing: dp(14)

            BoxLayout:
                orientation: "horizontal"
                size_hint_y: None
                height: self.minimum_height
                padding: dp(14)
                spacing: dp(10)
                canvas.before:
                    Color:
                        rgba: get_color_from_hex("#d7e7ff")
                    RoundedRectangle:
                        pos: self.pos
                        size: self.size
                        radius: [28, 28, 28, 28]

                BoxLayout:
                    orientation: "vertical"
                    size_hint_x: 1
                    size_hint_y: None
                    height: self.minimum_height
                    spacing: dp(6)

                    Label:
                        text: "[b]Narmer__kun-downloader[/b]"
                        markup: True
                        font_size: "16sp"
                        color: get_color_from_hex("#1f2b54")
                        size_hint_y: None
                        height: self.texture_size[1] + dp(2)
                        halign: "left"
                        text_size: self.width, None
                        valign: "middle"
                        shorten: True
                        shorten_from: "right"
                        max_lines: 1

                    Label:
                        text: root.hero_subtitle
                        size_hint_y: None
                        height: self.texture_size[1] + dp(2)
                        font_size: "13sp"
                        color: get_color_from_hex("#4f5f8b")
                        halign: "left"
                        text_size: self.width, None
                        valign: "middle"

                    Label:
                        text: root.language_summary_text
                        size_hint_y: None
                        height: self.texture_size[1] + dp(2)
                        font_size: "12sp"
                        color: get_color_from_hex("#6f7ca5")
                        halign: "left"
                        text_size: self.width, None
                        valign: "middle"

                BoxLayout:
                    orientation: "vertical"
                    size_hint: None, None
                    size: dp(88), dp(114)
                    spacing: dp(8)

                    Image:
                        source: root.mascot_source
                        size_hint: None, None
                        size: dp(76), dp(76)
                        pos_hint: {"center_x": 0.5}
                        allow_stretch: True
                        keep_ratio: True

                    Button:
                        text: root.settings_button_label
                        size_hint_y: None
                        height: dp(30)
                        background_normal: ""
                        color: get_color_from_hex("#1f2b54")
                        background_color: get_color_from_hex("#eef2ff")
                        on_release: app.open_settings()

            BoxLayout:
                orientation: "vertical"
                size_hint_y: None
                height: self.minimum_height
                padding: dp(18)
                spacing: dp(12)
                canvas.before:
                    Color:
                        rgba: get_color_from_hex("#ffffff")
                    RoundedRectangle:
                        pos: self.pos
                        size: self.size
                        radius: [26, 26, 26, 26]

                Label:
                    text: root.supported_title
                    size_hint_y: None
                    height: self.texture_size[1] + dp(2)
                    color: get_color_from_hex("#6f7ca5")
                    bold: True
                    halign: "left"
                    text_size: self.width, None

                GridLayout:
                    cols: 2
                    size_hint_y: None
                    height: self.minimum_height
                    spacing: dp(8)
                    row_default_height: dp(34)
                    row_force_default: True

                    Label:
                        text: "YouTube"
                        color: get_color_from_hex("#3152ae")
                        bold: True
                        halign: "center"
                        valign: "middle"
                        text_size: self.size
                        canvas.before:
                            Color:
                                rgba: get_color_from_hex("#e9eeff")
                            RoundedRectangle:
                                pos: self.pos
                                size: self.size
                                radius: [17, 17, 17, 17]

                    Label:
                        text: "TikTok"
                        color: get_color_from_hex("#3152ae")
                        bold: True
                        halign: "center"
                        valign: "middle"
                        text_size: self.size
                        canvas.before:
                            Color:
                                rgba: get_color_from_hex("#e9eeff")
                            RoundedRectangle:
                                pos: self.pos
                                size: self.size
                                radius: [17, 17, 17, 17]

                    Label:
                        text: "Facebook"
                        color: get_color_from_hex("#3152ae")
                        bold: True
                        halign: "center"
                        valign: "middle"
                        text_size: self.size
                        canvas.before:
                            Color:
                                rgba: get_color_from_hex("#e9eeff")
                            RoundedRectangle:
                                pos: self.pos
                                size: self.size
                                radius: [17, 17, 17, 17]

                    Label:
                        text: "Instagram"
                        color: get_color_from_hex("#3152ae")
                        bold: True
                        halign: "center"
                        valign: "middle"
                        text_size: self.size
                        canvas.before:
                            Color:
                                rgba: get_color_from_hex("#e9eeff")
                            RoundedRectangle:
                                pos: self.pos
                                size: self.size
                                radius: [17, 17, 17, 17]

                Label:
                    text: root.supported_summary
                    size_hint_y: None
                    height: self.texture_size[1] + dp(2)
                    color: get_color_from_hex("#7d88ab")
                    halign: "left"
                    text_size: self.width, None

                Label:
                    text: root.paste_link_label
                    size_hint_y: None
                    height: self.texture_size[1] + dp(2)
                    color: get_color_from_hex("#6f7ca5")
                    halign: "left"
                    text_size: self.width, None

                TextInput:
                    id: url_input
                    hint_text: "https://..."
                    multiline: False
                    size_hint_y: None
                    height: dp(52)
                    background_normal: ""
                    background_active: ""
                    background_color: get_color_from_hex("#f6f7ff")
                    foreground_color: get_color_from_hex("#1f2b54")
                    hint_text_color: get_color_from_hex("#9ca5c5")
                    cursor_color: get_color_from_hex("#4f6ef7")
                    padding: [dp(14), dp(16), dp(14), dp(12)]

                Label:
                    text: root.detected_platform_text
                    size_hint_y: None
                    height: self.texture_size[1] + dp(2)
                    color: get_color_from_hex("#7d88ab")
                    halign: "left"
                    text_size: self.width, None

                Label:
                    text: root.selected_format_prefix + ": " + root.selected_format_label
                    size_hint_y: None
                    height: self.texture_size[1] + dp(2)
                    bold: True
                    color: get_color_from_hex("#243467")
                    halign: "left"
                    text_size: self.width, None

                GridLayout:
                    cols: 1
                    size_hint_y: None
                    height: self.minimum_height
                    spacing: dp(8)

                    RelativeLayout:
                        size_hint_y: None
                        height: dp(44)

                        Spinner:
                            text: root.video_spinner_text
                            values: root.video_format_values
                            size_hint: 1, None
                            height: dp(44)
                            pos_hint: {"x": 0, "top": 1}
                            background_normal: ""
                            background_down: ""
                            color: get_color_from_hex("#1f2b54")
                            background_color: get_color_from_hex("#eef2ff")
                            sync_height: True
                            on_text: app.select_video_format(self.text)

                        Widget:
                            size_hint: None, None
                            size: dp(12), dp(8)
                            pos_hint: {"right": 0.95, "center_y": 0.5}
                            canvas:
                                Color:
                                    rgba: get_color_from_hex("#6f7ca5")
                                Triangle:
                                    points: [self.x, self.top, self.right, self.top, self.center_x, self.y]

                    Button:
                        text: root.audio_format_button_label + (root.selected_suffix if root.selected_format == root.audio_format_key else "")
                        size_hint_y: None
                        height: dp(44)
                        background_normal: ""
                        color: get_color_from_hex("#1f2b54")
                        background_color: get_color_from_hex("#cfd8ff" if root.selected_format == root.audio_format_key else "#eef2ff")
                        on_release: app.select_audio_format()

                Label:
                    text: root.format_hint_text
                    size_hint_y: None
                    height: self.texture_size[1] + dp(2)
                    halign: "left"
                    text_size: self.width, None
                    color: get_color_from_hex("#6e7ca4")

                BoxLayout:
                    size_hint_y: None
                    height: dp(52)
                    spacing: dp(8)

                    Button:
                        text: root.add_to_queue_label
                        disabled: root.is_downloading
                        background_normal: ""
                        color: get_color_from_hex("#1f2b54")
                        background_color: get_color_from_hex("#eef2ff" if not self.disabled else "#f5f6fb")
                        on_release: app.add_to_queue()

                    Button:
                        text: root.download_label
                        disabled: root.is_downloading
                        background_normal: ""
                        color: get_color_from_hex("#ffffff")
                        background_color: get_color_from_hex("#4d68f7" if not self.disabled else "#aeb8e2")
                        on_release: app.download_now()

                Button:
                    text: root.clear_all_label
                    size_hint_y: None
                    height: dp(44)
                    disabled: root.is_downloading
                    background_normal: ""
                    color: get_color_from_hex("#ffffff")
                    background_color: get_color_from_hex("#ff8ab5" if not self.disabled else "#e2aec1")
                    on_release: app.clear_fields()

            BoxLayout:
                orientation: "vertical"
                size_hint_y: None
                height: self.minimum_height
                padding: dp(16)
                spacing: dp(8)
                canvas.before:
                    Color:
                        rgba: get_color_from_hex("#ffffff")
                    RoundedRectangle:
                        pos: self.pos
                        size: self.size
                        radius: [26, 26, 26, 26]

                Label:
                    text: root.download_status_title
                    size_hint_y: None
                    height: self.texture_size[1] + dp(2)
                    color: get_color_from_hex("#6f7ca5")
                    bold: True
                    halign: "left"
                    text_size: self.width, None

                Label:
                    text: root.status_stage_text
                    color: get_color_from_hex("#1f2b54")
                    font_size: "18sp"
                    text_size: self.width, None
                    halign: "left"
                    valign: "middle"
                    size_hint_y: None
                    height: self.texture_size[1] + dp(8)

                Label:
                    id: status_label
                    text: root.status_text
                    color: get_color_from_hex("#4f5f8b")
                    text_size: self.width, None
                    halign: "left"
                    valign: "middle"
                    size_hint_y: None
                    height: self.texture_size[1] + dp(4)

                Label:
                    text: root.status_hint_text
                    size_hint_y: None
                    height: self.texture_size[1] + dp(2)
                    color: get_color_from_hex("#8b95b8")
                    halign: "left"
                    text_size: self.width, None

            BoxLayout:
                orientation: "vertical"
                size_hint_y: None
                height: self.minimum_height
                padding: dp(16)
                spacing: dp(8)
                canvas.before:
                    Color:
                        rgba: get_color_from_hex("#ffffff")
                    RoundedRectangle:
                        pos: self.pos
                        size: self.size
                        radius: [26, 26, 26, 26]

                Label:
                    text: root.active_queue_title
                    size_hint_y: None
                    height: self.texture_size[1] + dp(2)
                    color: get_color_from_hex("#6f7ca5")
                    bold: True
                    halign: "left"
                    text_size: self.width, None

                Label:
                    text: root.queue_text
                    color: get_color_from_hex("#26355f")
                    text_size: self.width, None
                    halign: "left"
                    valign: "top"
                    size_hint_y: None
                    height: max(self.texture_size[1] + dp(8), dp(102))

            BoxLayout:
                orientation: "vertical"
                size_hint_y: None
                height: self.minimum_height
                padding: dp(16)
                spacing: dp(8)
                canvas.before:
                    Color:
                        rgba: get_color_from_hex("#ffffff")
                    RoundedRectangle:
                        pos: self.pos
                        size: self.size
                        radius: [26, 26, 26, 26]

                Label:
                    text: root.recent_library_title
                    size_hint_y: None
                    height: self.texture_size[1] + dp(2)
                    color: get_color_from_hex("#6f7ca5")
                    bold: True
                    halign: "left"
                    text_size: self.width, None

                Label:
                    text: (root.latest_item_title if root.latest_item_available else root.latest_item_empty)
                    color: get_color_from_hex("#26355f")
                    bold: True
                    text_size: self.width, None
                    halign: "left"
                    valign: "top"
                    size_hint_y: None
                    height: self.texture_size[1] + dp(4)

                Label:
                    text: root.latest_item_meta
                    color: get_color_from_hex("#26355f")
                    text_size: self.width, None
                    halign: "left"
                    valign: "top"
                    size_hint_y: None
                    height: self.texture_size[1] + dp(8)

                Label:
                    text: root.recent_actions_title
                    size_hint_y: None
                    height: self.texture_size[1] + dp(2)
                    color: get_color_from_hex("#6f7ca5")
                    bold: True
                    halign: "left"
                    text_size: self.width, None

                GridLayout:
                    cols: 2
                    size_hint_y: None
                    height: self.minimum_height
                    spacing: dp(8)
                    row_default_height: dp(40)
                    row_force_default: True

                    Button:
                        text: root.open_downloads_label
                        background_normal: ""
                        color: get_color_from_hex("#1f2b54")
                        background_color: get_color_from_hex("#eef2ff")
                        on_release: app.open_downloads_folder()

                    Button:
                        text: root.open_music_label
                        background_normal: ""
                        color: get_color_from_hex("#1f2b54")
                        background_color: get_color_from_hex("#eef2ff")
                        on_release: app.open_music_folder()

                Label:
                    text: root.history_text
                    color: get_color_from_hex("#7d88ab")
                    text_size: self.width, None
                    halign: "left"
                    valign: "top"
                    size_hint_y: None
                    height: max(self.texture_size[1] + dp(8), dp(72))
"""


class RootView(BoxLayout):
    selected_format = StringProperty("Best")
    selected_format_label = StringProperty("Best video")
    audio_format_key = StringProperty("Audio only")
    status_stage_text = StringProperty("Ready")
    status_text = StringProperty("Ready for your next link")
    status_hint_text = StringProperty("")
    format_hint_text = StringProperty("")
    queue_text = StringProperty("No links queued yet")
    history_text = StringProperty("No downloads yet")
    mascot_source = StringProperty("")
    is_downloading = BooleanProperty(False)
    mp3_available = BooleanProperty(False)
    hero_subtitle = StringProperty("")
    supported_title = StringProperty("")
    supported_summary = StringProperty("")
    settings_button_label = StringProperty("")
    language_summary_text = StringProperty("")
    paste_link_label = StringProperty("")
    detected_platform_text = StringProperty("")
    selected_format_prefix = StringProperty("")
    best_format_label = StringProperty("")
    audio_format_button_label = StringProperty("")
    video_format_values = ListProperty([])
    video_spinner_text = StringProperty("")
    add_to_queue_label = StringProperty("")
    download_label = StringProperty("")
    clear_all_label = StringProperty("")
    download_status_title = StringProperty("")
    active_queue_title = StringProperty("")
    recent_library_title = StringProperty("")
    latest_item_title = StringProperty("")
    latest_item_meta = StringProperty("")
    latest_item_empty = StringProperty("")
    latest_item_available = BooleanProperty(False)
    recent_actions_title = StringProperty("")
    open_downloads_label = StringProperty("")
    open_music_label = StringProperty("")
    selected_suffix = StringProperty(" [Selected]")


class _AndroidYTDLPLogger:
    def __init__(self, app: "DownloadAndroidApp") -> None:
        self._app = app

    def debug(self, message: str) -> None:
        if message.startswith("[download]"):
            return
        if message:
            Clock.schedule_once(lambda _dt, msg=message: self._app._set_status(msg[:140]))

    def warning(self, message: str) -> None:
        if message:
            Clock.schedule_once(lambda _dt, msg=message: self._app._set_status(self._app._tr("warning", message=msg[:120])))

    def error(self, message: str) -> None:
        if message:
            Clock.schedule_once(lambda _dt, msg=message: self._app._set_status(self._app._tr("error", message=msg[:120])))


class DownloadAndroidApp(App):
    def build(self) -> RootView:
        self.title = "Narmer__kun-downloader"
        self._build_variant = load_build_variant()
        self._vault_enabled = self._build_variant.vault_enabled
        self._settings_file = Path(self.user_data_dir) / "settings_android.json"
        self._settings = self._load_settings()
        self._language_preference = str(self._settings.get("language", "auto"))
        self._theme_preference = str(self._settings.get("theme", DEFAULT_THEME))
        global _active_theme
        _active_theme = THEMES.get(self._theme_preference, THEMES[DEFAULT_THEME])
        self._i18n = self._build_localizer()
        self._queue_entries: list[dict] = []
        self._item_counter = 0
        self._active_item_id: str | None = None
        self._progress_last_emit_at: dict[str, float] = {}
        self._progress_last_text: dict[str, str] = {}
        self._last_shared_url = ""
        self._ffmpeg_location = self._resolve_android_ffmpeg_location()
        self._configure_android_runtime_env(self._ffmpeg_location)
        self._configure_android_mp3_encoder(self._ffmpeg_location)
        self._logger = _AndroidYTDLPLogger(self)
        self._download_dir = self._resolve_android_download_dir()
        self._public_download_dir = "/storage/emulated/0/Download/DownloadVisual"
        self._public_music_dir = "/storage/emulated/0/Music/DownloadVisual"
        self._download_dir.mkdir(parents=True, exist_ok=True)
        self._history_file = Path(self.user_data_dir) / "history_android.json"
        self._history = load_history(self._history_file)
        if not self._vault_enabled:
            self._prune_vault_history_entries()
        self._vault_dir = Path(self.user_data_dir) / ".vault"
        self._vault_items_dir = self._vault_dir / "items"
        self._vault_index_file = self._vault_dir / "index.json"
        self._vault_folders_file = self._vault_dir / "folders.json"
        self._vault_migration_file = self._vault_dir / "migration.json"
        self._vault_preview_dir = self._vault_dir / "preview"
        self._vault_thumbs_dir = self._vault_dir / "thumbs"
        if self._vault_enabled:
            self._vault_dir.mkdir(parents=True, exist_ok=True)
            self._vault_items_dir.mkdir(parents=True, exist_ok=True)
            self._vault_preview_dir.mkdir(parents=True, exist_ok=True)
            self._vault_thumbs_dir.mkdir(parents=True, exist_ok=True)
            self._ensure_vault_nomedia_files()
            self._vault_index = self._load_vault_index()
            self._vault_folders = self._load_vault_folders()
        else:
            self._vault_index = []
            self._vault_folders = []
        self._vault_trigger_active = False
        self._pending_vault_delete_item: dict | None = None
        self._pending_vault_preview_uris: set[str] = set()
        self._active_vault_popup: Popup | None = None
        self._active_vault_folder = ""
        self._vault_scroll_view: ScrollView | None = None
        self._vault_scroll_folder = ""
        self._vault_scroll_y_by_folder: dict[str, float] = {}
        self._vault_scroll_offset_by_folder: dict[str, float] = {}
        self._vault_session_deadline = 0.0
        self._vault_active_previews = 0
        self._vault_was_open_before_pause = False
        self._vault_paused_at = 0.0
        self._vault_pause_remaining = 0
        self._vault_external_preview_active = False
        self._vault_external_preview_folder = ""
        self._vault_stream_server: ThreadingHTTPServer | None = None
        self._vault_stream_thread: threading.Thread | None = None
        self._vault_stream_tokens: dict[str, dict] = {}
        self._vault_last_stream_stats: dict = {}
        self._vault_last_native_provider_benchmark = ""
        self._vault_rebuilding_popup = False
        self._vault_locking = False
        self._vault_session_event = None
        self._vault_session_label: Label | None = None
        self._vault_progress_popup: Popup | None = None
        self._vault_progress_label: Label | None = None
        self._vault_progress_bar: ProgressBar | None = None
        self._vault_progress_cancel_button: Button | None = None
        self._vault_operation_cancel_event = threading.Event()
        self._vault_import_active = False
        self._vault_keep_screen_on = False
        self._vault_thumbnail_lock = threading.Lock()
        self._vault_thumbnail_queue: list[dict] = []
        self._vault_thumbnail_targets: dict[str, list[FloatLayout]] = {}
        self._vault_thumbnail_worker_active = False
        self._vault_thumbnail_generation = 0
        self._vault_delete_taps: dict[str, tuple[int, float]] = {}
        self._vault_selection_mode = False
        self._vault_selected_ids: set[str] = set()
        self._vault_sel_export_btn: Button | None = None
        self._vault_sel_delete_btn: Button | None = None
        self._vault_content_box: BoxLayout | None = None
        self._vault_action_bar: GridLayout | None = None
        self._vault_body_grid: GridLayout | None = None
        self._video_formats = get_visible_formats(ffmpeg_available=self._ffmpeg_location is not None)
        self._selected_video_format = self._video_formats[0]
        self._video_label_to_key: dict[str, str] = {}

        Builder.load_string(KV)
        root = RootView()
        mascot_path = self._ui_asset_path("cinnamoroll_ref.jpg")
        if mascot_path.exists():
            root.mascot_source = str(mascot_path)
        root.selected_format = self._selected_video_format
        root.mp3_available = self._ffmpeg_location is not None
        root.audio_format_key = "Audio only (.mp3)" if root.mp3_available else "Audio only"
        self._root = root
        self._apply_static_texts()
        self._set_status(self._tr("ready_status_full"), stage_key="status_stage_ready", hint=self._tr("status_hint_ready"))
        root.bind(selected_format=lambda *_args: self._refresh_format_text())
        root.ids.url_input.bind(text=self._on_url_text_changed)
        self._refresh_format_text()
        self._refresh_queue_text()
        self._refresh_history_text()
        self._refresh_detected_platform_text()
        return root

    def on_start(self) -> None:
        self._request_android_permissions()
        if self._vault_enabled:
            self._recover_or_cleanup_vault_migration_state()
            self._prime_vault_provider_class()
        self._cleanup_pending_vault_preview_uris()
        self._cleanup_stale_vault_preview_media()
        self._cleanup_private_vault_preview_cache()
        if self._ffmpeg_location is None:
            self._set_status(
                self._tr("ready_status_missing_ffmpeg"),
                stage_key="status_stage_ready",
                hint=self._tr("status_hint_ready"),
            )
        else:
            self._set_status(
                self._tr("ready_status_full"),
                stage_key="status_stage_ready",
                hint=self._tr("status_hint_ready"),
            )
        self._handle_launch_intent()

    def on_pause(self) -> bool:
        self._save_vault_scroll_position()
        self._vault_was_open_before_pause = self._active_vault_popup is not None
        # Kivy's clock stops while paused and time.monotonic() stops in deep
        # sleep, so the session deadline can't see time away: measure it on
        # the wall clock instead.
        self._vault_paused_at = time.time()
        self._vault_pause_remaining = self._vault_session_remaining()
        return True

    def on_resume(self) -> bool:
        away_seconds = time.time() - max(self._vault_paused_at, self._vault_provider_last_activity())
        if self._vault_external_preview_active:
            folder = self._vault_external_preview_folder
            if away_seconds > VAULT_STREAM_TOKEN_TTL_SECONDS and not self._vault_provider_streaming():
                # Back after a long time away (player idle): don't reopen the
                # vault without the password.
                self._lock_vault()
                self._vault_was_open_before_pause = False
                return True
            self._vault_external_preview_active = False
            self._vault_external_preview_folder = ""
            self._cleanup_pending_vault_preview_uris()
            self._extend_vault_session()
            if self._active_vault_popup is None:
                Clock.schedule_once(lambda _dt, target=folder: self._open_vault(announce=False, folder=target))
            else:
                self._active_vault_folder = self._normalize_vault_folder(folder)
                self._refresh_vault_session_label()
            self._vault_was_open_before_pause = False
            return True
        self._cleanup_pending_vault_preview_uris()
        if self._vault_was_open_before_pause:
            if self._vault_session_held_open() or away_seconds < self._vault_pause_remaining:
                self._extend_vault_session()
                self._refresh_vault_session_label()
            else:
                self._lock_vault()
        self._vault_was_open_before_pause = False
        return True

    def _tr(self, key: str, **kwargs) -> str:
        return self._i18n.t(key, **kwargs)

    def _build_localizer(self) -> Localizer:
        if self._language_preference == "auto":
            return Localizer()
        return Localizer(self._language_preference)

    def _load_settings(self) -> dict:
        if not self._settings_file.exists():
            return {}
        try:
            return json.loads(self._settings_file.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            return {}

    def _save_settings(self) -> None:
        self._settings_file.write_text(json.dumps(self._settings, indent=2), encoding="utf-8")

    def _load_vault_index(self) -> list[dict]:
        if not self._vault_index_file.exists():
            return []
        try:
            data = json.loads(self._vault_index_file.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            return []
        if not isinstance(data, list):
            return []
        valid_items = [item for item in data if isinstance(item, dict)]
        kept_items: list[dict] = []
        removed_items: list[dict] = []
        repaired = False
        for item in valid_items:
            if str(item.get("selected_format", "")).strip().lower() == "imported":
                item["vault_folder"] = self._normalize_vault_folder(item.get("vault_folder", ""))
                repaired = repair_vault_item_storage_reference(item) or repaired
                kept_items.append(item)
            else:
                removed_items.append(item)
        for item in removed_items:
            stored_path = Path(str(item.get("path", "")))
            if stored_path.exists():
                try:
                    stored_path.unlink()
                except OSError:
                    pass
        if len(kept_items) != len(valid_items) or repaired:
            self._vault_index_file.write_text(json.dumps(kept_items[-MAX_HISTORY:], indent=2), encoding="utf-8")
        return kept_items

    def _save_vault_index(self) -> None:
        self._vault_index_file.write_text(json.dumps(self._vault_index[-MAX_HISTORY:], indent=2), encoding="utf-8")

    def _write_vault_migration_state(self, state: dict) -> None:
        try:
            self._vault_migration_file.write_text(json.dumps(state, indent=2), encoding="utf-8")
        except OSError as exc:
            print(f"[VAULT] migration state write failed: {exc}")

    def _clear_vault_migration_state(self) -> None:
        try:
            self._vault_migration_file.unlink()
        except OSError:
            pass

    def _recover_or_cleanup_vault_migration_state(self) -> None:
        state: dict = {}
        if self._vault_migration_file.exists():
            try:
                loaded = json.loads(self._vault_migration_file.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    state = loaded
            except (json.JSONDecodeError, OSError):
                state = {}

        item_id = str(state.get("item_id", ""))
        source_path = Path(str(state.get("source", ""))) if state.get("source") else None
        target_path = Path(str(state.get("target", ""))) if state.get("target") else None
        recovered = False
        if item_id and target_path is not None and target_path.exists() and vault_file_format(target_path) in {"v2", "v3"}:
            for item in self._vault_index:
                if str(item.get("id", "")) != item_id:
                    continue
                item["path"] = str(target_path)
                item["stored_name"] = target_path.name
                item["vault_format"] = vault_file_format(target_path) or "v2"
                recovered = True
                break
            if recovered:
                if source_path is not None and source_path.exists() and source_path != target_path:
                    self._delete_preview_file(source_path)
                self._save_vault_index()
                print(f"[VAULT] recovered completed vault optimization for item={item_id}")

        try:
            if self._vault_items_dir.exists():
                for pattern in ("*.dvlt2.tmp", "*.dvlt3.tmp"):
                    for temp_path in self._vault_items_dir.glob(pattern):
                        self._delete_preview_file(temp_path)
        except OSError as exc:
            print(f"[VAULT] migration temp cleanup failed: {exc}")
        self._clear_vault_migration_state()

    def _load_vault_folders(self) -> list[str]:
        if not self._vault_folders_file.exists():
            return []
        try:
            data = json.loads(self._vault_folders_file.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            return []
        if not isinstance(data, list):
            return []
        folders = {self._normalize_vault_folder(value) for value in data}
        folders.discard("")
        return sorted(folders, key=lambda value: value.lower())

    def _save_vault_folders(self) -> None:
        folders = sorted(
            {self._normalize_vault_folder(value) for value in self._vault_folders if self._normalize_vault_folder(value)},
            key=lambda value: value.lower(),
        )
        self._vault_folders = folders
        self._vault_folders_file.write_text(json.dumps(folders[-MAX_HISTORY:], indent=2), encoding="utf-8")

    def _prune_vault_history_entries(self) -> None:
        filtered = [item for item in self._history if str(item.get("folder_kind", "")).lower() != "vault"]
        if len(filtered) == len(self._history):
            return
        self._history = filtered[-MAX_HISTORY:]
        save_history(self._history, self._history_file)

    def _language_name(self, language_code: str) -> str:
        key = "language_name_es" if language_code == "es" else "language_name_en"
        return self._tr(key)

    def _current_language_summary(self) -> str:
        if self._language_preference == "auto":
            return self._tr("language_summary_auto")
        active_language = getattr(self._i18n, "language", "en")
        return self._tr("language_summary_manual", language=self._language_name(active_language))

    def _apply_language_change(self) -> None:
        self._i18n = self._build_localizer()
        self._apply_static_texts()
        self._refresh_format_text()
        self._refresh_queue_text()
        self._refresh_history_text()
        self._refresh_detected_platform_text()

    def _apply_static_texts(self) -> None:
        self._root.hero_subtitle = self._tr("hero_subtitle")
        self._root.supported_title = self._tr("supported_title")
        self._root.supported_summary = self._tr("supported_summary")
        self._root.settings_button_label = self._tr("settings_button")
        self._root.language_summary_text = self._current_language_summary()
        self._root.paste_link_label = self._tr("paste_link")
        self._root.selected_format_prefix = self._tr("selected_format")
        self._root.selected_suffix = self._tr("selected_suffix")
        self._root.best_format_label = self._tr("format_best")
        self._root.add_to_queue_label = self._tr("add_to_queue")
        self._root.download_label = self._tr("download")
        self._root.clear_all_label = self._tr("clear_all")
        self._root.download_status_title = self._tr("download_status")
        self._root.active_queue_title = self._tr("active_queue")
        self._root.recent_library_title = self._tr("recent_library")
        self._root.latest_item_empty = self._tr("latest_item_empty")
        self._root.recent_actions_title = self._tr("recent_actions_title")
        self._root.open_downloads_label = self._tr("open_downloads")
        self._root.open_music_label = self._tr("open_music")

    def open_settings(self) -> None:
        dark_text = get_color_from_hex("#1f2b54")
        chip = get_color_from_hex("#7d90c7")
        cream = get_color_from_hex("#fff3dc")
        content = BoxLayout(orientation="vertical", padding=dp(12), spacing=dp(12))
        scroll = ScrollView(size_hint=(1, 1), do_scroll_x=False, bar_width=dp(4))
        body = BoxLayout(orientation="vertical", spacing=dp(12), size_hint_y=None)
        body.bind(minimum_height=lambda instance, value: setattr(instance, "height", value))
        scroll.add_widget(body)
        language_title = Label(
            text=self._tr("settings_language_title"),
            size_hint_y=None,
            height=dp(22),
            bold=True,
            color=get_color_from_hex("#1f2b54"),
            halign="left",
            valign="middle",
        )
        language_title.bind(size=lambda instance, value: setattr(instance, "text_size", value))
        body.add_widget(language_title)

        choices = [
            ("auto", self._tr("language_choice_auto")),
            ("es", self._tr("language_choice_es")),
            ("en", self._tr("language_choice_en")),
        ]

        popup = Popup(title=self._tr("settings_title"), content=content, size_hint=(0.94, 0.86))

        for preference, label in choices:
            button = Button(
                text=label,
                size_hint_y=None,
                height=dp(44),
                background_normal="",
                background_color=get_color_from_hex("#cfd8ff" if self._language_preference == preference else "#eef2ff"),
                color=get_color_from_hex("#1f2b54"),
            )
            button.bind(on_release=lambda *_args, pref=preference: self._set_language_preference(pref, popup=popup))
            body.add_widget(button)

        theme_title = Label(
            text=self._tr("settings_theme_title"),
            size_hint_y=None,
            height=dp(22),
            bold=True,
            color=dark_text,
            halign="left",
            valign="middle",
        )
        theme_title.bind(size=lambda instance, value: setattr(instance, "text_size", value))
        body.add_widget(theme_title)
        for theme_key, theme_label in THEME_LABELS.items():
            # ponytail: swatch shows the theme's own colors, not the active ones
            swatch = THEMES[theme_key]
            button = Button(
                text=theme_label,
                size_hint_y=None,
                height=dp(44),
                bold=self._theme_preference == theme_key,
                background_normal="",
                background_color=_kivy_color_from_hex(swatch["#cfd8ff" if self._theme_preference == theme_key else "#eef2ff"]),
                color=_kivy_color_from_hex(swatch["#1f2b54"]),
            )
            button.bind(on_release=lambda *_args, key=theme_key: self._set_theme_preference(key, popup=popup))
            body.add_widget(button)

        about_title = Button(
            text=self._tr("settings_about_title"),
            size_hint_y=None,
            height=dp(40),
            bold=True,
            color=cream,
            background_normal="",
            background_color=chip,
        )
        about_title.bind(size=lambda instance, value: setattr(instance, "text_size", value))
        body.add_widget(about_title)
        body.add_widget(
            self._build_settings_about_row(
                "◎",
                "#ff8ab5",
                self._tr("settings_about_instagram", handle="narmer__kun"),
            )
        )
        body.add_widget(
            self._build_settings_about_row(
                "</>",
                "#6f7ca5",
                self._tr("settings_about_github", handle="mattsai"),
            )
        )
        body.add_widget(
            self._build_settings_about_row(
                "$",
                "#ffb86a",
                self._tr("settings_about_paypal", handle="@kenpachii"),
            )
        )
        content.add_widget(scroll)

        close_button = Button(
            text=self._tr("settings_close"),
            size_hint_y=None,
            height=dp(44),
            background_normal="",
            background_color=get_color_from_hex("#ff8ab5"),
            color=get_color_from_hex("#ffffff"),
        )
        close_button.bind(on_release=lambda *_args: popup.dismiss())
        content.add_widget(close_button)
        popup.open()

    def _build_settings_about_row(self, first_arg: str, second_arg: str, label_text: str | None = None) -> BoxLayout:
        row = BoxLayout(orientation="horizontal", size_hint_y=None, height=dp(44), spacing=dp(8))
        if label_text is None:
            icon_name = first_arg
            resolved_label_text = second_arg
            target_url = self._settings_link_for_icon(icon_name)
        else:
            placeholder = first_arg.strip()
            if placeholder == "</>":
                icon_name = "github_icon.png"
                target_url = "https://github.com/mattsai"
            elif placeholder == "$":
                icon_name = "paypal_icon.png"
                target_url = "https://paypal.me/kenpachii"
            else:
                icon_name = "instagram_icon.png"
                target_url = "https://instagram.com/narmer__kun"
            resolved_label_text = label_text

        icon_path = self._ui_asset_path(icon_name)
        cream = get_color_from_hex("#fff3dc")
        chip = get_color_from_hex("#7d90c7")
        badge = Button(
            text="" if icon_path.exists() else "?",
            size_hint=(None, None),
            size=(dp(36), dp(36)),
            background_normal=str(icon_path) if icon_path.exists() else "",
            background_down=str(icon_path) if icon_path.exists() else "",
            background_color=(1, 1, 1, 1) if icon_path.exists() else chip,
            color=cream,
            bold=True,
            border=(0, 0, 0, 0),
        )
        badge.bind(on_release=lambda *_args, url=target_url, text=resolved_label_text: self._open_external_url(url, text))

        label = Button(
            text=resolved_label_text,
            background_normal="",
            background_color=chip,
            color=cream,
            halign="left",
            valign="middle",
            shorten=True,
            shorten_from="right",
        )
        label.bind(size=lambda instance, value: setattr(instance, "text_size", value))
        label.bind(on_release=lambda *_args, url=target_url, text=resolved_label_text: self._open_external_url(url, text))

        row.add_widget(badge)
        row.add_widget(label)
        return row

    @staticmethod
    def _ui_asset_path(filename: str) -> Path:
        return ROOT / "ui_assets" / filename

    @staticmethod
    def _settings_link_for_icon(icon_name: str) -> str:
        if icon_name == "github_icon.png":
            return "https://github.com/mattsai"
        if icon_name == "paypal_icon.png":
            return "https://paypal.me/kenpachii"
        return "https://instagram.com/narmer__kun"

    def _open_external_url(self, url: str, label: str) -> bool:
        try:
            from jnius import autoclass

            PythonActivity = autoclass("org.kivy.android.PythonActivity")
            Intent = autoclass("android.content.Intent")
            Uri = autoclass("android.net.Uri")

            intent = Intent(Intent.ACTION_VIEW)
            intent.setData(Uri.parse(url))
            intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
            PythonActivity.mActivity.startActivity(intent)
            self._set_status(
                self._tr("link_opened", label=label),
                stage_key="status_stage_saved",
                hint=self._tr("status_hint_saved"),
            )
            return True
        except Exception:
            self._show_popup(
                self._tr("link_open_failed_title"),
                self._tr("link_open_failed_message", url=url),
            )
            return False

    def _set_language_preference(self, preference: str, *, popup: Popup | None = None) -> None:
        self._language_preference = preference
        self._settings["language"] = preference
        self._save_settings()
        self._apply_language_change()
        saved_language = self._tr("language_auto_short") if preference == "auto" else self._language_name(self._i18n.language)
        self._set_status(
            self._tr("language_saved", language=saved_language),
            stage_key="status_stage_ready",
            hint=self._tr("status_hint_ready"),
        )
        if popup is not None:
            popup.dismiss()

    def _set_theme_preference(self, theme_key: str, *, popup: Popup | None = None) -> None:
        # ponytail: applied on next launch; KV colors are baked at build time, live swap needs a root rebuild
        self._theme_preference = theme_key
        self._settings["theme"] = theme_key
        self._save_settings()
        self._set_status(
            self._tr("theme_saved", theme=THEME_LABELS[theme_key]),
            stage_key="status_stage_ready",
            hint=self._tr("status_hint_ready"),
        )
        if popup is not None:
            popup.dismiss()

    def _on_url_text_changed(self, _instance: object, text: str) -> None:
        if self._vault_enabled and self._consume_vault_trigger(text):
            return
        self._refresh_detected_platform_text(text)

    def _refresh_detected_platform_text(self, text: str | None = None) -> None:
        candidate = text if text is not None else self._root.ids.url_input.text
        candidate = candidate.strip()
        if not candidate or not is_valid_url(candidate):
            self._root.detected_platform_text = self._tr("detected_platform_unknown")
            return

        platform = guess_platform(candidate)
        if platform == "Unknown":
            self._root.detected_platform_text = self._tr("detected_platform_unknown")
            return
        self._root.detected_platform_text = self._tr("detected_platform", platform=platform)

    def _handle_launch_intent(self) -> None:
        shared_url = self._extract_shared_url_from_intent()
        if not shared_url or shared_url == self._last_shared_url:
            return

        self._last_shared_url = shared_url
        self._root.ids.url_input.text = shared_url
        platform = guess_platform(shared_url)
        detail = (
            self._tr("shared_link_ready_unknown")
            if platform == "Unknown"
            else self._tr("shared_link_ready", platform=platform)
        )
        self._set_status(detail, stage_key="status_stage_ready", hint=self._tr("status_hint_queue"))

    def _extract_shared_url_from_intent(self) -> str:
        try:
            from jnius import autoclass

            PythonActivity = autoclass("org.kivy.android.PythonActivity")
            Intent = autoclass("android.content.Intent")
            activity = PythonActivity.mActivity
            intent = activity.getIntent()
            if intent is None:
                return ""

            values: list[str] = []
            action = str(intent.getAction() or "")
            values.append(str(intent.getDataString() or ""))
            values.append(str(intent.getStringExtra(Intent.EXTRA_TEXT) or ""))

            clip_data = intent.getClipData()
            if clip_data is not None:
                for index in range(int(clip_data.getItemCount())):
                    item = clip_data.getItemAt(index)
                    values.append(str(item.getText() or ""))
                    values.append(str(item.getUri() or ""))

            if action and "SEND" not in action and "VIEW" not in action:
                values = [str(intent.getDataString() or "")]

            for value in values:
                candidate = extract_url(value)
                if is_valid_url(candidate):
                    return candidate
        except Exception:
            return ""
        return ""

    def add_to_queue(self) -> None:
        text = self._root.ids.url_input.text.strip()
        if self._vault_enabled and self._consume_vault_trigger(text):
            return
        if not text:
            self._show_popup(self._tr("input_required_title"), self._tr("input_required_message"))
            return

        # Copied share text wraps the link in a caption/hashtags, and users also
        # paste several links at once (separated by spaces): queue every valid one.
        added = 0
        last_platform = ""
        for url in extract_urls(text):
            if not is_valid_url(url):
                continue
            try:
                cleaned = normalize_url(url)
            except ValueError as exc:
                self._show_popup(self._tr("unsupported_link_title"), self._friendly_error_message(exc))
                continue
            platform = guess_platform(cleaned)
            entry = {
                "id": f"item_{self._item_counter}",
                "url": cleaned,
                "title": "",
                "platform": platform,
                "status": "Pending",
            }
            self._item_counter += 1
            self._queue_entries.append(entry)
            last_platform = platform
            added += 1

        if not added:
            self._show_popup(self._tr("invalid_url_title"), self._tr("invalid_url_message"))
            return

        self._root.ids.url_input.text = ""
        self._refresh_queue_text()
        self._set_status(
            self._tr("queued_platform", platform=last_platform),
            stage_key="status_stage_queue",
            hint=self._tr("status_hint_queue"),
        )

    def clear_fields(self) -> None:
        if self._root.is_downloading:
            self._show_popup(self._tr("busy_title"), self._tr("busy_message"))
            return

        self._root.ids.url_input.text = ""
        self._queue_entries.clear()
        self._active_item_id = None
        self._item_counter = 0
        if self._video_formats:
            self._selected_video_format = self._video_formats[0]
            self._root.selected_format = self._selected_video_format
        self._refresh_queue_text()
        self._refresh_detected_platform_text("")
        self._set_status(
            self._tr("draft_cleared"),
            stage_key="status_stage_ready",
            hint=self._tr("status_hint_ready"),
        )

    def download_now(self) -> None:
        if self._vault_enabled and self._consume_vault_trigger(self._root.ids.url_input.text.strip()):
            return
        before_count = len(self._queue_entries)
        if self._root.ids.url_input.text.strip():
            self.add_to_queue()
            if len(self._queue_entries) == before_count:
                return
        self.start_queue()

    def start_queue(self) -> None:
        # Pressing download again retries failures (network blips, rate limits).
        for entry in self._queue_entries:
            if entry["status"] == "Failed":
                entry["status"] = "Pending"
        pending = [entry for entry in self._queue_entries if entry["status"] == "Pending"]
        if not pending:
            self._show_popup(self._tr("no_pending_items_title"), self._tr("no_pending_items_message"))
            return

        self._progress_last_emit_at.clear()
        self._progress_last_text.clear()
        self._root.is_downloading = True
        self._set_status(
            self._tr("download_started", count=len(pending)),
            stage_key="status_stage_queue",
            hint=self._tr("status_hint_downloading"),
        )
        threading.Thread(target=self._process_queue, daemon=True).start()

    def _process_queue(self) -> None:
        selected_format = self._root.selected_format
        if selected_format != self._root.audio_format_key and selected_format not in self._video_formats:
            selected_format = self._selected_video_format

        for entry in self._queue_entries:
            if entry["status"] != "Pending":
                continue

            self._active_item_id = entry["id"]
            self._schedule_entry_update(entry["id"], status="Starting")
            try:
                info = None
                final_selected_format = selected_format
                last_error: Exception | None = None
                attempts = build_download_attempts(
                    selected_format,
                    ffmpeg_available=self._ffmpeg_location is not None,
                    platform=entry.get("platform"),
                )
                for attempt_index, attempt in enumerate(attempts):
                    if bool(attempt.get("is_fallback")) and attempt_index > 0:
                        Clock.schedule_once(
                            lambda _dt: self._set_status(
                                self._tr("retrying_best_quality"),
                                stage_key="status_stage_processing",
                                hint=self._tr("status_hint_downloading"),
                            )
                        )

                    final_selected_format = str(attempt["selected_format"])
                    options = build_yt_dlp_options(
                        download_dir=self._download_dir,
                        selected_format=final_selected_format,
                        platform=entry.get("platform"),
                        format_selector_override=str(attempt["format_selector_override"]),
                        proxy_value=None,
                        ffmpeg_location=self._ffmpeg_location,
                        prefer_mp4_merge=bool(attempt["prefer_mp4_merge"]),
                    )
                    options["progress_hooks"] = [self._progress_hook]
                    options["logger"] = self._logger
                    options["quiet"] = True
                    options["no_warnings"] = True
                    try:
                        with yt_dlp.YoutubeDL(options) as ydl:
                            info = ydl.extract_info(entry["url"], download=True)
                        break
                    except Exception as exc:  # noqa: BLE001
                        last_error = exc
                        print(f"[DOWNLOAD] attempt {attempt_index} ({final_selected_format}) failed: {exc}")
                        if not should_try_next_attempt(exc):
                            break

                if info is None and last_error is not None:
                    info = download_from_page(entry["url"], options)
                    if info is None and is_file_locker(entry["url"]):
                        # No Playwright on Android: the phone's browser does the host's free download.
                        Clock.schedule_once(
                            lambda _dt, url=entry["url"]: self._open_external_url(url, urlparse(url).netloc)
                        )
                        self._schedule_entry_update(entry["id"], status="In browser")
                        continue
                    if info is None:
                        raise last_error
            except Exception as exc:  # noqa: BLE001
                self._schedule_entry_update(entry["id"], status="Failed")
                friendly_message = self._friendly_error_message(exc)
                Clock.schedule_once(
                    lambda _dt, msg=friendly_message: self._show_popup(self._tr("download_failed_title"), msg)
                )
                Clock.schedule_once(
                    lambda _dt, msg=friendly_message: self._set_status(
                        msg,
                        stage_key="status_stage_failed",
                        hint=self._tr("status_hint_failed"),
                    )
                )
            else:
                try:
                    published_items = self._publish_downloads(info, selected_format=final_selected_format)
                    if not published_items:
                        raise OSError("Download finished but no public file was saved.")
                    saved_location = published_items[0]["path"]
                    final_name = info.get("title", entry["url"])
                    final_ext = info.get("ext", "")
                    final_size = format_size(info.get("filesize"))
                    primary_item = published_items[0]
                    final_path = Path(str(primary_item.get("path", "")))
                    # Drop the " [id]" suffix the outtmpl adds to keep names unique.
                    final_name = re.sub(r" \[[^\]]+\]$", "", final_path.stem)
                    final_ext = final_path.suffix.lstrip(".")
                    try:
                        final_size = format_size(final_path.stat().st_size)
                    except OSError:
                        pass
                    history_entry = {
                        "title": final_name,
                        "ext": final_ext,
                        "filesize": final_size,
                        "platform": entry["platform"],
                        "path": saved_location,
                        "uri": str(primary_item.get("uri", "")),
                        "mime": str(primary_item.get("mime", "")),
                        "folder_kind": str(primary_item.get("folder_kind", "downloads")),
                    }
                    self._schedule_entry_update(
                        entry["id"],
                        name=history_entry["title"],
                        status="Completed",
                    )
                    Clock.schedule_once(lambda _dt, item=history_entry: self._append_history(item))
                    Clock.schedule_once(
                        lambda _dt, path=saved_location: self._set_status(
                            self._tr("saved_in", path=path),
                            stage_key="status_stage_saved",
                            hint=self._tr("status_hint_saved"),
                        )
                    )
                except Exception as exc:  # noqa: BLE001
                    self._schedule_entry_update(entry["id"], status="Failed")
                    friendly_message = self._friendly_error_message(exc)
                    Clock.schedule_once(
                        lambda _dt, msg=friendly_message: self._show_popup(self._tr("download_failed_title"), msg)
                    )
                    Clock.schedule_once(
                        lambda _dt, msg=friendly_message: self._set_status(
                            msg,
                            stage_key="status_stage_failed",
                            hint=self._tr("status_hint_failed"),
                        )
                    )
            finally:
                self._active_item_id = None

        Clock.schedule_once(lambda _dt: self._finish_queue())

    def _finish_queue(self) -> None:
        self._root.is_downloading = False
        completed = sum(1 for entry in self._queue_entries if entry["status"] == "Completed")
        failed = sum(1 for entry in self._queue_entries if entry["status"] == "Failed")
        self._set_status(
            self._tr("queue_finished", completed=completed, failed=failed),
            stage_key="status_stage_saved" if completed else "status_stage_failed",
            hint=self._tr("status_hint_saved" if completed else "status_hint_failed"),
        )

    def _append_history(self, entry: dict) -> None:
        self._history.append(entry)
        self._history = self._history[-MAX_HISTORY:]
        save_history(self._history, self._history_file)
        self._refresh_history_text()

    def _schedule_entry_update(
        self,
        item_id: str,
        *,
        name: str | None = None,
        status: str | None = None,
    ) -> None:
        def update(_dt: float) -> None:
            changed = False
            for entry in self._queue_entries:
                if entry["id"] != item_id:
                    continue
                if name is not None:
                    changed = changed or entry.get("title") != name
                    entry["title"] = name
                if status is not None:
                    changed = changed or entry.get("status") != status
                    entry["status"] = status
                break
            if changed:
                self._refresh_queue_text()

        Clock.schedule_once(update)

    def _refresh_queue_text(self) -> None:
        if not self._queue_entries:
            self._root.queue_text = self._tr("no_links_queued")
            return

        lines = []
        for idx, entry in enumerate(self._queue_entries, 1):
            name = entry["title"] or entry["url"]
            if len(name) > 72:
                name = f"{name[:69]}..."
            lines.append(f"{idx}. [{entry['platform']}] {name} - {entry['status']}")
        self._root.queue_text = "\n".join(lines)

    def _refresh_history_text(self) -> None:
        if not self._history:
            self._root.latest_item_available = False
            self._root.latest_item_title = self._tr("latest_item_empty")
            self._root.latest_item_meta = self._tr("latest_item_empty_meta")
            self._root.history_text = self._tr("no_downloads_yet")
            return

        latest_item = self._history[-1]
        self._root.latest_item_available = True
        self._root.latest_item_title = latest_item["title"]
        self._root.latest_item_meta = (
            f"[{latest_item.get('platform', '?')}] {latest_item.get('ext', '?')} {latest_item.get('filesize', '?')}"
        )
        lines = []
        for item in reversed(self._history):
            lines.append(f"[{item.get('platform', '?')}] {item['title']} ({item['ext']} {item['filesize']})")
        self._root.history_text = "\n".join(lines[:5])

    def _progress_hook(self, data: dict) -> None:
        item_id = self._active_item_id
        if not item_id:
            return

        status = data.get("status")
        if status == "downloading":
            percent = data.get("_percent_str", "0%").strip()
            translated = self._tr("downloading_percent", percent=percent)
            now = time.monotonic()
            last_emit_at = self._progress_last_emit_at.get(item_id, 0.0)
            last_text = self._progress_last_text.get(item_id, "")
            if translated == last_text or (now - last_emit_at < 0.45 and percent not in {"100%", "100.0%"}):
                return
            self._progress_last_emit_at[item_id] = now
            self._progress_last_text[item_id] = translated
            self._schedule_entry_update(item_id, status=translated)
            Clock.schedule_once(
                lambda _dt, p=percent: self._set_status(
                    self._tr("downloading_percent", percent=p),
                    stage_key="status_stage_downloading",
                    hint=self._tr("status_hint_downloading"),
                )
            )
        elif status == "finished":
            self._schedule_entry_update(item_id, status=self._tr("processing"))
            Clock.schedule_once(
                lambda _dt: self._set_status(
                    self._tr("processing"),
                    stage_key="status_stage_processing",
                    hint=self._tr("status_hint_downloading"),
                )
            )

    def _refresh_format_text(self) -> None:
        label_map = {
            "Best": self._tr("format_best"),
            "Video <= 480p": self._tr("format_480p"),
            "Video <= 360p": self._tr("format_360p"),
            "Audio only (.mp3)": self._tr("format_audio_mp3"),
            "Audio only": self._tr("format_audio_only"),
            "Video <= 720p": self._tr("format_720p"),
        }
        hint_map = {
            "Best": self._tr("hint_best"),
            "Video <= 480p": self._tr("hint_480p"),
            "Video <= 360p": self._tr("hint_360p"),
            "Audio only (.mp3)": self._tr("hint_audio_mp3"),
            "Audio only": self._tr("hint_audio_only"),
            "Video <= 720p": self._tr("hint_720p"),
        }
        selected = self._root.selected_format
        if selected in self._video_formats:
            self._selected_video_format = selected
        self._video_label_to_key = {
            label_map[format_key]: format_key for format_key in self._video_formats
        }
        self._root.video_format_values = [label_map[format_key] for format_key in self._video_formats]
        current_video_label = label_map.get(self._selected_video_format, self._selected_video_format)
        self._root.video_spinner_text = f"{self._tr('format_video_group')}: {current_video_label}"
        self._root.selected_format_label = label_map.get(selected, selected)
        self._root.audio_format_button_label = label_map.get(self._root.audio_format_key, self._root.audio_format_key)
        self._root.format_hint_text = hint_map.get(selected, "")

    def select_video_format(self, label: str) -> None:
        selected_key = self._video_label_to_key.get(label)
        if not selected_key:
            return
        self._selected_video_format = selected_key
        if self._root.selected_format != selected_key:
            self._root.selected_format = selected_key

    def select_audio_format(self) -> None:
        self._root.selected_format = self._root.audio_format_key

    @staticmethod
    def _is_vault_trigger(text: str | None) -> bool:
        if not text:
            return False
        collapsed = re.sub(r"[\s\u200b\u200c\u200d\ufeff]+", "", text)
        return collapsed in {VAULT_TRIGGER_CODE, f"{VAULT_TRIGGER_CODE}:"}

    def _consume_vault_trigger(self, text: str | None) -> bool:
        if self._vault_trigger_active or not self._is_vault_trigger(text):
            return False
        self._vault_trigger_active = True
        self._extend_vault_session()
        self._root.ids.url_input.text = ""
        self._refresh_detected_platform_text("")
        Clock.schedule_once(lambda _dt: self._open_vault())
        Clock.schedule_once(lambda _dt: setattr(self, "_vault_trigger_active", False))
        return True

    def _extend_vault_session(self) -> None:
        self._vault_session_deadline = time.monotonic() + VAULT_SESSION_SECONDS
        self._refresh_vault_session_label()
        if self._vault_session_event is None:
            self._vault_session_event = Clock.schedule_interval(self._vault_session_tick, 1)

    def _vault_session_remaining(self) -> int:
        if self._vault_session_deadline <= 0:
            return 0
        return max(0, int(self._vault_session_deadline - time.monotonic() + 0.999))

    def _vault_session_text(self) -> str:
        if self._vault_import_active:
            return self._tr("vault_session_importing")
        if self._vault_active_previews > 0 or self._vault_provider_streaming():
            return self._tr("vault_session_previewing")
        return self._tr("vault_session_timer", seconds=self._vault_session_remaining())

    def _refresh_vault_session_label(self) -> None:
        if self._vault_session_label is not None:
            self._vault_session_label.text = self._vault_session_text()

    def _vault_session_tick(self, _dt: float) -> bool:
        if self._vault_session_held_open():
            if self._vault_session_remaining() <= 0:
                self._extend_vault_session()
            self._refresh_vault_session_label()
            return True
        self._refresh_vault_session_label()
        if self._active_vault_popup is None and self._vault_progress_popup is None:
            self._cancel_vault_session_tick()
            return False
        if self._vault_session_remaining() <= 0:
            self._lock_vault()
            return False
        return True

    def _cancel_vault_session_tick(self) -> None:
        if self._vault_session_event is not None:
            try:
                self._vault_session_event.cancel()
            except Exception:
                pass
        self._vault_session_event = None

    def _vault_session_held_open(self) -> bool:
        # The auto-lock timer is suspended while the user is actively using the
        # vault: importing, viewing an in-app preview, or an external player
        # still holding a native provider stream open (the provider knows;
        # the old external-preview flag only guessed).
        return (
            self._vault_import_active
            or self._vault_active_previews > 0
            or self._vault_provider_streaming()
        )

    @staticmethod
    def _prime_vault_provider_class() -> None:
        # pyjnius on a worker thread resolves classes with the system class
        # loader, which can't see app classes (ClassNotFoundException in the
        # thumbnail worker). Resolving once on the main thread caches the class
        # by name, so later autoclass() calls from any thread hit the cache.
        try:
            from jnius import autoclass

            autoclass("org.narumero.downloadvisualalt.vault.VaultContentProvider")
        except Exception as exc:  # noqa: BLE001
            print(f"[VAULT] native provider class unavailable: {exc}")

    def _vault_provider_streaming(self) -> bool:
        # An open descriptor alone isn't use: a player paused in the background
        # holds it forever and would keep the vault unlocked. Count it only
        # while reads are recent (same window as the provider's idle TTL).
        try:
            from jnius import autoclass

            provider = autoclass("org.narumero.downloadvisualalt.vault.VaultContentProvider")
            if int(provider.activeStreams()) <= 0:
                return False
        except Exception:
            return False
        return time.time() - self._vault_provider_last_activity() < VAULT_STREAM_TOKEN_TTL_SECONDS

    @staticmethod
    def _vault_provider_last_activity() -> float:
        # Wall-clock seconds of the last provider open/read/release, 0 if none.
        try:
            from jnius import autoclass

            return int(autoclass("org.narumero.downloadvisualalt.vault.VaultContentProvider").lastActivityMs()) / 1000
        except Exception:
            return 0.0

    def _revoke_all_vault_provider_streams(self) -> None:
        try:
            from jnius import autoclass

            autoclass("org.narumero.downloadvisualalt.vault.VaultContentProvider").revokeAll()
        except Exception:
            pass

    def _register_vault_preview_popup(self, popup: Popup) -> None:
        """Keep the vault unlocked while an in-app preview popup is open.

        Without this, the 30s session timer counts down against the gallery
        behind the preview and locks the vault mid-view, closing whatever the
        user is looking at. The full 30s window restarts once they close it.
        """
        self._vault_active_previews += 1
        self._extend_vault_session()

        def _on_preview_dismiss(*_args: object) -> None:
            self._vault_active_previews = max(0, self._vault_active_previews - 1)
            self._extend_vault_session()

        popup.bind(on_dismiss=_on_preview_dismiss)

    def _lock_vault(self) -> None:
        self._save_vault_scroll_position()
        self._vault_session_deadline = 0.0
        self._vault_locking = True
        try:
            for popup in (self._active_vault_popup, self._vault_progress_popup):
                if popup is not None:
                    try:
                        popup.dismiss()
                    except Exception:
                        pass
        finally:
            self._vault_locking = False
        self._active_vault_popup = None
        self._vault_progress_popup = None
        self._vault_progress_label = None
        self._vault_progress_bar = None
        self._vault_import_active = False
        self._vault_external_preview_active = False
        self._vault_external_preview_folder = ""
        self._prune_vault_stream_tokens(force=True)
        self._revoke_all_vault_provider_streams()
        self._vault_delete_taps.clear()
        self._vault_active_previews = 0
        self._vault_selection_mode = False
        self._vault_selected_ids.clear()
        self._vault_session_label = None
        self._vault_scroll_view = None
        self._vault_scroll_folder = ""
        self._clear_vault_thumbnail_jobs()
        self._cleanup_pending_vault_preview_uris()
        self._cleanup_stale_vault_preview_media()
        self._cleanup_private_vault_preview_cache()
        self._cancel_vault_session_tick()
        self._set_vault_keep_screen_on(False)
        clear_vault_key_cache()

    def _clear_vault_thumbnail_jobs(self) -> None:
        with self._vault_thumbnail_lock:
            self._vault_thumbnail_generation += 1
            self._vault_thumbnail_queue.clear()
            self._vault_thumbnail_targets.clear()

    def _ensure_vault_nomedia_files(self) -> None:
        for folder in (self._vault_dir, self._vault_items_dir, self._vault_preview_dir, self._vault_thumbs_dir):
            try:
                folder.mkdir(parents=True, exist_ok=True)
                marker = folder / ".nomedia"
                if not marker.exists():
                    marker.write_text("", encoding="utf-8")
            except OSError as exc:
                print(f"[VAULT] .nomedia setup failed for {folder}: {exc}")

    def _set_vault_keep_screen_on(self, enabled: bool) -> None:
        if self._vault_keep_screen_on == enabled:
            return
        try:
            from jnius import autoclass

            PythonActivity = autoclass("org.kivy.android.PythonActivity")
            LayoutParams = autoclass("android.view.WindowManager$LayoutParams")
            window = PythonActivity.mActivity.getWindow()
            flag = int(LayoutParams.FLAG_KEEP_SCREEN_ON)
            if enabled:
                window.addFlags(flag)
            else:
                window.clearFlags(flag)
            self._vault_keep_screen_on = enabled
            print(f"[VAULT] keep screen on={enabled}")
        except Exception as exc:  # noqa: BLE001
            print(f"[VAULT] keep screen flag failed: {exc}")

    def _save_vault_scroll_position(self) -> None:
        scroll = self._vault_scroll_view
        if scroll is None or not self._vault_scroll_folder:
            return
        try:
            folder = self._normalize_vault_folder(self._vault_scroll_folder)
            scroll_y = float(scroll.scroll_y)
            self._vault_scroll_y_by_folder[folder] = scroll_y
            extent = self._vault_scroll_extent(scroll)
            if extent > 0:
                self._vault_scroll_offset_by_folder[folder] = max(0.0, (1.0 - scroll_y) * extent)
        except Exception:
            pass

    @staticmethod
    def _vault_scroll_extent(scroll: ScrollView) -> float:
        try:
            if not scroll.children:
                return 0.0
            content_height = float(getattr(scroll.children[0], "height", 0) or 0)
            viewport_height = float(getattr(scroll, "height", 0) or 0)
            return max(0.0, content_height - viewport_height)
        except Exception:
            return 0.0

    def _restore_vault_scroll_position(self, scroll: ScrollView, folder: str) -> None:
        try:
            folder = self._normalize_vault_folder(folder)
            extent = self._vault_scroll_extent(scroll)
            if extent > 0 and folder in self._vault_scroll_offset_by_folder:
                offset = max(0.0, self._vault_scroll_offset_by_folder[folder])
                scroll.scroll_y = max(0.0, min(1.0, 1.0 - (offset / extent)))
                return
            scroll.scroll_y = self._vault_scroll_y_by_folder.get(folder, 1.0)
        except Exception:
            pass

    def _schedule_vault_scroll_restore(self, scroll: ScrollView, folder: str) -> None:
        for delay in VAULT_SCROLL_RESTORE_DELAYS:
            Clock.schedule_once(
                lambda _dt, current_scroll=scroll, target=folder: self._restore_vault_scroll_position(
                    current_scroll,
                    target,
                ),
                delay,
            )

    def _dismiss_vault_popup_for_rebuild(self, popup: Popup) -> None:
        self._save_vault_scroll_position()
        previous_state = self._vault_rebuilding_popup
        self._vault_rebuilding_popup = True
        try:
            popup.dismiss()
        except Exception:
            pass
        finally:
            self._vault_rebuilding_popup = previous_state

    @classmethod
    def _normalize_vault_folder(cls, value: object) -> str:
        parts: list[str] = []
        for part in str(value or "").replace("\\", "/").split("/"):
            sanitized = cls._sanitize_filename(part, "").strip()
            if sanitized and sanitized not in {".", ".."}:
                parts.append(sanitized)
        return "/".join(parts)

    def _join_vault_folder(self, *parts: object) -> str:
        return self._normalize_vault_folder("/".join(str(part or "") for part in parts if str(part or "").strip()))

    def _ensure_vault_folder(self, folder: object) -> str:
        normalized = self._normalize_vault_folder(folder)
        if not normalized:
            return ""
        pieces = normalized.split("/")
        existing = set(self._vault_folders)
        changed = False
        for index in range(1, len(pieces) + 1):
            parent = "/".join(pieces[:index])
            if parent not in existing:
                self._vault_folders.append(parent)
                existing.add(parent)
                changed = True
        if changed:
            self._save_vault_folders()
        return normalized

    def _vault_child_folders(self, parent_folder: str) -> list[str]:
        parent_folder = self._normalize_vault_folder(parent_folder)
        prefix = f"{parent_folder}/" if parent_folder else ""
        child_names: set[str] = set()
        for folder in self._vault_folders:
            if parent_folder and folder == parent_folder:
                continue
            if prefix and not folder.startswith(prefix):
                continue
            remainder = folder[len(prefix) :] if prefix else folder
            child = remainder.split("/", 1)[0].strip()
            if child:
                child_names.add(child)
        for item in self._vault_index:
            folder = self._normalize_vault_folder(item.get("vault_folder", ""))
            if prefix and not folder.startswith(prefix):
                continue
            if not prefix and not folder:
                continue
            remainder = folder[len(prefix) :] if prefix else folder
            child = remainder.split("/", 1)[0].strip()
            if child:
                child_names.add(child)
        return sorted((self._join_vault_folder(parent_folder, name) for name in child_names), key=lambda value: value.lower())

    def _vault_items_in_folder(self, folder: str) -> list[dict]:
        folder = self._normalize_vault_folder(folder)
        return [item for item in self._vault_index if self._normalize_vault_folder(item.get("vault_folder", "")) == folder]

    def _vault_folder_item_count(self, folder: str) -> int:
        folder = self._normalize_vault_folder(folder)
        prefix = f"{folder}/" if folder else ""
        return sum(
            1
            for item in self._vault_index
            if self._normalize_vault_folder(item.get("vault_folder", "")) == folder
            or (prefix and self._normalize_vault_folder(item.get("vault_folder", "")).startswith(prefix))
        )

    def _vault_folder_item_counts(self, folders: list[str]) -> dict[str, int]:
        normalized_folders = [self._normalize_vault_folder(folder) for folder in folders]
        counts = {folder: 0 for folder in normalized_folders}
        if not counts:
            return counts
        for item in self._vault_index:
            item_folder = self._normalize_vault_folder(item.get("vault_folder", ""))
            for folder in normalized_folders:
                prefix = f"{folder}/" if folder else ""
                if item_folder == folder or (prefix and item_folder.startswith(prefix)):
                    counts[folder] += 1
        return counts

    def _vault_folder_display_name(self, folder: str) -> str:
        return self._normalize_vault_folder(folder).split("/")[-1] if self._normalize_vault_folder(folder) else self._tr("vault_title")

    def _open_vault(self, *, announce: bool = True, folder: str = "") -> None:
        self._extend_vault_session()
        folder = self._normalize_vault_folder(folder)
        # Reset multi-select when freshly opening or moving to a different folder,
        # but keep it across the in-place refresh that toggles selection mode.
        if announce or folder != self._active_vault_folder:
            self._vault_selection_mode = False
            self._vault_selected_ids.clear()
        previous_popup = self._active_vault_popup
        if previous_popup is not None:
            self._dismiss_vault_popup_for_rebuild(previous_popup)

        content = BoxLayout(orientation="vertical", padding=dp(12), spacing=dp(12))
        self._paint_rounded_background(content, "#f7f8ff", radius=24)
        content.bind(on_touch_down=lambda _instance, _touch: self._extend_vault_session() or False)

        self._vault_session_label = Label(
            text=self._vault_session_text(),
            halign="left",
            valign="middle",
            size_hint_y=None,
            height=dp(24),
            color=get_color_from_hex("#4f5f8b"),
            font_size="12sp",
        )
        self._vault_session_label.bind(width=lambda instance, value: setattr(instance, "text_size", (value, None)))
        content.add_widget(self._vault_session_label)

        if folder:
            path_label = Label(
                text=f"{self._tr('vault_folder_path')}: {folder}",
                halign="left",
                valign="middle",
                size_hint_y=None,
                height=dp(28),
                color=get_color_from_hex("#1f2b54"),
                shorten=True,
                shorten_from="left",
            )
            path_label.bind(width=lambda instance, value: setattr(instance, "text_size", (value, None)))
            content.add_widget(path_label)

        scroll = ScrollView(size_hint=(1, 1), do_scroll_x=False, bar_width=dp(4))
        body = GridLayout(cols=2, spacing=dp(10), size_hint_y=None)
        body.bind(minimum_height=lambda instance, value: setattr(instance, "height", max(value, dp(120))))
        popup = Popup(title=self._tr("vault_title"), content=content, size_hint=(0.94, 0.86))
        self._active_vault_popup = popup
        self._active_vault_folder = folder
        self._vault_scroll_view = scroll
        self._vault_scroll_folder = folder
        popup.bind(on_dismiss=lambda instance: self._clear_active_vault_popup(instance))
        self._vault_content_box = content
        self._vault_body_grid = body
        self._populate_vault_gallery(body, popup, folder)
        scroll.add_widget(body)
        content.add_widget(scroll)

        self._vault_action_bar = self._build_vault_action_bar(popup, folder)
        content.add_widget(self._vault_action_bar)
        popup.open()
        self._schedule_vault_scroll_restore(scroll, folder)

    def _show_vault_tools_popup(self, folder: str) -> None:
        folder = self._normalize_vault_folder(folder)
        content = BoxLayout(orientation="vertical", padding=dp(12), spacing=dp(10))
        self._paint_rounded_background(content, "#f7f8ff", radius=20)

        tools = GridLayout(cols=1, spacing=dp(8), size_hint_y=None)
        tools.bind(minimum_height=lambda instance, value: setattr(instance, "height", value))
        content.add_widget(tools)

        popup = Popup(
            title=self._tr("vault_tools_button"),
            content=content,
            size_hint=(0.86, 0.62),
            title_color=get_color_from_hex("#fff3dc"),
            separator_color=get_color_from_hex("#fff3dc"),
        )

        def add_tool(label_key: str, handler, bg: str, text_color: str = "#fff3dc") -> None:
            button = Button(
                text=self._tr(label_key),
                size_hint_y=None,
                height=dp(44),
                background_normal="",
                background_color=get_color_from_hex(bg),
                color=get_color_from_hex(text_color),
                font_size="13sp",
            )

            def run_handler(*_args: object) -> None:
                popup.dismiss()
                handler()

            button.bind(on_release=run_handler)
            tools.add_widget(button)

        add_tool("vault_export_all_button", lambda target=folder: self._export_vault_scope(target), "#7d90c7")
        add_tool("vault_delete_duplicates_button", lambda target=folder: self._delete_vault_duplicates(target), "#d94b75")
        add_tool("vault_clean_orphans_button", self._clean_vault_orphan_files, "#5f8a70")
        has_optimizable_items = any(
            vault_item_succeeded(item) and not self._vault_item_is_v3(item)
            for item in self._vault_items_under_folder(folder)
        )
        if has_optimizable_items:
            add_tool("vault_optimize_v3_button", lambda target=folder: self._migrate_vault_scope_to_v2(target), "#5f8a70")
        has_missing_video_previews = any(
            vault_item_succeeded(item)
            and self._vault_item_media_kind(item) == "video"
            and not self._cached_vault_video_thumbnail_path(item).exists()
            for item in self._vault_items_under_folder(folder)
        )
        if has_missing_video_previews:
            add_tool("vault_optimize_previews_button", lambda target=folder: self._optimize_vault_video_previews(target), "#5f8a70")
        add_tool("vault_stream_stats_button", self._show_vault_stream_stats, "#7d90c7")
        add_tool("settings_close", lambda: None, "#ff8ab5", "#ffffff")
        popup.open()

    def _clear_active_vault_popup(self, popup: Popup) -> None:
        if self._active_vault_popup is popup:
            self._save_vault_scroll_position()
            self._active_vault_popup = None
            self._vault_session_label = None
            self._vault_scroll_view = None
            self._vault_scroll_folder = ""
            if not self._vault_rebuilding_popup and not self._vault_locking:
                self._vault_session_deadline = 0.0
                self._clear_vault_thumbnail_jobs()
                if not self._vault_external_preview_active:
                    self._prune_vault_stream_tokens(force=True)
                self._cleanup_pending_vault_preview_uris()
                self._cleanup_stale_vault_preview_media()
                self._cleanup_private_vault_preview_cache()
                self._cancel_vault_session_tick()

    def _refresh_vault_popup(self, folder: str | None = None) -> None:
        target_folder = self._active_vault_folder if folder is None else self._normalize_vault_folder(folder)
        self._open_vault(announce=False, folder=target_folder)

    # --- Selection mode (multi-select batch export/delete) ---

    def _enter_vault_selection_mode(self) -> None:
        # Toggle selection mode without rebuilding the whole gallery: only the
        # bottom action bar is swapped. Cards already route taps through
        # _on_vault_card_tapped, which checks _vault_selection_mode live.
        if self._active_vault_popup is None:
            return
        self._vault_selection_mode = True
        self._vault_selected_ids.clear()
        self._extend_vault_session()
        self._swap_vault_action_bar()

    def _exit_vault_selection_mode(self) -> None:
        self._vault_selection_mode = False
        self._reset_vault_card_highlights()
        self._vault_selected_ids.clear()
        self._extend_vault_session()
        self._swap_vault_action_bar()

    def _swap_vault_action_bar(self) -> None:
        content = self._vault_content_box
        if content is None:
            return
        if self._vault_action_bar is not None and self._vault_action_bar.parent is content:
            content.remove_widget(self._vault_action_bar)
        new_bar = self._build_vault_action_bar(self._active_vault_popup, self._active_vault_folder)
        content.add_widget(new_bar)
        self._vault_action_bar = new_bar

    def _reset_vault_card_highlights(self) -> None:
        grid = self._vault_body_grid
        if grid is None:
            return
        for child in grid.children:
            color = getattr(child, "_vault_bg_color", None)
            if color is not None:
                color.rgba = get_color_from_hex("#ffffff")

    def _on_vault_card_tapped(self, vault_item: dict, card: BoxLayout) -> None:
        self._extend_vault_session()
        if not self._vault_selection_mode:
            self._open_vault_item(vault_item)
            return
        item_id = str(vault_item.get("id", ""))
        if not item_id:
            return
        if item_id in self._vault_selected_ids:
            self._vault_selected_ids.discard(item_id)
        else:
            self._vault_selected_ids.add(item_id)
        self._apply_vault_card_selection(card)
        self._refresh_vault_selection_bar()

    def _apply_vault_card_selection(self, card: BoxLayout) -> None:
        item_id = getattr(card, "_vault_item_id", "")
        selected = item_id in self._vault_selected_ids
        color = getattr(card, "_vault_bg_color", None)
        if color is not None:
            color.rgba = get_color_from_hex("#cdd9ff" if selected else "#ffffff")

    def _refresh_vault_selection_bar(self) -> None:
        count = len(self._vault_selected_ids)
        if self._vault_sel_export_btn is not None:
            self._vault_sel_export_btn.text = self._tr("vault_selection_export_button", count=count)
        if self._vault_sel_delete_btn is not None:
            self._vault_sel_delete_btn.text = self._tr("vault_selection_delete_button", count=count)

    def _selected_vault_items(self) -> list[dict]:
        return [
            item
            for item in self._vault_index
            if str(item.get("id", "")) in self._vault_selected_ids and vault_item_succeeded(item)
        ]

    def _show_vault_confirm(self, message: str, on_confirm, *, confirm_key: str = "vault_confirm_button", confirm_bg: str = "#d94b75") -> None:
        content = BoxLayout(orientation="vertical", padding=dp(16), spacing=dp(14))
        self._paint_rounded_background(content, "#f7f8ff", radius=20)
        label = Label(
            text=message,
            halign="left",
            valign="middle",
            color=get_color_from_hex("#1f2b54"),
        )
        label.bind(size=lambda instance, value: setattr(instance, "text_size", value))
        content.add_widget(label)

        buttons = BoxLayout(orientation="horizontal", spacing=dp(10), size_hint_y=None, height=dp(46))
        cancel_button = Button(
            text=self._tr("vault_cancel_button"),
            background_normal="",
            background_color=get_color_from_hex("#6f7ca5"),
            color=get_color_from_hex("#fff3dc"),
        )
        confirm_button = Button(
            text=self._tr(confirm_key),
            background_normal="",
            background_color=get_color_from_hex(confirm_bg),
            color=get_color_from_hex("#ffffff"),
        )
        buttons.add_widget(cancel_button)
        buttons.add_widget(confirm_button)
        content.add_widget(buttons)

        popup = Popup(title=self._tr("vault_title"), content=content, size_hint=(0.86, 0.5))
        cancel_button.bind(on_release=lambda *_args: popup.dismiss())

        def run_confirm(*_args: object) -> None:
            popup.dismiss()
            on_confirm()

        confirm_button.bind(on_release=run_confirm)
        popup.open()

    def _export_vault_selected(self) -> None:
        items = self._selected_vault_items()
        if not items:
            self._show_popup(self._tr("vault_title"), self._tr("vault_selection_empty"))
            return
        folder = self._active_vault_folder
        self._show_vault_confirm(
            self._tr("vault_batch_export_confirm", count=len(items)),
            lambda captured=items, target=folder: self._run_vault_batch_export(captured, target),
            confirm_key="vault_export_button",
            confirm_bg="#7d90c7",
        )

    def _run_vault_batch_export(self, items: list[dict], folder: str) -> None:
        self._vault_selection_mode = False
        self._vault_selected_ids.clear()
        total = len(items)
        self._show_vault_import_progress(total, folder=folder)
        self._update_vault_import_progress(0, total, self._tr("vault_export_all_progress"))
        threading.Thread(target=self._export_vault_items, args=(items, folder), daemon=True).start()

    def _delete_vault_selected(self) -> None:
        items = self._selected_vault_items()
        if not items:
            self._show_popup(self._tr("vault_title"), self._tr("vault_selection_empty"))
            return
        folder = self._active_vault_folder
        self._show_vault_confirm(
            self._tr("vault_batch_delete_confirm", count=len(items)),
            lambda captured=items, target=folder: self._run_vault_batch_delete(captured, target),
            confirm_key="vault_delete_button",
            confirm_bg="#d94b75",
        )

    def _run_vault_batch_delete(self, items: list[dict], folder: str) -> None:
        self._vault_selection_mode = False
        self._vault_selected_ids.clear()
        total = len(items)
        self._show_vault_import_progress(total, folder=folder)
        self._update_vault_import_progress(0, total, self._tr("vault_batch_delete_progress"))
        threading.Thread(target=self._delete_vault_selected_items, args=(items, folder), daemon=True).start()

    def _delete_vault_selected_items(self, items: list[dict], folder: str) -> None:
        removed_ids: set[str] = set()
        failed_count = 0
        total = len(items)
        cancelled = False
        for index, item in enumerate(items, start=1):
            try:
                self._raise_if_vault_operation_cancelled()
            except _VaultOperationCancelled:
                cancelled = True
                break
            Clock.schedule_once(
                lambda _dt, done=index, total_count=total: self._update_vault_import_progress(
                    done,
                    total_count,
                    self._tr("vault_batch_delete_progress"),
                )
            )
            try:
                stored_path = Path(str(item.get("path", "")))
                if stored_path.exists():
                    stored_path.unlink()
                self._delete_vault_item_preview_cache(item)
                removed_ids.add(str(item.get("id", "")))
            except Exception as exc:  # noqa: BLE001
                print(f"[VAULT] batch delete item failed: {exc}")
                failed_count += 1

        if removed_ids:
            self._vault_index = [item for item in self._vault_index if str(item.get("id", "")) not in removed_ids]
            self._save_vault_index()

        if cancelled:
            Clock.schedule_once(lambda _dt, target=folder: self._finish_vault_operation_cancelled(target))
            return

        Clock.schedule_once(
            lambda _dt, deleted=len(removed_ids), failed=failed_count, target=folder: self._finish_vault_batch_delete(
                deleted,
                failed,
                target,
            )
        )

    def _finish_vault_batch_delete(self, deleted_count: int, failed_count: int, folder: str) -> None:
        self._close_vault_import_progress()
        self._refresh_history_text()
        self._refresh_vault_popup(folder)
        self._show_popup(
            self._tr("vault_title"),
            self._tr("vault_batch_delete_done", count=deleted_count, failed=failed_count),
        )

    def _build_vault_action_bar(self, popup: Popup, folder: str) -> GridLayout:
        if self._vault_selection_mode:
            count = len(self._vault_selected_ids)
            bar = GridLayout(cols=3, spacing=dp(6), size_hint_y=None, height=dp(44))
            export_button = Button(
                text=self._tr("vault_selection_export_button", count=count),
                background_normal="",
                background_color=get_color_from_hex("#7d90c7"),
                color=get_color_from_hex("#fff3dc"),
                font_size="11sp",
            )
            export_button.bind(on_release=lambda *_args: self._export_vault_selected())
            delete_button = Button(
                text=self._tr("vault_selection_delete_button", count=count),
                background_normal="",
                background_color=get_color_from_hex("#d94b75"),
                color=get_color_from_hex("#fff3dc"),
                font_size="11sp",
            )
            delete_button.bind(on_release=lambda *_args: self._delete_vault_selected())
            cancel_button = Button(
                text=self._tr("vault_selection_cancel_button"),
                background_normal="",
                background_color=get_color_from_hex("#ff8ab5"),
                color=get_color_from_hex("#ffffff"),
                font_size="11sp",
            )
            cancel_button.bind(on_release=lambda *_args: self._exit_vault_selection_mode())
            self._vault_sel_export_btn = export_button
            self._vault_sel_delete_btn = delete_button
            bar.add_widget(export_button)
            bar.add_widget(delete_button)
            bar.add_widget(cancel_button)
            return bar

        self._vault_sel_export_btn = None
        self._vault_sel_delete_btn = None
        specs: list[tuple[str, object, str, str]] = []
        if folder:
            parent_folder = "/".join(folder.split("/")[:-1])
            specs.append(
                (
                    "vault_back_short_button",
                    lambda *_args, target=parent_folder: self._open_vault(announce=False, folder=target),
                    "#6f7ca5",
                    "#fff3dc",
                )
            )
        specs.extend(
            [
                ("vault_add_menu_button", lambda *_args, target=folder: self._show_vault_add_menu(popup, target), "#5f8a70", "#fff3dc"),
                ("vault_select_button", lambda *_args: self._enter_vault_selection_mode(), "#7d90c7", "#fff3dc"),
                ("vault_tools_short_button", lambda *_args, target=folder: self._show_vault_tools_popup(target), "#7d90c7", "#fff3dc"),
                ("settings_close", lambda *_args: self._lock_vault(), "#ff8ab5", "#ffffff"),
            ]
        )
        bar = GridLayout(cols=len(specs), spacing=dp(6), size_hint_y=None, height=dp(44))
        for label_key, handler, bg, text_color in specs:
            button = Button(
                text=self._tr(label_key),
                background_normal="",
                background_color=get_color_from_hex(bg),
                color=get_color_from_hex(text_color),
                font_size="11sp",
            )
            button.bind(on_release=handler)
            bar.add_widget(button)
        return bar

    def _show_vault_add_menu(self, popup: Popup, folder: str) -> None:
        folder = self._normalize_vault_folder(folder)
        content = BoxLayout(orientation="vertical", padding=dp(12), spacing=dp(10))
        self._paint_rounded_background(content, "#f7f8ff", radius=20)
        menu = GridLayout(cols=1, spacing=dp(8), size_hint_y=None)
        menu.bind(minimum_height=lambda instance, value: setattr(instance, "height", value))
        content.add_widget(menu)

        add_popup = Popup(title=self._tr("vault_add_menu_button"), content=content, size_hint=(0.82, 0.5))

        def add_action(label_key: str, handler, bg: str, text_color: str = "#fff3dc") -> None:
            button = Button(
                text=self._tr(label_key),
                size_hint_y=None,
                height=dp(44),
                background_normal="",
                background_color=get_color_from_hex(bg),
                color=get_color_from_hex(text_color),
                font_size="13sp",
            )

            def run_handler(*_args: object) -> None:
                add_popup.dismiss()
                handler()

            button.bind(on_release=run_handler)
            menu.add_widget(button)

        add_action("vault_import_files_button", lambda: self._pick_vault_import(popup, folder), "#6f7ca5")
        add_action("vault_import_folder_button", lambda: self._pick_vault_folder_import(popup, folder), "#5f8a70")
        add_action("vault_new_folder_button", lambda: self._show_create_vault_folder_popup(folder), "#6f7ca5")
        add_action("settings_close", lambda: None, "#ff8ab5", "#ffffff")
        add_popup.open()

    def _populate_vault_gallery(self, container: GridLayout, popup: Popup, folder: str) -> None:
        folder = self._normalize_vault_folder(folder)
        child_folders = self._vault_child_folders(folder)
        folder_items = self._vault_items_in_folder(folder)
        if not child_folders and not folder_items:
            container.cols = 1
            empty = Label(
                text=self._tr("vault_empty"),
                halign="left",
                valign="top",
                size_hint_y=None,
                color=get_color_from_hex("#4f5f8b"),
            )
            empty.bind(
                width=lambda instance, value: setattr(instance, "text_size", (value, None)),
                texture_size=lambda instance, value: setattr(instance, "height", max(value[1] + dp(16), dp(96))),
            )
            container.add_widget(empty)
            return

        container.cols = 2
        folder_counts = self._vault_folder_item_counts(child_folders)
        for child_folder in child_folders:
            container.add_widget(self._build_vault_folder_card(child_folder, folder_counts.get(child_folder, 0)))

        self._populate_vault_item_cards(container, popup, folder, list(reversed(folder_items)))

    def _populate_vault_item_cards(self, container: GridLayout, popup: Popup, folder: str, items: list[dict]) -> None:
        if not items:
            return

        state = {"index": 0, "restore_until": time.monotonic() + 0.6}

        def add_batch(_dt: float) -> None:
            if self._active_vault_popup is not popup or container.parent is None:
                return
            start = int(state["index"])
            end = min(start + VAULT_GALLERY_CARD_BATCH_SIZE, len(items))
            for item in items[start:end]:
                container.add_widget(self._build_vault_item_card(item, popup))
            state["index"] = end
            if self._vault_scroll_view is not None and time.monotonic() <= float(state["restore_until"]):
                self._restore_vault_scroll_position(self._vault_scroll_view, folder)
            if end < len(items):
                Clock.schedule_once(add_batch, 0)

        Clock.schedule_once(add_batch, 0)

    def _build_vault_item_card(self, item: dict, popup: Popup) -> BoxLayout:
        item_id = str(item.get("id", ""))
        selected = self._vault_selection_mode and item_id in self._vault_selected_ids
        card = BoxLayout(orientation="vertical", spacing=dp(8), size_hint_y=None, padding=dp(10), height=dp(184))
        card._vault_item_id = item_id  # type: ignore[attr-defined]
        card._vault_bg_color = self._paint_rounded_background(  # type: ignore[attr-defined]
            card, "#cdd9ff" if selected else "#ffffff", radius=24
        )

        preview = self._build_vault_gallery_preview(
            item, on_tap=lambda vault_item, owner=card: self._on_vault_card_tapped(vault_item, owner)
        )
        card.add_widget(preview)

        details = BoxLayout(orientation="vertical", spacing=dp(4))
        title = Label(
            text=str(item.get("title", "file")),
            halign="left",
            valign="middle",
            bold=True,
            size_hint_y=None,
            font_size="12sp",
            color=get_color_from_hex("#1f2b54"),
            shorten=True,
            shorten_from="right",
            max_lines=2,
        )
        title.bind(
            width=lambda instance, value: setattr(instance, "text_size", (value, None)),
            texture_size=lambda instance, value: setattr(instance, "height", min(value[1] + dp(4), dp(40))),
        )
        details.add_widget(title)

        meta = Label(
            text=f"{str(item.get('ext', '?')).upper()}  {str(item.get('filesize', '?'))}  {self._vault_item_format_label(item)}",
            halign="left",
            valign="middle",
            size_hint_y=None,
            color=get_color_from_hex("#55658f"),
        )
        meta.bind(
            width=lambda instance, value: setattr(instance, "text_size", (value, None)),
            texture_size=lambda instance, value: setattr(instance, "height", value[1] + dp(2)),
        )
        details.add_widget(meta)

        card.add_widget(details)
        return card

    def _build_vault_folder_card(self, folder: str, item_count: int | None = None) -> BoxLayout:
        card = BoxLayout(orientation="vertical", spacing=dp(8), size_hint_y=None, padding=dp(10), height=dp(168))
        self._paint_rounded_background(card, "#ffffff", radius=24)

        folder_button = Button(
            text=self._tr("vault_folder_label"),
            size_hint_y=None,
            height=dp(82),
            background_normal="",
            background_color=get_color_from_hex("#6f7ca5"),
            color=get_color_from_hex("#fff3dc"),
            bold=True,
        )
        folder_button.bind(on_release=lambda *_args, target=folder: self._open_vault(announce=False, folder=target))
        card.add_widget(folder_button)

        title = Label(
            text=self._vault_folder_display_name(folder),
            halign="left",
            valign="middle",
            bold=True,
            size_hint_y=None,
            font_size="13sp",
            color=get_color_from_hex("#1f2b54"),
            shorten=True,
            shorten_from="right",
            max_lines=2,
        )
        title.bind(
            width=lambda instance, value: setattr(instance, "text_size", (value, None)),
            texture_size=lambda instance, value: setattr(instance, "height", min(value[1] + dp(4), dp(40))),
        )
        card.add_widget(title)

        meta = Label(
            text=self._tr("vault_folder_count", count=self._vault_folder_item_count(folder) if item_count is None else item_count),
            halign="left",
            valign="middle",
            size_hint_y=None,
            height=dp(24),
            color=get_color_from_hex("#55658f"),
        )
        meta.bind(width=lambda instance, value: setattr(instance, "text_size", (value, None)))
        card.add_widget(meta)
        return card

    def _show_create_vault_folder_popup(self, parent_folder: str) -> None:
        parent_folder = self._normalize_vault_folder(parent_folder)
        content = BoxLayout(orientation="vertical", padding=dp(12), spacing=dp(10))
        name_input = TextInput(
            hint_text=self._tr("vault_new_folder_hint"),
            multiline=False,
            size_hint_y=None,
            height=dp(48),
            background_color=get_color_from_hex("#ffffff"),
            foreground_color=get_color_from_hex("#1f2b54"),
            cursor_color=get_color_from_hex("#1f2b54"),
        )
        content.add_widget(name_input)

        actions = BoxLayout(orientation="horizontal", spacing=dp(8), size_hint_y=None, height=dp(44))
        create_button = Button(
            text=self._tr("vault_create_button"),
            background_normal="",
            background_color=get_color_from_hex("#5f8a70"),
            color=get_color_from_hex("#fff3dc"),
        )
        cancel_button = Button(
            text=self._tr("settings_close"),
            background_normal="",
            background_color=get_color_from_hex("#ff8ab5"),
            color=get_color_from_hex("#ffffff"),
        )
        actions.add_widget(create_button)
        actions.add_widget(cancel_button)
        content.add_widget(actions)

        popup = Popup(title=self._tr("vault_new_folder_button"), content=content, size_hint=(0.86, 0.28))

        def create_folder(*_args: object) -> None:
            folder = self._join_vault_folder(parent_folder, name_input.text)
            if not folder:
                return
            self._ensure_vault_folder(folder)
            popup.dismiss()
            self._refresh_vault_popup(parent_folder)

        create_button.bind(on_release=create_folder)
        cancel_button.bind(on_release=lambda *_args: popup.dismiss())
        popup.open()

    def _pick_vault_import(self, popup: Popup, folder: str = "") -> None:
        self._extend_vault_session()
        folder = self._normalize_vault_folder(folder)
        try:
            from android.activity import bind, unbind
            from jnius import autoclass

            PythonActivity = autoclass("org.kivy.android.PythonActivity")
            Intent = autoclass("android.content.Intent")

            request_code = 9142

            def on_activity_result(result_request_code: int, result_code: int, intent: object) -> None:
                if result_request_code != request_code:
                    return
                try:
                    unbind(on_activity_result=on_activity_result)
                except Exception:
                    pass
                uri_values = self._extract_vault_import_uri_values(intent)
                self._extend_vault_session()
                print(f"[VAULT] activity result code={int(result_code)} uris={len(uri_values)}")
                Clock.schedule_once(
                    lambda _dt, code=int(result_code), uris=uri_values, target=folder: self._handle_vault_import_result(
                        code,
                        uris,
                        target,
                    )
                )

            bind(on_activity_result=on_activity_result)
            picker_action = str(getattr(Intent, "ACTION_OPEN_DOCUMENT", Intent.ACTION_GET_CONTENT))
            intent = Intent(picker_action)
            intent.addCategory(Intent.CATEGORY_OPENABLE)
            intent.setType("*/*")
            intent.putExtra(Intent.EXTRA_ALLOW_MULTIPLE, True)
            intent.addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
            intent.addFlags(int(getattr(Intent, "FLAG_GRANT_WRITE_URI_PERMISSION", 0)))
            intent.addFlags(int(getattr(Intent, "FLAG_GRANT_PERSISTABLE_URI_PERMISSION", 0)))
            intent.addFlags(int(getattr(Intent, "FLAG_GRANT_PREFIX_URI_PERMISSION", 0)))
            print(f"[VAULT] launching picker action={picker_action}")
            PythonActivity.mActivity.startActivityForResult(intent, request_code)
        except Exception as exc:  # noqa: BLE001
            self._show_popup(self._tr("vault_title"), self._friendly_vault_error_message(exc))

    def _pick_vault_folder_import(self, popup: Popup, folder: str = "") -> None:
        self._extend_vault_session()
        folder = self._normalize_vault_folder(folder)
        try:
            from android.activity import bind, unbind
            from jnius import autoclass

            PythonActivity = autoclass("org.kivy.android.PythonActivity")
            Intent = autoclass("android.content.Intent")

            request_code = 9144

            def on_activity_result(result_request_code: int, result_code: int, intent: object) -> None:
                if result_request_code != request_code:
                    return
                try:
                    unbind(on_activity_result=on_activity_result)
                except Exception:
                    pass
                uri_value = self._extract_vault_import_uri_value(intent)
                self._extend_vault_session()
                print(f"[VAULT] tree result code={int(result_code)} uri={'set' if uri_value else 'empty'}")
                Clock.schedule_once(
                    lambda _dt, code=int(result_code), uri=uri_value, target=folder: self._handle_vault_folder_import_result(
                        code,
                        uri,
                        target,
                    )
                )

            bind(on_activity_result=on_activity_result)
            intent = Intent(Intent.ACTION_OPEN_DOCUMENT_TREE)
            intent.addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
            intent.addFlags(int(getattr(Intent, "FLAG_GRANT_WRITE_URI_PERMISSION", 0)))
            intent.addFlags(int(getattr(Intent, "FLAG_GRANT_PERSISTABLE_URI_PERMISSION", 0)))
            intent.addFlags(int(getattr(Intent, "FLAG_GRANT_PREFIX_URI_PERMISSION", 0)))
            print("[VAULT] launching folder picker")
            PythonActivity.mActivity.startActivityForResult(intent, request_code)
        except Exception as exc:  # noqa: BLE001
            self._show_popup(self._tr("vault_title"), self._friendly_vault_error_message(exc))

    def _handle_vault_import_result(self, result_code: int, uri_values: list[str], folder: str) -> None:
        self._extend_vault_session()
        try:
            from jnius import autoclass

            Activity = autoclass("android.app.Activity")
        except Exception:
            Activity = None

        success_code = int(getattr(Activity, "RESULT_OK", -1)) if Activity is not None else -1
        print(f"[VAULT] handle result code={result_code} success_code={success_code} uris={len(uri_values)}")
        if result_code != success_code:
            if self._active_vault_popup is None:
                self._open_vault(announce=False, folder=folder)
            return

        if not uri_values:
            self._show_popup(
                self._tr("vault_title"),
                self._tr("vault_import_failed"),
                on_dismiss=lambda: self._refresh_vault_popup(folder),
            )
            return

        self._vault_import_active = True
        self._refresh_vault_session_label()
        threading.Thread(target=self._import_uris_into_vault, args=(uri_values, folder), daemon=True).start()

    def _handle_vault_folder_import_result(self, result_code: int, uri_value: str, folder: str) -> None:
        self._extend_vault_session()
        try:
            from jnius import autoclass

            Activity = autoclass("android.app.Activity")
        except Exception:
            Activity = None

        success_code = int(getattr(Activity, "RESULT_OK", -1)) if Activity is not None else -1
        print(f"[VAULT] handle tree result code={result_code} success_code={success_code} uri={'set' if uri_value else 'empty'}")
        if result_code != success_code:
            if self._active_vault_popup is None:
                self._open_vault(announce=False, folder=folder)
            return
        if not uri_value:
            self._show_popup(
                self._tr("vault_title"),
                self._tr("vault_import_failed"),
                on_dismiss=lambda: self._refresh_vault_popup(folder),
            )
            return
        self._vault_import_active = True
        self._refresh_vault_session_label()
        threading.Thread(target=self._import_tree_into_vault, args=(uri_value, folder), daemon=True).start()

    def _import_uri_into_vault(self, uri_value: str) -> None:
        self._import_uris_into_vault([uri_value], self._active_vault_folder)

    def _import_uris_into_vault(self, uri_values: list[str], folder: str) -> None:
        folder = self._ensure_vault_folder(folder)
        total_count = len(uri_values)
        Clock.schedule_once(
            lambda _dt, total=total_count, target=folder: self._show_vault_import_progress(total, folder=target)
        )
        imported_items: list[dict] = []
        duplicate_count = 0
        retained_count = 0
        failed_count = 0
        last_error: Exception | None = None

        for index, uri_value in enumerate(uri_values, start=1):
            try:
                self._raise_if_vault_operation_cancelled()
                print(f"[VAULT] importing uri={uri_value[:96]}")
                Clock.schedule_once(
                    lambda _dt, current=index, total=total_count: self._update_vault_import_progress(
                        current - 1,
                        total,
                        self._tr("vault_import_progress_reading", current=current, total=total),
                    )
                )
                metadata_name, _metadata_mime, metadata_size = self._read_android_uri_metadata(uri_value)
                if metadata_name and metadata_size >= 0:
                    duplicate_item = self._find_duplicate_vault_item(metadata_name, metadata_size)
                    if duplicate_item is not None:
                        duplicate_count += 1
                        source_removed = self._delete_android_uri_source(uri_value)
                        retained_count += 0 if source_removed else 1
                        Clock.schedule_once(
                        lambda _dt, done=index, total=total_count, name=metadata_name: self._update_vault_import_progress(
                            done,
                            total,
                            self._tr("vault_import_progress_duplicate", current=done, total=total, title=name),
                        )
                        )
                        continue
                vault_item = self._store_android_uri_in_vault(
                    uri_value,
                    vault_folder=folder,
                    save_index=len(uri_values) == 1,
                    progress=lambda bytes_done, current=index, total=total_count, name=metadata_name: Clock.schedule_once(
                        lambda _dt: self._update_vault_import_progress(
                            current - 1,
                            total,
                            self._tr(
                                "vault_import_progress_reading_bytes",
                                current=current,
                                total=total,
                                percent=int(round((bytes_done / max(metadata_size, 1)) * 100)) if metadata_size > 0 else 0,
                                size=format_size(bytes_done),
                            ),
                        )
                    ),
                )
                original_name = str(vault_item.get("original_name", "file"))
                duplicate_item = self._find_duplicate_vault_item(
                    original_name,
                    int(vault_item.get("filesize_bytes", 0) or 0),
                    exclude_id=str(vault_item.get("id", "")),
                )
                if duplicate_item is not None:
                    self._remove_vault_item(vault_item)
                    duplicate_count += 1
                    source_removed = self._delete_android_uri_source(uri_value)
                    retained_count += 0 if source_removed else 1
                    Clock.schedule_once(
                        lambda _dt, done=index, total=total_count, name=original_name: self._update_vault_import_progress(
                            done,
                            total,
                            self._tr("vault_import_progress_duplicate", current=done, total=total, title=name),
                        )
                    )
                    continue
                if not vault_item_succeeded(vault_item):
                    raise OSError("Vault import did not create a stored file.")
                source_removed = self._delete_android_uri_source(uri_value)
                retained_count += 0 if source_removed else 1
                imported_items.append(vault_item)
                Clock.schedule_once(
                    lambda _dt, done=index, total=total_count, name=original_name: self._update_vault_import_progress(
                        done,
                        total,
                        self._tr("vault_import_progress_saved", current=done, total=total, title=name),
                    )
                )
            except _VaultOperationCancelled:
                if imported_items and len(uri_values) > 1:
                    self._save_vault_index()
                Clock.schedule_once(lambda _dt, target=folder: self._finish_vault_operation_cancelled(target))
                return
            except Exception as exc:  # noqa: BLE001
                print(f"[VAULT] import failed: {exc}")
                failed_count += 1
                last_error = exc
                Clock.schedule_once(
                    lambda _dt, done=index, failed=failed_count, total=total_count: self._update_vault_import_progress(
                        done,
                        total,
                        self._tr("vault_import_progress_failed", current=done, total=total, failed=failed),
                    )
                )

        if imported_items and len(uri_values) > 1:
            self._save_vault_index()

        if not imported_items and duplicate_count <= 0:
            message = self._friendly_vault_error_message(last_error or OSError("Vault import failed."))
            Clock.schedule_once(
                lambda _dt, msg=message, target=folder: (
                    self._close_vault_import_progress(),
                    self._show_popup(
                        self._tr("vault_title"),
                        msg,
                        on_dismiss=lambda: self._refresh_vault_popup(target),
                    ),
                )
            )
            return

        if len(imported_items) == 1 and len(uri_values) == 1:
            item = imported_items[0]
            source_removed = retained_count == 0
            Clock.schedule_once(
                lambda _dt, vault_item=item, removed=source_removed, uri=uri_values[0]: self._finish_vault_import(
                    vault_item,
                    source_removed=removed,
                    uri_value=uri,
                )
            )
            return

        Clock.schedule_once(
            lambda _dt, count=len(imported_items), duplicate=duplicate_count, failed=failed_count, retained=retained_count, target=folder: self._finish_vault_import_batch(
                count,
                duplicate_count=duplicate,
                failed_count=failed,
                retained_count=retained,
                folder=target,
            )
        )

    def _import_tree_into_vault(self, tree_uri_value: str, folder: str) -> None:
        try:
            Clock.schedule_once(lambda _dt, target=folder: self._show_vault_import_progress(1, folder=target))
            Clock.schedule_once(lambda _dt: self._update_vault_import_progress(0, 1, self._tr("vault_import_scanning_folder")))
            imported_count, duplicate_count, failed_count, retained_count, root_folder = self._import_android_tree_payloads(tree_uri_value, folder)
        except _VaultOperationCancelled:
            Clock.schedule_once(lambda _dt, target=folder: self._finish_vault_operation_cancelled(target))
            return
        except Exception as exc:  # noqa: BLE001
            print(f"[VAULT] import failed: {exc}")
            message = self._friendly_vault_error_message(exc)
            Clock.schedule_once(
                lambda _dt, msg=message, target=folder: (
                    self._close_vault_import_progress(),
                    self._show_popup(
                        self._tr("vault_title"),
                        msg,
                        on_dismiss=lambda: self._refresh_vault_popup(target),
                    ),
                )
            )
            return

        Clock.schedule_once(
            lambda _dt, count=imported_count, duplicate=duplicate_count, failed=failed_count, retained=retained_count, target=root_folder: self._finish_vault_import_batch(
                count,
                duplicate_count=duplicate,
                failed_count=failed,
                retained_count=retained,
                folder=target,
            )
        )

    @classmethod
    def _extract_vault_import_uri_value(cls, intent: object) -> str:
        uri = cls._extract_vault_import_uri(intent)
        if uri is None:
            return ""
        try:
            return str(uri.toString() or "").strip()
        except Exception:
            return str(uri).strip()

    @classmethod
    def _extract_vault_import_uri_values(cls, intent: object) -> list[str]:
        uri_values: list[str] = []
        seen: set[str] = set()

        def add_uri(uri: object | None) -> None:
            if uri is None:
                return
            value = cls._android_uri_to_string(uri)
            if value and value not in seen:
                seen.add(value)
                uri_values.append(value)

        try:
            clip_data = intent.getClipData()
            if clip_data is not None:
                for index in range(int(clip_data.getItemCount())):
                    item = clip_data.getItemAt(index)
                    if item is not None:
                        add_uri(item.getUri())
        except Exception:
            pass

        try:
            add_uri(intent.getData())
        except Exception:
            pass

        if not uri_values:
            uri_value = cls._extract_vault_import_uri_value(intent)
            if uri_value:
                uri_values.append(uri_value)
        return uri_values

    @staticmethod
    def _extract_vault_import_uri(intent: object) -> object | None:
        try:
            uri = intent.getData()
            if uri is not None:
                return uri
        except Exception:
            pass

        try:
            clip_data = intent.getClipData()
            if clip_data is not None and int(clip_data.getItemCount()) > 0:
                first_item = clip_data.getItemAt(0)
                if first_item is not None:
                    uri = first_item.getUri()
                    if uri is not None:
                        return uri
        except Exception:
            pass

        try:
            from jnius import autoclass

            Intent = autoclass("android.content.Intent")
            uri = intent.getParcelableExtra(Intent.EXTRA_STREAM)
            if uri is not None:
                return uri
        except Exception:
            pass

        return None

    def _finish_vault_import(self, vault_item: dict, *, source_removed: bool, uri_value: str) -> None:
        self._close_vault_import_progress()
        if source_removed:
            self._refresh_vault_popup(str(vault_item.get("vault_folder", "")))
            return
        if self._request_delete_original_confirmation(uri_value, vault_item):
            return
        self._refresh_vault_popup(str(vault_item.get("vault_folder", "")))
        self._show_popup(
            self._tr("vault_title"),
            self._tr("vault_import_original_retained", title=vault_item.get("title", "file")),
        )

    def _finish_vault_import_batch(
        self,
        imported_count: int,
        *,
        duplicate_count: int = 0,
        failed_count: int,
        retained_count: int = 0,
        folder: str,
    ) -> None:
        folder = self._normalize_vault_folder(folder)
        self._close_vault_import_progress()
        self._refresh_vault_popup(folder)
        if duplicate_count:
            message_key = "vault_import_batch_dedup_summary"
        elif failed_count and retained_count:
            message_key = "vault_import_batch_partial_retained"
        elif failed_count:
            message_key = "vault_import_batch_partial"
        elif retained_count:
            message_key = "vault_import_batch_retained"
        else:
            message_key = "vault_import_batch_moved_success"
        self._show_popup(
            self._tr("vault_title"),
            self._tr(
                message_key,
                count=imported_count,
                duplicate=duplicate_count,
                failed=failed_count,
                retained=retained_count,
            ),
        )

    def _show_vault_import_progress(self, total_count: int, *, folder: str) -> None:
        self._vault_import_active = True
        self._set_vault_keep_screen_on(True)
        self._extend_vault_session()
        if self._vault_progress_popup is not None:
            self._update_vault_import_progress(0, max(total_count, 1), self._tr("vault_import_loading"))
            return
        self._vault_operation_cancel_event.clear()

        content = BoxLayout(orientation="vertical", padding=dp(12), spacing=dp(12))
        self._paint_rounded_background(content, "#26355f", radius=20)
        label = Label(
            text=self._tr("vault_import_loading"),
            halign="left",
            valign="middle",
            size_hint_y=None,
            height=dp(76),
            color=get_color_from_hex("#fff3dc"),
        )
        label.bind(
            width=lambda instance, value: setattr(instance, "text_size", (value, None)),
            texture_size=lambda instance, value: setattr(instance, "height", max(dp(76), value[1] + dp(10))),
        )
        bar = ProgressBar(max=max(total_count, 1), value=0, size_hint_y=None, height=dp(18))
        hint = Label(
            text=self._tr("vault_import_progress_hint"),
            halign="left",
            valign="middle",
            size_hint_y=None,
            height=dp(34),
            color=get_color_from_hex("#ffffff"),
            font_size="12sp",
        )
        hint.bind(width=lambda instance, value: setattr(instance, "text_size", (value, None)))
        cancel_button = Button(
            text=self._tr("vault_cancel_button"),
            size_hint_y=None,
            height=dp(40),
            background_normal="",
            background_color=get_color_from_hex("#d94b75"),
            color=get_color_from_hex("#ffffff"),
        )
        cancel_button.bind(on_release=lambda *_args: self._cancel_vault_operation())
        content.add_widget(label)
        content.add_widget(bar)
        content.add_widget(hint)
        content.add_widget(cancel_button)

        popup = Popup(
            title=self._tr("vault_import_progress_title"),
            content=content,
            size_hint=(0.9, 0.42),
            auto_dismiss=False,
            title_color=get_color_from_hex("#fff3dc"),
            separator_color=get_color_from_hex("#fff3dc"),
        )
        self._vault_progress_popup = popup
        self._vault_progress_label = label
        self._vault_progress_bar = bar
        self._vault_progress_cancel_button = cancel_button
        popup.bind(on_dismiss=lambda *_args: self._clear_vault_progress_popup())
        popup.open()
        self._update_vault_import_progress(0, max(total_count, 1), self._tr("vault_import_loading"))

    def _update_vault_import_progress(self, completed: int, total: int, message: str) -> None:
        self._extend_vault_session()
        total = max(total, 1)
        completed = max(0, min(completed, total))
        percent = int(round((completed / total) * 100))
        detail = self._tr("vault_progress_detail", current=completed, total=total, percent=percent)
        if self._vault_progress_label is not None:
            self._vault_progress_label.text = f"{message}\n{detail}"
        if self._vault_progress_bar is not None:
            self._vault_progress_bar.max = total
            self._vault_progress_bar.value = completed

    def _close_vault_import_progress(self) -> None:
        self._vault_import_active = False
        self._set_vault_keep_screen_on(False)
        self._vault_operation_cancel_event.clear()
        self._extend_vault_session()
        popup = self._vault_progress_popup
        if popup is not None:
            try:
                popup.dismiss()
            except Exception:
                pass
        self._clear_vault_progress_popup()

    def _clear_vault_progress_popup(self) -> None:
        self._vault_progress_popup = None
        self._vault_progress_label = None
        self._vault_progress_bar = None
        self._vault_progress_cancel_button = None

    def _cancel_vault_operation(self) -> None:
        self._vault_operation_cancel_event.set()
        self._extend_vault_session()
        if self._vault_progress_label is not None:
            self._vault_progress_label.text = self._tr("vault_canceling")
        if self._vault_progress_cancel_button is not None:
            self._vault_progress_cancel_button.disabled = True
            self._vault_progress_cancel_button.text = self._tr("vault_canceling")

    def _raise_if_vault_operation_cancelled(self) -> None:
        if self._vault_operation_cancel_event.is_set():
            raise _VaultOperationCancelled()

    def _finish_vault_operation_cancelled(self, folder: str | None = None) -> None:
        target = self._active_vault_folder if folder is None else self._normalize_vault_folder(folder)
        self._close_vault_import_progress()
        self._set_status(self._tr("vault_cancelled"))
        if self._active_vault_popup is not None:
            self._refresh_vault_popup(target)

    def _read_android_uri_metadata(self, uri_value: str) -> tuple[str, str, int]:
        try:
            from jnius import autoclass

            PythonActivity = autoclass("org.kivy.android.PythonActivity")
            Uri = autoclass("android.net.Uri")
            resolver = PythonActivity.mActivity.getContentResolver()
            return self._query_android_document_metadata(resolver, Uri.parse(uri_value))
        except Exception as exc:
            print(f"[VAULT] metadata preflight failed: {exc}")
            return "", "", -1

    def _read_android_uri_payload(self, uri_value: str) -> tuple[bytes, str, str]:
        from jnius import autoclass

        PythonActivity = autoclass("org.kivy.android.PythonActivity")
        Uri = autoclass("android.net.Uri")
        Intent = autoclass("android.content.Intent")

        activity = PythonActivity.mActivity
        resolver = activity.getContentResolver()
        uri = Uri.parse(uri_value)
        display_name = ""
        mime_type = str(resolver.getType(uri) or "").strip()

        try:
            read_flags = int(Intent.FLAG_GRANT_READ_URI_PERMISSION)
            write_flags = int(getattr(Intent, "FLAG_GRANT_WRITE_URI_PERMISSION", 0))
            persist_flags = read_flags | write_flags | int(getattr(Intent, "FLAG_GRANT_PERSISTABLE_URI_PERMISSION", 0))
            resolver.takePersistableUriPermission(uri, persist_flags)
        except Exception:
            pass

        display_name, metadata_mime_type, _metadata_size = self._query_android_document_metadata(resolver, uri)
        if not mime_type:
            mime_type = metadata_mime_type

        payload = b""
        parcel = None
        try:
            parcel = resolver.openFileDescriptor(uri, "r")
        except Exception as exc:
            print(f"[VAULT] openFileDescriptor failed: {exc}")
        if parcel is not None:
            try:
                fd = parcel.detachFd()
                with os.fdopen(fd, "rb") as source_file:
                    chunks = bytearray()
                    while True:
                        chunk = source_file.read(1024 * 1024)
                        if not chunk:
                            break
                        chunks.extend(chunk)
                    payload = bytes(chunks)
            finally:
                try:
                    parcel.close()
                except Exception:
                    pass

        if not payload:
            try:
                stream = resolver.openInputStream(uri)
            except Exception as exc:
                print(f"[VAULT] openInputStream failed: {exc}")
                stream = None
            if stream is None:
                raise FileNotFoundError("Vault import source is unavailable.")
            try:
                chunks = bytearray()
                while True:
                    chunk = stream.read()
                    if chunk in (-1, None):
                        break
                    if isinstance(chunk, int):
                        chunks.append(chunk)
                    else:
                        chunks.extend(bytes(chunk))
                payload = bytes(chunks)
            finally:
                try:
                    stream.close()
                except Exception:
                    pass

        if not payload:
            raise OSError("Vault import source is empty.")

        if not display_name:
            display_name = str(uri.getLastPathSegment() or "").strip()
        if not display_name:
            display_name = f"imported-{time.time_ns()}"
        if not Path(display_name).suffix:
            guessed_suffix = mimetypes.guess_extension(mime_type, strict=False) or ""
            if guessed_suffix:
                display_name = f"{display_name}{guessed_suffix}"
        if not mime_type:
            mime_type = mimetypes.guess_type(display_name)[0] or "application/octet-stream"
        return payload, display_name, mime_type

    def _import_android_tree_payloads(self, tree_uri_value: str, target_folder: str) -> tuple[int, int, int, int, str]:
        from jnius import autoclass

        PythonActivity = autoclass("org.kivy.android.PythonActivity")
        Uri = autoclass("android.net.Uri")
        Intent = autoclass("android.content.Intent")
        DocumentsContract = autoclass("android.provider.DocumentsContract")
        Document = autoclass("android.provider.DocumentsContract$Document")

        activity = PythonActivity.mActivity
        resolver = activity.getContentResolver()
        tree_uri = Uri.parse(tree_uri_value)

        try:
            flags = (
                int(Intent.FLAG_GRANT_READ_URI_PERMISSION)
                | int(getattr(Intent, "FLAG_GRANT_WRITE_URI_PERMISSION", 0))
                | int(getattr(Intent, "FLAG_GRANT_PERSISTABLE_URI_PERMISSION", 0))
                | int(getattr(Intent, "FLAG_GRANT_PREFIX_URI_PERMISSION", 0))
            )
            resolver.takePersistableUriPermission(tree_uri, flags)
        except Exception as exc:
            print(f"[VAULT] tree permission grant failed: {exc}")

        root_document_id = str(DocumentsContract.getTreeDocumentId(tree_uri) or "")
        root_uri = DocumentsContract.buildDocumentUriUsingTree(tree_uri, root_document_id)
        root_name, _root_mime, _root_size = self._query_android_document_metadata(resolver, root_uri)
        root_folder_name = self._sanitize_filename(root_name, "Folder")
        root_folder = self._ensure_vault_folder(self._join_vault_folder(target_folder, root_folder_name))
        imported_count = 0
        duplicate_count = 0
        failed_count = 0
        retained_count = 0
        file_entries: list[tuple[str, str, str, str]] = []

        def collect_children(document_id: str, current_folder: str) -> None:
            nonlocal failed_count
            self._raise_if_vault_operation_cancelled()
            if len(file_entries) >= MAX_VAULT_TREE_IMPORT_ITEMS:
                return

            children_uri = DocumentsContract.buildChildDocumentsUriUsingTree(tree_uri, document_id)
            cursor = None
            try:
                cursor = resolver.query(children_uri, None, None, None, None)
            except Exception as exc:
                print(f"[VAULT] tree query failed: {exc}")
                failed_count += 1
                return

            if cursor is None:
                return

            try:
                document_id_index = cursor.getColumnIndex(Document.COLUMN_DOCUMENT_ID)
                name_index = cursor.getColumnIndex(Document.COLUMN_DISPLAY_NAME)
                mime_index = cursor.getColumnIndex(Document.COLUMN_MIME_TYPE)
                while cursor.moveToNext():
                    if len(file_entries) >= MAX_VAULT_TREE_IMPORT_ITEMS:
                        break
                    child_document_id = str(cursor.getString(document_id_index) or "") if document_id_index >= 0 else ""
                    child_name = str(cursor.getString(name_index) or "") if name_index >= 0 else ""
                    child_mime = str(cursor.getString(mime_index) or "") if mime_index >= 0 else ""
                    if not child_document_id:
                        continue
                    if child_mime == str(Document.MIME_TYPE_DIR):
                        child_folder = self._ensure_vault_folder(self._join_vault_folder(current_folder, child_name or "Folder"))
                        collect_children(child_document_id, child_folder)
                        continue

                    file_entries.append((child_document_id, current_folder, child_name, child_mime))
            finally:
                cursor.close()

        collect_children(root_document_id, root_folder)
        total_count = max(len(file_entries), 1)
        Clock.schedule_once(
            lambda _dt, total=total_count: self._update_vault_import_progress(
                0,
                total,
                self._tr("vault_import_found_files", count=len(file_entries)),
            )
        )

        for index, (child_document_id, current_folder, child_name, child_mime) in enumerate(file_entries, start=1):
            self._raise_if_vault_operation_cancelled()
            child_uri = DocumentsContract.buildDocumentUriUsingTree(tree_uri, child_document_id)
            child_uri_value = self._android_uri_to_string(child_uri)
            try:
                Clock.schedule_once(
                    lambda _dt, current=index, total=total_count: self._update_vault_import_progress(
                        current - 1,
                        total,
                        self._tr("vault_import_progress_reading", current=current, total=total),
                    )
                )
                metadata_name, metadata_mime, metadata_size = self._query_android_document_metadata(resolver, child_uri)
                duplicate_name = metadata_name or child_name
                if duplicate_name and metadata_size >= 0:
                    duplicate_item = self._find_duplicate_vault_item(duplicate_name, metadata_size)
                    if duplicate_item is not None:
                        duplicate_count += 1
                        source_removed = self._delete_android_uri_source(child_uri_value)
                        retained_count += 0 if source_removed else 1
                        Clock.schedule_once(
                            lambda _dt, done=index, total=total_count, name=duplicate_name: self._update_vault_import_progress(
                                done,
                                total,
                                self._tr("vault_import_progress_duplicate", current=done, total=total, title=name),
                            )
                        )
                        continue
                vault_item = self._store_android_uri_in_vault(
                    child_uri_value,
                    vault_folder=current_folder,
                    save_index=False,
                    fallback_name=child_name,
                    fallback_mime=metadata_mime or child_mime,
                    progress=lambda bytes_done, current=index, total=total_count, size=metadata_size: Clock.schedule_once(
                        lambda _dt: self._update_vault_import_progress(
                            current - 1,
                            total,
                            self._tr(
                                "vault_import_progress_reading_bytes",
                                current=current,
                                total=total,
                                percent=int(round((bytes_done / max(size, 1)) * 100)) if size > 0 else 0,
                                size=format_size(bytes_done),
                            ),
                        )
                    ),
                )
                original_name = str(vault_item.get("original_name", child_name or "file"))
                duplicate_item = self._find_duplicate_vault_item(
                    original_name,
                    int(vault_item.get("filesize_bytes", 0) or 0),
                    exclude_id=str(vault_item.get("id", "")),
                )
                if duplicate_item is not None:
                    self._remove_vault_item(vault_item)
                    duplicate_count += 1
                    source_removed = self._delete_android_uri_source(child_uri_value)
                    retained_count += 0 if source_removed else 1
                    Clock.schedule_once(
                        lambda _dt, done=index, total=total_count, name=original_name: self._update_vault_import_progress(
                            done,
                            total,
                            self._tr("vault_import_progress_duplicate", current=done, total=total, title=name),
                        )
                    )
                    continue
                if vault_item_succeeded(vault_item):
                    imported_count += 1
                    source_removed = self._delete_android_uri_source(child_uri_value)
                    retained_count += 0 if source_removed else 1
                    Clock.schedule_once(
                        lambda _dt, done=index, total=total_count, name=original_name: self._update_vault_import_progress(
                            done,
                            total,
                            self._tr("vault_import_progress_saved", current=done, total=total, title=name),
                        )
                    )
                else:
                    failed_count += 1
            except _VaultOperationCancelled:
                if imported_count > 0:
                    self._save_vault_index()
                raise
            except Exception as exc:  # noqa: BLE001
                print(f"[VAULT] tree file import failed: {exc}")
                failed_count += 1
                Clock.schedule_once(
                    lambda _dt, done=index, failed=failed_count, total=total_count: self._update_vault_import_progress(
                        done,
                        total,
                        self._tr("vault_import_progress_failed", current=done, total=total, failed=failed),
                    )
                )

        if imported_count > 0:
            self._save_vault_index()
        if imported_count <= 0 and duplicate_count <= 0:
            raise OSError("Vault import source is unavailable.")
        return imported_count, duplicate_count, failed_count, retained_count, root_folder

    @staticmethod
    def _query_android_document_metadata(resolver: object, uri: object) -> tuple[str, str, int]:
        try:
            from jnius import autoclass

            OpenableColumns = autoclass("android.provider.OpenableColumns")
            Document = autoclass("android.provider.DocumentsContract$Document")
        except Exception:
            return "", "", -1

        cursor = None
        try:
            cursor = resolver.query(uri, None, None, None, None)
            if cursor is None or not cursor.moveToFirst():
                return "", "", -1
            name = ""
            mime = ""
            size = -1
            name_index = cursor.getColumnIndex(OpenableColumns.DISPLAY_NAME)
            if name_index < 0:
                name_index = cursor.getColumnIndex(Document.COLUMN_DISPLAY_NAME)
            mime_index = cursor.getColumnIndex(Document.COLUMN_MIME_TYPE)
            size_index = cursor.getColumnIndex(OpenableColumns.SIZE)
            if size_index < 0:
                size_index = cursor.getColumnIndex(Document.COLUMN_SIZE)
            if name_index >= 0:
                name = str(cursor.getString(name_index) or "").strip()
            if mime_index >= 0:
                mime = str(cursor.getString(mime_index) or "").strip()
            if size_index >= 0 and not cursor.isNull(size_index):
                try:
                    size = int(cursor.getLong(size_index))
                except Exception:
                    size = -1
            return name, mime, size
        except Exception as exc:
            print(f"[VAULT] metadata query failed: {exc}")
            return "", "", -1
        finally:
            if cursor is not None:
                cursor.close()

    def _delete_android_uri_source(self, uri_value: str) -> bool:
        from jnius import autoclass

        PythonActivity = autoclass("org.kivy.android.PythonActivity")
        Uri = autoclass("android.net.Uri")
        Intent = autoclass("android.content.Intent")
        DocumentsContract = autoclass("android.provider.DocumentsContract")

        activity = PythonActivity.mActivity
        resolver = activity.getContentResolver()
        uri = Uri.parse(uri_value)

        try:
            write_flags = int(getattr(Intent, "FLAG_GRANT_WRITE_URI_PERMISSION", 0))
            persist_flags = write_flags | int(getattr(Intent, "FLAG_GRANT_PERSISTABLE_URI_PERMISSION", 0))
            if persist_flags:
                resolver.takePersistableUriPermission(uri, persist_flags)
        except Exception as exc:
            print(f"[VAULT] write permission grant failed: {exc}")

        try:
            if bool(DocumentsContract.isDocumentUri(activity, uri)):
                if bool(DocumentsContract.deleteDocument(resolver, uri)):
                    print("[VAULT] source document deleted after import")
                    return True
        except Exception as exc:
            print(f"[VAULT] deleteDocument failed: {exc}")

        try:
            deleted_rows = int(resolver.delete(uri, None, None))
            if deleted_rows > 0:
                print(f"[VAULT] source content deleted after import rows={deleted_rows}")
                return True
        except Exception as exc:
            print(f"[VAULT] resolver.delete failed: {exc}")

        print("[VAULT] source original retained after import")
        return False

    def _request_delete_original_confirmation(self, uri_value: str, vault_item: dict) -> bool:
        try:
            from android.activity import bind, unbind
            from jnius import autoclass

            PythonActivity = autoclass("org.kivy.android.PythonActivity")
            Uri = autoclass("android.net.Uri")
            MediaStore = autoclass("android.provider.MediaStore")
            BuildVersion = autoclass("android.os.Build$VERSION")
            ArrayList = autoclass("java.util.ArrayList")
            Activity = autoclass("android.app.Activity")

            if int(BuildVersion.SDK_INT) < 30:
                return False

            resolver = PythonActivity.mActivity.getContentResolver()
            uri = Uri.parse(uri_value)
            uris = ArrayList()
            uris.add(uri)
            delete_request = MediaStore.createDeleteRequest(resolver, uris)
            intent_sender = delete_request.getIntentSender()
            request_code = 9143
            self._pending_vault_delete_item = dict(vault_item)

            def on_activity_result(result_request_code: int, result_code: int, _intent: object) -> None:
                if result_request_code != request_code:
                    return
                try:
                    unbind(on_activity_result=on_activity_result)
                except Exception:
                    pass

                pending_item = self._pending_vault_delete_item or dict(vault_item)
                self._pending_vault_delete_item = None
                success_code = int(getattr(Activity, "RESULT_OK", -1))
                if int(result_code) == success_code:
                    Clock.schedule_once(lambda _dt, item=pending_item: self._refresh_vault_popup(str(item.get("vault_folder", ""))))
                    return
                Clock.schedule_once(
                    lambda _dt, item=pending_item: (
                        self._refresh_vault_popup(str(item.get("vault_folder", ""))),
                        self._show_popup(
                            self._tr("vault_title"),
                            self._tr("vault_import_original_retained", title=item.get("title", "file")),
                        ),
                    )
                )

            bind(on_activity_result=on_activity_result)
            PythonActivity.mActivity.startIntentSenderForResult(intent_sender, request_code, None, 0, 0, 0)
            return True
        except Exception as exc:
            print(f"[VAULT] delete confirmation request failed: {exc}")
            self._pending_vault_delete_item = None
            return False

    def _friendly_vault_error_message(self, exc: Exception) -> str:
        message = str(exc).strip()
        if not message:
            return self._tr("vault_import_failed")
        lowered = message.lower()
        if "permission" in lowered or "unavailable" in lowered or "empty" in lowered:
            return self._tr("vault_import_failed")
        return message

    def _store_android_uri_in_vault(
        self,
        uri_value: str,
        *,
        vault_folder: str = "",
        save_index: bool = True,
        progress=None,
        fallback_name: str = "",
        fallback_mime: str = "",
    ) -> dict:
        from jnius import autoclass

        PythonActivity = autoclass("org.kivy.android.PythonActivity")
        Uri = autoclass("android.net.Uri")
        Intent = autoclass("android.content.Intent")

        activity = PythonActivity.mActivity
        resolver = activity.getContentResolver()
        uri = Uri.parse(uri_value)

        try:
            read_flags = int(Intent.FLAG_GRANT_READ_URI_PERMISSION)
            write_flags = int(getattr(Intent, "FLAG_GRANT_WRITE_URI_PERMISSION", 0))
            persist_flags = read_flags | write_flags | int(getattr(Intent, "FLAG_GRANT_PERSISTABLE_URI_PERMISSION", 0))
            resolver.takePersistableUriPermission(uri, persist_flags)
        except Exception:
            pass

        original_name, mime_type, metadata_size = self._query_android_document_metadata(resolver, uri)
        if not original_name and fallback_name:
            original_name = fallback_name
        if not mime_type and fallback_mime:
            mime_type = fallback_mime
        if not mime_type:
            mime_type = str(resolver.getType(uri) or "").strip()
        if not original_name:
            original_name = str(uri.getLastPathSegment() or "").strip()
        if not original_name:
            original_name = f"imported-{time.time_ns()}"
        if not Path(original_name).suffix:
            guessed_suffix = mimetypes.guess_extension(mime_type, strict=False) or ""
            if guessed_suffix:
                original_name = f"{original_name}{guessed_suffix}"
        if not mime_type:
            mime_type = mimetypes.guess_type(original_name)[0] or "application/octet-stream"

        vault_folder = self._ensure_vault_folder(vault_folder)
        timestamp = str(time.time_ns())
        suffix = Path(original_name).suffix or ".bin"
        stored_name = f"{timestamp}{suffix}.dvlt3"
        stored_path = self._vault_items_dir / stored_name
        written_size = 0

        parcel = None
        try:
            parcel = resolver.openFileDescriptor(uri, "r")
        except Exception as exc:
            print(f"[VAULT] stream openFileDescriptor failed: {exc}")

        if parcel is not None:
            try:
                fd = parcel.detachFd()
                with os.fdopen(fd, "rb") as source_file:
                    def checked_progress(bytes_done: int) -> None:
                        self._raise_if_vault_operation_cancelled()
                        if progress is not None:
                            progress(bytes_done)

                    try:
                        written_size = encrypt_stream_to_vault_file_v3(
                            source_file,
                            stored_path,
                            VAULT_TRIGGER_CODE,
                            chunk_size=VAULT_V2_CHUNK_SIZE,
                            progress=checked_progress,
                        )
                    except Exception:
                        try:
                            stored_path.unlink()
                        except OSError:
                            pass
                        raise
            finally:
                try:
                    parcel.close()
                except Exception:
                    pass
        else:
            self._raise_if_vault_operation_cancelled()
            payload, original_name, mime_type = self._read_android_uri_payload(uri_value)
            self._raise_if_vault_operation_cancelled()
            written_size = len(payload)
            written_size = encrypt_stream_to_vault_file_v3(
                BytesIO(payload),
                stored_path,
                VAULT_TRIGGER_CODE,
                chunk_size=VAULT_V2_CHUNK_SIZE,
            )

        if written_size <= 0:
            try:
                stored_path.unlink()
            except OSError:
                pass
            raise OSError("Vault import source is empty.")

        vault_item = {
            "id": timestamp,
            "title": Path(original_name).stem or original_name,
            "ext": suffix.lstrip(".") or "bin",
            "original_name": original_name,
            "stored_name": stored_name,
            "path": str(stored_path),
            "mime": mime_type or "application/octet-stream",
            "platform": "",
            "selected_format": "imported",
            "vault_folder": vault_folder,
            "filesize": format_size(written_size if written_size > 0 else metadata_size),
            "filesize_bytes": written_size if written_size > 0 else max(metadata_size, 0),
            "vault_format": "v3",
        }
        self._vault_index.append(vault_item)
        self._vault_index = self._vault_index[-MAX_HISTORY:]
        if save_index:
            self._save_vault_index()
        return vault_item

    def _store_bytes_in_vault(
        self,
        payload: bytes,
        *,
        original_name: str,
        mime: str,
        platform: str,
        selected_format: str,
        vault_folder: str = "",
        save_index: bool = True,
    ) -> dict:
        vault_folder = self._ensure_vault_folder(vault_folder)
        timestamp = str(time.time_ns())
        suffix = Path(original_name).suffix or ".bin"
        stored_name = f"{timestamp}{suffix}.dvlt3"
        stored_path = self._vault_items_dir / stored_name
        encrypt_stream_to_vault_file_v3(BytesIO(payload), stored_path, VAULT_TRIGGER_CODE, chunk_size=VAULT_V2_CHUNK_SIZE)

        title = Path(original_name).stem or original_name
        vault_item = {
            "id": timestamp,
            "title": title,
            "ext": suffix.lstrip(".") or "bin",
            "original_name": original_name,
            "stored_name": stored_name,
            "path": str(stored_path),
            "mime": mime or "application/octet-stream",
            "platform": platform,
            "selected_format": selected_format,
            "vault_folder": vault_folder,
            "filesize": format_size(len(payload)),
            "filesize_bytes": len(payload),
            "vault_format": "v3",
        }
        self._vault_index.append(vault_item)
        self._vault_index = self._vault_index[-MAX_HISTORY:]
        if save_index:
            self._save_vault_index()
        return vault_item

    @staticmethod
    def _duplicate_vault_name(value: object) -> str:
        return Path(str(value or "").strip()).name.casefold()

    def _vault_item_matches_import(self, vault_item: dict, original_name: str, payload_size: int) -> bool:
        expected_name = self._duplicate_vault_name(original_name)
        if not expected_name:
            return False
        item_name = self._duplicate_vault_name(vault_item.get("original_name", ""))
        if not item_name:
            item_name = self._duplicate_vault_name(self._vault_item_display_name(vault_item))
        if item_name != expected_name:
            return False
        try:
            item_size = int(vault_item.get("filesize_bytes", 0))
        except (TypeError, ValueError):
            item_size = 0
        if item_size > 0:
            return item_size == payload_size
        return str(vault_item.get("filesize", "")).strip() == format_size(payload_size)

    def _find_duplicate_vault_item(self, original_name: str, payload_size: int, *, exclude_id: str = "") -> dict | None:
        for item in reversed(self._vault_index):
            if exclude_id and str(item.get("id", "")) == exclude_id:
                continue
            if not vault_item_succeeded(item):
                continue
            if self._vault_item_matches_import(item, original_name, payload_size):
                return item
        return None

    def _materialize_vault_item(self, vault_item: dict, *, progress=None, verify_progress=None) -> Path:
        self._raise_if_vault_operation_cancelled()
        stored_path = Path(str(vault_item.get("path", "")))
        if not stored_path.exists():
            raise FileNotFoundError("Vault item is unavailable.")
        extension = str(vault_item.get("ext", "bin")).strip(".") or "bin"
        display_name = self._vault_item_display_name(vault_item)
        preview_path = self._vault_preview_dir / f"{vault_item.get('id', time.time_ns())}_{display_name}"
        if not preview_path.suffix:
            preview_path = preview_path.with_suffix(f".{extension}")
        temp_path = preview_path.with_name(f"{preview_path.name}.tmp")

        last_error: ValueError | None = None
        for secret in VAULT_ENCRYPTION_SECRETS:
            try:
                def checked_progress(bytes_done: int) -> None:
                    self._raise_if_vault_operation_cancelled()
                    if progress is not None:
                        progress(bytes_done)

                def checked_verify_progress(bytes_done: int) -> None:
                    self._raise_if_vault_operation_cancelled()
                    if verify_progress is not None:
                        verify_progress(bytes_done)

                with temp_path.open("wb") as output_file:
                    if self._vault_item_is_v2(vault_item):
                        decrypt_chunked_vault_file_to_stream(
                            stored_path,
                            secret,
                            output_file,
                            progress=checked_progress,
                        )
                    else:
                        decrypt_vault_file_to_stream(
                            stored_path,
                            secret,
                            output_file,
                            progress=checked_progress,
                            verify_progress=checked_verify_progress,
                        )
                temp_path.replace(preview_path)
                return preview_path
            except ValueError as exc:
                last_error = exc
                try:
                    temp_path.unlink()
                except OSError:
                    pass
                continue
            except Exception:
                try:
                    temp_path.unlink()
                except OSError:
                    pass
                raise

        raise last_error or ValueError("Vault item could not be decrypted.")

    def _cached_vault_media_path(self, vault_item: dict) -> Path:
        extension = str(vault_item.get("ext", "bin")).strip(".") or "bin"
        return self._vault_preview_dir / f"cache_{vault_item.get('id', time.time_ns())}.{extension}"

    def _ensure_cached_vault_media(self, vault_item: dict) -> Path:
        cached_path = self._cached_vault_media_path(vault_item)
        if cached_path.exists():
            return cached_path
        stored_path = Path(str(vault_item.get("path", "")))
        if not stored_path.exists():
            raise FileNotFoundError("Vault item is unavailable.")
        temp_path = cached_path.with_name(f"{cached_path.name}.tmp")
        last_error: ValueError | None = None
        for secret in VAULT_ENCRYPTION_SECRETS:
            try:
                with temp_path.open("wb") as output_file:
                    if self._vault_item_is_v2(vault_item):
                        decrypt_chunked_vault_file_to_stream(stored_path, secret, output_file)
                    else:
                        decrypt_vault_file_to_stream(stored_path, secret, output_file)
                temp_path.replace(cached_path)
                return cached_path
            except ValueError as exc:
                last_error = exc
                try:
                    temp_path.unlink()
                except OSError:
                    pass
                continue
        raise last_error or ValueError("Vault item could not be decrypted.")

    def _cached_vault_image_thumbnail_path(self, vault_item: dict) -> Path:
        return self._vault_thumbs_dir / f"{vault_item.get('id', time.time_ns())}_image.jpg"

    def _ensure_vault_image_thumbnail(self, vault_item: dict) -> Path | None:
        thumbnail_path = self._cached_vault_image_thumbnail_path(vault_item)
        if thumbnail_path.exists():
            return thumbnail_path

        source_path = self._ensure_cached_vault_media(vault_item)
        try:
            from jnius import autoclass

            BitmapFactory = autoclass("android.graphics.BitmapFactory")
            BitmapFactoryOptions = autoclass("android.graphics.BitmapFactory$Options")
            CompressFormat = autoclass("android.graphics.Bitmap$CompressFormat")
            FileOutputStream = autoclass("java.io.FileOutputStream")

            bounds = BitmapFactoryOptions()
            bounds.inJustDecodeBounds = True
            BitmapFactory.decodeFile(str(source_path), bounds)

            sample_size = 1
            max_preview_px = 512
            while (bounds.outWidth // sample_size) > max_preview_px or (bounds.outHeight // sample_size) > max_preview_px:
                sample_size *= 2

            options = BitmapFactoryOptions()
            options.inSampleSize = max(sample_size, 1)
            bitmap = BitmapFactory.decodeFile(str(source_path), options)
            if bitmap is None:
                return None

            stream = FileOutputStream(str(thumbnail_path))
            try:
                bitmap.compress(CompressFormat.JPEG, 82, stream)
                stream.flush()
            finally:
                stream.close()
                bitmap.recycle()
            return thumbnail_path
        except Exception as exc:
            print(f"[VAULT] image thumbnail failed: {exc}")
            try:
                if thumbnail_path.exists():
                    thumbnail_path.unlink()
            except OSError:
                pass
            return None
        finally:
            if source_path != thumbnail_path:
                self._delete_preview_file(source_path)

    def _cached_vault_video_thumbnail_path(self, vault_item: dict) -> Path:
        return self._vault_thumbs_dir / f"{vault_item.get('id', time.time_ns())}_video.jpg"

    def _cached_vault_partial_video_path(self, vault_item: dict) -> Path:
        extension = str(vault_item.get("ext", "mp4")).strip(".") or "mp4"
        return self._vault_preview_dir / f"cache_{vault_item.get('id', time.time_ns())}_partial.{extension}"

    def _ensure_partial_vault_video_cache(self, vault_item: dict) -> Path | None:
        partial_path = self._cached_vault_partial_video_path(vault_item)
        if partial_path.exists() and partial_path.stat().st_size > 0:
            return partial_path

        stored_path = Path(str(vault_item.get("path", "")))
        if not stored_path.exists():
            return None

        last_error: Exception | None = None
        for secret in VAULT_ENCRYPTION_SECRETS:
            try:
                if self._vault_item_is_v2(vault_item):
                    with open_vault_range_reader(stored_path, secret, cache_chunks=2) as reader:
                        payload = reader.read_range(0, VAULT_VIDEO_THUMBNAIL_PREFIX_BYTES)
                else:
                    payload = decrypt_vault_file_prefix_unverified(
                        stored_path,
                        secret,
                        VAULT_VIDEO_THUMBNAIL_PREFIX_BYTES,
                    )
            except Exception as exc:  # noqa: BLE001
                last_error = exc
                continue
            if not payload:
                continue
            partial_path.write_bytes(payload)
            return partial_path

        if last_error is not None:
            print(f"[VAULT] partial video decrypt failed: {last_error}")
        return None

    def _write_vault_video_thumbnail_from_source(self, source_path: Path, thumbnail_path: Path) -> bool:
        from jnius import autoclass

        MediaMetadataRetriever = autoclass("android.media.MediaMetadataRetriever")
        CompressFormat = autoclass("android.graphics.Bitmap$CompressFormat")
        FileOutputStream = autoclass("java.io.FileOutputStream")

        retriever = MediaMetadataRetriever()
        bitmap = None
        try:
            retriever.setDataSource(str(source_path))
            bitmap = retriever.getFrameAtTime(0)
            if bitmap is None:
                return False

            stream = FileOutputStream(str(thumbnail_path))
            try:
                bitmap.compress(CompressFormat.JPEG, 82, stream)
                stream.flush()
            finally:
                stream.close()
            return True
        finally:
            if bitmap is not None:
                bitmap.recycle()
            retriever.release()

    def _write_vault_video_thumbnail_from_native_provider(self, vault_item: dict, thumbnail_path: Path) -> bool:
        if not self._vault_item_is_v3(vault_item):
            return False
        stored_path = Path(str(vault_item.get("path", "")))
        if not stored_path.exists():
            return False

        uri_value = ""
        retriever = None
        bitmap = None
        try:
            from jnius import autoclass

            BuildVersion = autoclass("android.os.Build$VERSION")
            if int(BuildVersion.SDK_INT) < VAULT_NATIVE_PROVIDER_MIN_API:
                return False

            PythonActivity = autoclass("org.kivy.android.PythonActivity")
            Uri = autoclass("android.net.Uri")
            MediaMetadataRetriever = autoclass("android.media.MediaMetadataRetriever")
            CompressFormat = autoclass("android.graphics.Bitmap$CompressFormat")
            FileOutputStream = autoclass("java.io.FileOutputStream")
            VaultProvider = autoclass("org.narumero.downloadvisualalt.vault.VaultContentProvider")

            uri_value = str(
                VaultProvider.register(
                    str(stored_path),
                    VAULT_TRIGGER_CODE,
                    str(vault_item.get("mime", "")).strip() or "video/mp4",
                    self._vault_item_display_name(vault_item),
                    5 * 60 * 1000,
                )
            )
            self._vault_last_native_provider_benchmark = str(VaultProvider.getLastBenchmark() or "")
            retriever = MediaMetadataRetriever()
            retriever.setDataSource(PythonActivity.mActivity, Uri.parse(uri_value))
            bitmap = retriever.getFrameAtTime(0)
            if bitmap is None:
                return False

            stream = FileOutputStream(str(thumbnail_path))
            try:
                bitmap.compress(CompressFormat.JPEG, 82, stream)
                stream.flush()
            finally:
                stream.close()
            return True
        except Exception as exc:  # noqa: BLE001
            print(f"[VAULT] native provider video thumbnail failed: {exc}")
            try:
                if thumbnail_path.exists():
                    thumbnail_path.unlink()
            except OSError:
                pass
            return False
        finally:
            if bitmap is not None:
                try:
                    bitmap.recycle()
                except Exception:
                    pass
            if retriever is not None:
                try:
                    retriever.release()
                except Exception:
                    pass
            if uri_value:
                try:
                    VaultProvider = autoclass("org.narumero.downloadvisualalt.vault.VaultContentProvider")
                    VaultProvider.revoke(uri_value)
                except Exception:
                    pass

    def _ensure_vault_video_thumbnail(self, vault_item: dict, *, allow_full_fallback: bool = False) -> Path | None:
        thumbnail_path = self._cached_vault_video_thumbnail_path(vault_item)
        if thumbnail_path.exists():
            return thumbnail_path

        if self._write_vault_video_thumbnail_from_native_provider(vault_item, thumbnail_path):
            return thumbnail_path

        source_path = self._ensure_partial_vault_video_cache(vault_item)
        used_partial = source_path is not None
        try:
            if source_path is not None and self._write_vault_video_thumbnail_from_source(source_path, thumbnail_path):
                return thumbnail_path

            if used_partial:
                print("[VAULT] partial video thumbnail failed; skipping full video decrypt for thumbnail")
            if allow_full_fallback and self._vault_item_plaintext_size(vault_item) <= VAULT_VIDEO_THUMBNAIL_FULL_FALLBACK_MAX_BYTES:
                materialized_path = None
                try:
                    materialized_path = self._materialize_vault_item(vault_item)
                    if self._write_vault_video_thumbnail_from_source(materialized_path, thumbnail_path):
                        return thumbnail_path
                finally:
                    if materialized_path is not None:
                        self._delete_preview_file(materialized_path)
            return None
        except Exception as exc:
            print(f"[VAULT] video thumbnail failed: {exc}")
            try:
                if thumbnail_path.exists():
                    thumbnail_path.unlink()
            except OSError:
                pass
            return None
        finally:
            if source_path is not None and source_path != thumbnail_path:
                self._delete_preview_file(source_path)

    def _build_vault_gallery_preview(self, vault_item: dict, on_tap=None) -> FloatLayout:
        media_kind = self._vault_item_media_kind(vault_item)

        preview = FloatLayout(size_hint_y=None, height=dp(118))
        self._paint_rounded_background(preview, "#eef2ff", radius=16)

        label_text = "IMAGE" if media_kind == "image" else "AUDIO" if media_kind == "audio" else "VIDEO" if media_kind == "video" else "FILE"
        placeholder = Label(
            text=label_text,
            halign="center",
            valign="middle",
            bold=True,
            color=get_color_from_hex("#2a3d78"),
            size_hint=(1, 1),
            pos_hint={"x": 0, "y": 0},
        )
        placeholder.bind(size=lambda instance, value: setattr(instance, "text_size", value))
        preview.add_widget(placeholder)
        preview._thumbnail_placeholder = placeholder  # type: ignore[attr-defined]
        preview._thumbnail_loaded = False  # type: ignore[attr-defined]

        preview_source = self._existing_vault_gallery_thumbnail_source(vault_item, media_kind)
        if preview_source:
            preview.remove_widget(placeholder)
            self._add_vault_preview_image(preview, preview_source)
            preview._thumbnail_loaded = True  # type: ignore[attr-defined]
        elif media_kind in {"image", "video"}:
            Clock.schedule_once(
                lambda _dt, item=dict(vault_item), target=preview: self._queue_vault_gallery_thumbnail(item, target),
                0.15,
            )

        open_button = Button(
            text="",
            size_hint=(1, 1),
            pos_hint={"x": 0, "y": 0},
            background_normal="",
            background_down="",
            background_color=(0, 0, 0, 0),
            border=(0, 0, 0, 0),
            opacity=0,
        )
        tap_handler = on_tap if on_tap is not None else self._open_vault_item
        open_button.bind(on_release=lambda *_args, vault_item=vault_item: tap_handler(vault_item))
        preview._open_overlay = open_button  # type: ignore[attr-defined]
        preview.add_widget(open_button)
        return preview

    def _existing_vault_gallery_thumbnail_source(self, vault_item: dict, media_kind: str) -> str:
        thumbnail_path: Path | None = None
        if media_kind == "image":
            thumbnail_path = self._cached_vault_image_thumbnail_path(vault_item)
        elif media_kind == "video":
            thumbnail_path = self._cached_vault_video_thumbnail_path(vault_item)
        if thumbnail_path is not None and thumbnail_path.exists():
            return str(thumbnail_path)
        return ""

    @staticmethod
    def _add_vault_preview_image(preview: FloatLayout, preview_source: str) -> None:
        overlay = getattr(preview, "_open_overlay", None)
        if overlay is not None and getattr(overlay, "parent", None) is preview:
            preview.remove_widget(overlay)
        image = Image(
            source=preview_source,
            allow_stretch=True,
            keep_ratio=True,
            size_hint=(1, 1),
            pos_hint={"x": 0, "y": 0},
        )
        preview.add_widget(image)
        if overlay is not None:
            preview.add_widget(overlay)

    @staticmethod
    def _vault_thumbnail_key(vault_item: dict) -> str:
        return str(vault_item.get("id") or vault_item.get("path") or vault_item.get("stored_name") or time.time_ns())

    def _queue_vault_gallery_thumbnail(self, vault_item: dict, preview: FloatLayout) -> None:
        if self._active_vault_popup is None or preview.parent is None:
            return
        key = self._vault_thumbnail_key(vault_item)
        with self._vault_thumbnail_lock:
            targets = self._vault_thumbnail_targets.setdefault(key, [])
            targets.append(preview)
            if len(targets) == 1:
                queued_item = dict(vault_item)
                queued_item["_thumb_generation"] = self._vault_thumbnail_generation
                self._vault_thumbnail_queue.append(queued_item)
            if self._vault_thumbnail_worker_active:
                return
            self._vault_thumbnail_worker_active = True
        threading.Thread(target=self._vault_thumbnail_worker, daemon=True).start()

    def _vault_thumbnail_worker(self) -> None:
        while True:
            with self._vault_thumbnail_lock:
                if not self._vault_thumbnail_queue:
                    self._vault_thumbnail_worker_active = False
                    return
                vault_item = self._vault_thumbnail_queue.pop(0)

            generation = int(vault_item.pop("_thumb_generation", self._vault_thumbnail_generation))
            key = self._vault_thumbnail_key(vault_item)
            if generation != self._vault_thumbnail_generation:
                continue
            preview_source = self._create_vault_gallery_thumbnail_source(vault_item)
            if generation != self._vault_thumbnail_generation:
                continue
            with self._vault_thumbnail_lock:
                targets = self._vault_thumbnail_targets.pop(key, [])

            Clock.schedule_once(
                lambda _dt, source=preview_source, current_targets=targets: self._apply_vault_gallery_thumbnail(
                    source,
                    current_targets,
                )
            )

    def _create_vault_gallery_thumbnail_source(self, vault_item: dict) -> str:
        try:
            media_kind = self._vault_item_media_kind(vault_item)
            thumbnail_path: Path | None = None
            if media_kind == "image":
                thumbnail_path = self._ensure_vault_image_thumbnail(vault_item)
            elif media_kind == "video":
                thumbnail_path = self._ensure_vault_video_thumbnail(vault_item)
            if thumbnail_path is not None and thumbnail_path.exists():
                return str(thumbnail_path)
        except Exception as exc:  # noqa: BLE001
            print(f"[VAULT] thumbnail worker failed: {exc}")
        return ""

    def _apply_vault_gallery_thumbnail(self, preview_source: str, targets: list[FloatLayout]) -> None:
        if not preview_source:
            return
        for preview in targets:
            if preview.parent is None or getattr(preview, "_thumbnail_loaded", False):
                continue
            placeholder = getattr(preview, "_thumbnail_placeholder", None)
            if placeholder is not None and getattr(placeholder, "parent", None) is preview:
                preview.remove_widget(placeholder)
            self._add_vault_preview_image(preview, preview_source)
            preview._thumbnail_loaded = True  # type: ignore[attr-defined]

    @staticmethod
    def _vault_item_media_kind(vault_item: dict) -> str:
        mime_type = str(vault_item.get("mime", "")).lower()
        extension = str(vault_item.get("ext", "")).lower()
        if mime_type.startswith("image/") or extension in {"jpg", "jpeg", "png", "gif", "webp", "bmp"}:
            return "image"
        if mime_type.startswith("video/") or extension in {"mp4", "webm", "mkv", "mov", "m4v"}:
            return "video"
        if mime_type.startswith("audio/") or extension in {"mp3", "m4a", "aac", "wav", "flac", "ogg", "opus", "oga"}:
            return "audio"
        return "file"

    def _open_vault_item(self, vault_item: dict) -> None:
        media_kind = self._vault_item_media_kind(vault_item)
        if media_kind == "video":
            # Tap a video to play it straight away (no intermediate
            # Open/Export/Close popup). Export/Delete live in Select mode.
            self._open_vault_video_external(vault_item, None)
            return
        self._show_vault_import_progress(100, folder=self._active_vault_folder)
        self._update_vault_import_progress(0, 100, self._tr("vault_open_progress_preparing"))
        threading.Thread(target=self._materialize_vault_item_for_preview, args=(dict(vault_item), media_kind), daemon=True).start()

    def _materialize_vault_item_for_preview(self, vault_item: dict, media_kind: str) -> None:
        total_bytes = int(vault_item.get("filesize_bytes", 0) or 0)
        last_emit_at = 0.0

        def emit_progress(message_key: str, bytes_done: int) -> None:
            nonlocal last_emit_at
            now = time.monotonic()
            percent = int(round((bytes_done / max(total_bytes, 1)) * 100)) if total_bytes > 0 else 0
            percent = max(0, min(percent, 100))
            if now - last_emit_at < 0.35 and percent < 100:
                return
            last_emit_at = now
            Clock.schedule_once(
                lambda _dt, key=message_key, pct=percent, done=bytes_done: self._update_vault_import_progress(
                    pct,
                    100,
                    self._tr(key, size=format_size(done), percent=pct),
                )
            )

        def verify_progress(bytes_done: int) -> None:
            emit_progress("vault_open_progress_verifying", bytes_done)

        def progress(bytes_done: int) -> None:
            emit_progress("vault_open_progress_bytes", bytes_done)

        try:
            preview_path = self._materialize_vault_item(vault_item, progress=progress, verify_progress=verify_progress)
        except _VaultOperationCancelled:
            Clock.schedule_once(lambda _dt: self._finish_vault_operation_cancelled(str(vault_item.get("vault_folder", ""))))
            return
        except Exception as exc:  # noqa: BLE001
            Clock.schedule_once(
                lambda _dt, error=exc: (
                    self._close_vault_import_progress(),
                    self._show_popup(self._tr("vault_title"), self._friendly_error_message(error)),
                )
            )
            return

        Clock.schedule_once(
            lambda _dt, item=vault_item, path=preview_path, kind=media_kind: (
                self._close_vault_import_progress(),
                self._show_materialized_vault_item(item, path, kind),
            )
        )

    def _show_materialized_vault_item(self, vault_item: dict, preview_path: Path, media_kind: str) -> None:
        if media_kind == "image":
            self._show_vault_image_preview(vault_item, preview_path)
            return
        if media_kind == "audio":
            self._show_vault_audio_preview(vault_item, preview_path)
            return
        if media_kind == "video":
            self._show_vault_video_preview(vault_item, preview_path)
            return

        try:
            preview_path.unlink()
        except OSError:
            pass
        self._show_popup(self._tr("vault_title"), self._tr("vault_preview_unavailable"))

    def _open_vault_item_with_android(self, vault_item: dict) -> bool:
        # Disabled for vault privacy: external ACTION_VIEW required publishing a
        # temporary MediaStore item that could appear as a gallery/download ghost.
        return False

    def _vault_item_is_v2(self, vault_item: dict) -> bool:
        if str(vault_item.get("vault_format", "")).lower() in {"v2", "v3"}:
            return True
        path = str(vault_item.get("path", ""))
        return bool(path) and vault_file_format(path) in {"v2", "v3"}

    def _vault_item_is_v3(self, vault_item: dict) -> bool:
        if str(vault_item.get("vault_format", "")).lower() == "v3":
            return True
        path = str(vault_item.get("path", ""))
        return bool(path) and is_vault_v3_file(path)

    def _vault_item_format_label(self, vault_item: dict) -> str:
        if self._vault_item_is_v3(vault_item):
            return "V3"
        if self._vault_item_is_v2(vault_item):
            return "V2"
        return "V1"

    def _vault_item_plaintext_size(self, vault_item: dict) -> int:
        stored_path = Path(str(vault_item.get("path", "")))
        if stored_path.exists():
            try:
                return vault_plaintext_size(stored_path)
            except Exception as exc:  # noqa: BLE001
                print(f"[VAULT] plaintext size from header failed: {exc}")
        try:
            return int(vault_item.get("filesize_bytes", 0) or 0)
        except (TypeError, ValueError):
            return 0

    def _vault_video_should_stream(self, vault_item: dict) -> bool:
        return should_stream_vault_video(
            self._vault_item_is_v2(vault_item),
            self._vault_item_plaintext_size(vault_item),
            VAULT_STREAM_FULL_PREPARE_THRESHOLD_BYTES,
        )

    def _vault_video_should_prepare_full(self, vault_item: dict) -> bool:
        return self._vault_item_is_v2(vault_item) and should_prepare_full_vault_video(
            self._vault_item_plaintext_size(vault_item),
            VAULT_STREAM_FULL_PREPARE_THRESHOLD_BYTES,
        )

    def _ensure_vault_stream_server(self) -> int:
        if self._vault_stream_server is not None:
            return int(self._vault_stream_server.server_address[1])

        server = ThreadingHTTPServer(("127.0.0.1", 0), _VaultStreamHandler)
        server.app = self  # type: ignore[attr-defined]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self._vault_stream_server = server
        self._vault_stream_thread = thread
        return int(server.server_address[1])

    def _prune_vault_stream_tokens(self, *, force: bool = False) -> None:
        if force:
            for item in self._vault_stream_tokens.values():
                self._log_vault_stream_stats(item)
                reader = item.get("reader")
                if reader is not None:
                    try:
                        reader.close()
                    except Exception:
                        pass
            self._vault_stream_tokens.clear()
            return
        now = time.monotonic()
        expired = [
            token
            for token, item in self._vault_stream_tokens.items()
            if now - float(item.get("last_access", item.get("created_at", now))) > VAULT_STREAM_TOKEN_TTL_SECONDS
        ]
        for token in expired:
            item = self._vault_stream_tokens.pop(token, None)
            if item:
                self._log_vault_stream_stats(item)
            reader = item.get("reader") if item else None
            if reader is not None:
                try:
                    reader.close()
                except Exception:
                    pass
        if len(self._vault_stream_tokens) <= VAULT_STREAM_MAX_TOKENS:
            return
        ordered = sorted(
            self._vault_stream_tokens.items(),
            key=lambda pair: float(pair[1].get("last_access", pair[1].get("created_at", 0.0))),
        )
        for token, _item in ordered[: max(0, len(self._vault_stream_tokens) - VAULT_STREAM_MAX_TOKENS)]:
            item = self._vault_stream_tokens.pop(token, None)
            if item:
                self._log_vault_stream_stats(item)
            reader = item.get("reader") if item else None
            if reader is not None:
                try:
                    reader.close()
                except Exception:
                    pass

    def _log_vault_stream_stats(self, item: dict) -> None:
        stats = item.get("stats")
        if not isinstance(stats, dict):
            return
        self._vault_last_stream_stats = dict(stats)
        print(
            "[VAULT] stream stats "
            f"requests={stats.get('requests', 0)} "
            f"ranges={stats.get('range_requests', 0)} "
            f"bytes={stats.get('bytes_served', 0)} "
            f"disconnects={stats.get('disconnects', 0)} "
            f"errors={stats.get('read_errors', 0)} "
            f"cache={stats.get('cache_hits', 0)}/{stats.get('cache_misses', 0)} "
            f"last_ms={stats.get('last_request_ms', 0)} "
            f"first_byte_ms={stats.get('last_first_byte_ms', 0)} "
            f"read_ms={stats.get('last_read_ms', 0)} "
            f"write_ms={stats.get('last_write_ms', 0)} "
            f"prefetch={stats.get('prefetch_chunks', 0)} "
            f"last={stats.get('last_range', '')}"
        )

    def _warm_vault_stream_cache(self, stream_item: dict) -> None:
        reader = stream_item.get("reader")
        if reader is None:
            return
        try:
            total_size = int(stream_item.get("size", 0))
        except (TypeError, ValueError):
            return
        if total_size <= 0:
            return

        head_len = min(VAULT_STREAM_HEAD_WARM_BYTES, total_size)
        tail_len = min(VAULT_STREAM_TAIL_WARM_BYTES, max(0, total_size - head_len))
        tail_start = max(head_len, total_size - tail_len)

        def worker() -> None:
            stats = stream_item.setdefault("stats", {})
            started_at = time.perf_counter()
            try:
                if head_len > 0:
                    reader.prefetch_range(0, head_len)
                if tail_len > 0:
                    reader.prefetch_range(tail_start, tail_len)
                stats["warm_ms"] = int(round((time.perf_counter() - started_at) * 1000))
                stats["warm_bytes"] = head_len + tail_len
                stats["cache_hits"] = int(getattr(reader, "cache_hits", 0))
                stats["cache_misses"] = int(getattr(reader, "cache_misses", 0))
            except Exception as exc:  # noqa: BLE001
                stats["warm_error"] = str(exc)[:160]

        threading.Thread(target=worker, daemon=True).start()

    def _schedule_vault_stream_prefetch(self, stream_item: dict, start: int, length: int) -> None:
        if length <= 0:
            return
        reader = stream_item.get("reader")
        if reader is None:
            return
        try:
            total_size = int(stream_item.get("size", 0))
        except (TypeError, ValueError):
            return
        start = max(0, min(start, total_size))
        end = max(start, min(start + length, total_size))
        if end <= start:
            return

        if int(stream_item.get("prefetch_until", 0) or 0) >= end:
            return
        lock = stream_item.get("prefetch_lock")
        if lock is None:
            lock = threading.Lock()
            stream_item["prefetch_lock"] = lock
        if not lock.acquire(blocking=False):
            return
        stream_item["prefetch_until"] = end

        def worker() -> None:
            stats = stream_item.setdefault("stats", {})
            started_at = time.perf_counter()
            try:
                prefetched = int(reader.prefetch_range(start, end - start))
                elapsed_ms = int(round((time.perf_counter() - started_at) * 1000))
                stats["prefetch_jobs"] = int(stats.get("prefetch_jobs", 0)) + 1
                stats["prefetch_chunks"] = int(stats.get("prefetch_chunks", 0)) + prefetched
                stats["last_prefetch_ms"] = elapsed_ms
                stats["max_prefetch_ms"] = max(int(stats.get("max_prefetch_ms", 0)), elapsed_ms)
                stats["last_prefetch_range"] = f"{start}-{end - 1}"
                stats["cache_hits"] = int(getattr(reader, "cache_hits", 0))
                stats["cache_misses"] = int(getattr(reader, "cache_misses", 0))
            except Exception as exc:  # noqa: BLE001
                stats["last_prefetch_error"] = str(exc)[:160]
            finally:
                try:
                    lock.release()
                except RuntimeError:
                    pass

        threading.Thread(target=worker, daemon=True).start()

    def _show_vault_stream_stats(self) -> None:
        stats = dict(self._vault_last_stream_stats)
        for item in self._vault_stream_tokens.values():
            current_stats = item.get("stats")
            if isinstance(current_stats, dict):
                stats = dict(current_stats)
        native_benchmark = self._get_vault_native_provider_benchmark()
        if not stats and not native_benchmark:
            self._show_popup(self._tr("vault_title"), self._tr("vault_stream_stats_empty"))
            return
        if not stats:
            self._show_popup(
                self._tr("vault_stream_stats_button"),
                self._tr("vault_native_provider_stats_detail", benchmark=native_benchmark),
            )
            return
        detail = self._tr(
            "vault_stream_stats_detail",
            requests=int(stats.get("requests", 0)),
            ranges=int(stats.get("range_requests", 0)),
            bytes=format_size(int(stats.get("bytes_served", 0))),
            disconnects=int(stats.get("disconnects", 0)),
            errors=int(stats.get("read_errors", 0)),
            cache_hits=int(stats.get("cache_hits", 0)),
            cache_misses=int(stats.get("cache_misses", 0)),
            last_served=format_size(int(stats.get("last_served", 0))),
            last_request_ms=int(stats.get("last_request_ms", 0)),
            first_byte_ms=int(stats.get("last_first_byte_ms", 0)),
            read_calls=int(stats.get("last_read_calls", 0)),
            read_ms=int(stats.get("last_read_ms", 0)),
            max_read_ms=int(stats.get("max_read_ms", 0)),
            write_ms=int(stats.get("last_write_ms", 0)),
            max_write_ms=int(stats.get("max_write_ms", 0)),
            prefetch_jobs=int(stats.get("prefetch_jobs", 0)),
            prefetch_chunks=int(stats.get("prefetch_chunks", 0)),
            prefetch_ms=int(stats.get("last_prefetch_ms", 0)),
            max_prefetch_ms=int(stats.get("max_prefetch_ms", 0)),
            prefetch_range=str(stats.get("last_prefetch_range", "")),
            last_range=str(stats.get("last_range", "")),
        )
        if native_benchmark:
            detail = f"{detail}\n\n{self._tr('vault_native_provider_stats_detail', benchmark=native_benchmark)}"
        self._show_popup(
            self._tr("vault_stream_stats_button"),
            detail,
        )

    def _get_vault_native_provider_benchmark(self) -> str:
        try:
            from jnius import autoclass

            VaultProvider = autoclass("org.narumero.downloadvisualalt.vault.VaultContentProvider")
            benchmark = str(VaultProvider.getLastBenchmark() or "").strip()
            if benchmark:
                self._vault_last_native_provider_benchmark = benchmark
        except Exception:
            pass
        return self._vault_last_native_provider_benchmark

    def _probe_vault_stream_token(self, port: int, token: str) -> tuple[bool, str]:
        request = (
            f"GET /vault/{token} HTTP/1.1\r\n"
            f"Host: 127.0.0.1:{port}\r\n"
            "Range: bytes=0-0\r\n"
            "Connection: close\r\n"
            "\r\n"
        ).encode("ascii")
        stream_item = self._vault_stream_tokens.get(token)
        stats = stream_item.setdefault("stats", {}) if stream_item is not None else {}
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=VAULT_STREAM_PROBE_TIMEOUT_SECONDS) as sock:
                sock.settimeout(VAULT_STREAM_PROBE_TIMEOUT_SECONDS)
                sock.sendall(request)
                chunks: list[bytes] = []
                total = 0
                while total < 4096:
                    data = sock.recv(4096)
                    if not data:
                        break
                    chunks.append(data)
                    total += len(data)
                    current = b"".join(chunks)
                    if b"\r\n\r\n" in current and current.partition(b"\r\n\r\n")[2]:
                        break
            response = b"".join(chunks)
        except OSError as exc:
            stats["probe_error"] = str(exc)[:160]
            return False, str(exc)

        header_blob, _separator, body = response.partition(b"\r\n\r\n")
        status_line = header_blob.splitlines()[0].decode("iso-8859-1", errors="replace") if header_blob else ""
        if " 206 " not in status_line:
            detail = status_line or "empty response"
            stats["probe_error"] = detail[:160]
            return False, detail
        if b"content-range:" not in header_blob.lower():
            stats["probe_error"] = "missing Content-Range"
            return False, "missing Content-Range"
        if not body:
            stats["probe_error"] = "missing probe byte"
            return False, "missing probe byte"
        stats["probe_ok"] = 1
        return True, ""

    def _open_vault_v2_stream_external(self, vault_item: dict, popup: Popup | None) -> bool:
        stored_path = Path(str(vault_item.get("path", "")))
        if not stored_path.exists() or not self._vault_item_is_v2(vault_item):
            return False
        token = ""
        try:
            self._prune_vault_stream_tokens()
            reader = open_vault_range_reader(stored_path, VAULT_TRIGGER_CODE, cache_chunks=VAULT_STREAM_CACHE_CHUNKS)
            port = self._ensure_vault_stream_server()
            token = uuid.uuid4().hex
            now = time.monotonic()
            self._vault_stream_tokens[token] = {
                "reader": reader,
                "size": reader.plaintext_size,
                "mime": str(vault_item.get("mime", "")) or "video/mp4",
                "created_at": now,
                "last_access": now,
                "stats": {},
            }

            probe_ok, probe_detail = self._probe_vault_stream_token(port, token)
            if not probe_ok:
                raise OSError(f"stream probe failed: {probe_detail}")

            self._warm_vault_stream_cache(self._vault_stream_tokens[token])

            from jnius import autoclass

            PythonActivity = autoclass("org.kivy.android.PythonActivity")
            Intent = autoclass("android.content.Intent")
            Uri = autoclass("android.net.Uri")

            url = f"http://127.0.0.1:{port}/vault/{token}"
            intent = Intent(Intent.ACTION_VIEW)
            intent.setDataAndType(Uri.parse(url), str(vault_item.get("mime", "")) or "video/mp4")
            intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
            self._vault_external_preview_active = True
            self._vault_external_preview_folder = self._active_vault_folder
            if popup is not None:
                popup.dismiss()
            PythonActivity.mActivity.startActivity(intent)
            return True
        except Exception as exc:  # noqa: BLE001
            print(f"[VAULT] v2 stream open failed: {exc}")
            item = self._vault_stream_tokens.pop(token, None) if token else None
            stream_reader = item.get("reader") if item else None
            if stream_reader is not None:
                try:
                    stream_reader.close()
                except Exception:
                    pass
            return False

    def _open_materialized_vault_preview_external(self, preview_path: Path, vault_item: dict, popup: Popup | None) -> None:
        published = self._publish_temporary_vault_preview(preview_path, vault_item)
        if not publish_result_succeeded(published):
            self._show_popup(self._tr("vault_title"), self._tr("vault_preview_external_failed"))
            return

        uri_value = str(published.get("uri", ""))
        mime_type = str(published.get("mime", "")) or str(vault_item.get("mime", "")) or "*/*"
        if not uri_value:
            self._show_popup(self._tr("vault_title"), self._tr("vault_preview_external_failed"))
            return

        try:
            from jnius import autoclass

            PythonActivity = autoclass("org.kivy.android.PythonActivity")
            Intent = autoclass("android.content.Intent")
            Uri = autoclass("android.net.Uri")

            intent = Intent(Intent.ACTION_VIEW)
            intent.setDataAndType(Uri.parse(uri_value), mime_type)
            intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
            intent.addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
            self._pending_vault_preview_uris.add(uri_value)
            self._vault_external_preview_active = True
            self._vault_external_preview_folder = self._active_vault_folder
            if popup is not None:
                popup.dismiss()
            PythonActivity.mActivity.startActivity(intent)
        except Exception as exc:  # noqa: BLE001
            print(f"[VAULT] external private preview failed: {exc}")
            self._delete_android_uri(uri_value)
            self._pending_vault_preview_uris.discard(uri_value)
            self._vault_external_preview_active = False
            self._vault_external_preview_folder = ""
            self._show_popup(self._tr("vault_title"), self._tr("vault_preview_external_failed"))

    def _open_vault_native_provider_external(self, vault_item: dict, popup: Popup | None) -> bool:
        # The native provider decrypts DVLT2 and DVLT3 in Java (no Python GIL),
        # so it is the fast path for both chunked formats.
        if not self._vault_item_is_v2(vault_item):
            return False
        stored_path = Path(str(vault_item.get("path", "")))
        if not stored_path.exists():
            return False
        uri_value = ""
        opened_started_at = time.perf_counter()
        try:
            from jnius import autoclass

            BuildVersion = autoclass("android.os.Build$VERSION")
            if int(BuildVersion.SDK_INT) < VAULT_NATIVE_PROVIDER_MIN_API:
                return False

            PythonActivity = autoclass("org.kivy.android.PythonActivity")
            Intent = autoclass("android.content.Intent")
            Uri = autoclass("android.net.Uri")
            VaultProvider = autoclass("org.narumero.downloadvisualalt.vault.VaultContentProvider")

            mime_type = str(vault_item.get("mime", "")).strip() or "video/mp4"
            display_name = self._vault_item_display_name(vault_item)
            uri_value = str(
                VaultProvider.register(
                    str(stored_path),
                    VAULT_TRIGGER_CODE,
                    mime_type,
                    display_name,
                    VAULT_STREAM_TOKEN_TTL_SECONDS * 1000,
                )
            )
            self._vault_last_native_provider_benchmark = str(VaultProvider.getLastBenchmark() or "")
            print(f"[VAULT] native provider registered {self._vault_last_native_provider_benchmark}")
            intent = Intent(Intent.ACTION_VIEW)
            intent.setDataAndType(Uri.parse(uri_value), mime_type)
            intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
            intent.addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
            # Not added to _pending_vault_preview_uris: those are deleted on
            # resume, and players reopen the URI on seek. Provider entries
            # expire on idle TTL or are revoked when the vault locks.
            self._vault_external_preview_active = True
            self._vault_external_preview_folder = self._active_vault_folder
            if popup is not None:
                popup.dismiss()
            PythonActivity.mActivity.startActivity(intent)
            launch_ms = int(round((time.perf_counter() - opened_started_at) * 1000))
            print(f"[VAULT] native provider intent dispatched launch_ms={launch_ms}")
            return True
        except Exception as exc:  # noqa: BLE001
            print(f"[VAULT] native provider open failed: {exc}")
            if uri_value:
                self._delete_android_uri(uri_value)
                self._pending_vault_preview_uris.discard(uri_value)
            self._vault_external_preview_active = False
            self._vault_external_preview_folder = ""
            return False

    def _open_vault_video_external(self, vault_item: dict, popup: Popup | None) -> None:
        item_size = self._vault_item_plaintext_size(vault_item)
        # Prefer the native (Java) provider for any chunked video — including
        # large ones — since it decrypts off the GIL and starts far faster.
        if self._vault_item_is_v2(vault_item) and self._open_vault_native_provider_external(vault_item, popup):
            return
        if self._vault_video_should_stream(vault_item):
            if self._open_vault_v2_stream_external(vault_item, popup):
                return
            self._set_status(self._tr("vault_stream_fallback_status"))
        elif self._vault_video_should_prepare_full(vault_item):
            self._set_status(self._tr("vault_large_video_prepare_status", size=format_size(item_size)))
        if popup is not None:
            popup.dismiss()
        folder = str(vault_item.get("vault_folder", ""))
        self._show_vault_import_progress(100, folder=folder)
        self._update_vault_import_progress(0, 100, self._tr("vault_external_progress_preparing"))
        threading.Thread(target=self._publish_vault_item_direct_external, args=(dict(vault_item), folder), daemon=True).start()

    def _publish_vault_item_direct_external(self, vault_item: dict, folder: str) -> None:
        total_bytes = self._vault_item_plaintext_size(vault_item)
        last_emit_at = 0.0

        def emit_progress(bytes_done: int) -> None:
            nonlocal last_emit_at
            self._raise_if_vault_operation_cancelled()
            now = time.monotonic()
            percent = int(round((bytes_done / max(total_bytes, 1)) * 100)) if total_bytes > 0 else 0
            percent = max(0, min(percent, 100))
            if now - last_emit_at < 0.35 and percent < 100:
                return
            last_emit_at = now
            Clock.schedule_once(
                lambda _dt, pct=percent, done=bytes_done: self._update_vault_import_progress(
                    pct,
                    100,
                    self._tr("vault_external_progress_bytes", size=format_size(done), percent=pct),
                )
            )

        try:
            published = self._publish_vault_item_to_temporary_external(
                vault_item,
                progress=emit_progress,
            )
        except _VaultOperationCancelled:
            Clock.schedule_once(lambda _dt, target=folder: self._finish_vault_operation_cancelled(target))
            return
        except Exception as exc:  # noqa: BLE001
            Clock.schedule_once(
                lambda _dt, error=exc: (
                    self._close_vault_import_progress(),
                    self._show_popup(self._tr("vault_title"), self._friendly_error_message(error)),
                )
            )
            return

        Clock.schedule_once(
            lambda _dt, item=vault_item, result=published, target=folder: self._finish_vault_external_preview(item, result, target)
        )

    def _publish_vault_item_to_temporary_external(self, vault_item: dict, *, progress=None) -> dict:
        from jnius import autoclass

        PythonActivity = autoclass("org.kivy.android.PythonActivity")
        ContentValues = autoclass("android.content.ContentValues")
        MediaStoreDownloads = autoclass("android.provider.MediaStore$Downloads")
        MediaColumns = autoclass("android.provider.MediaStore$MediaColumns")
        BuildVersion = autoclass("android.os.Build$VERSION")

        stored_path = Path(str(vault_item.get("path", "")))
        if not stored_path.exists():
            raise FileNotFoundError("Vault item is unavailable.")

        resolver = PythonActivity.mActivity.getContentResolver()
        mime_type = str(vault_item.get("mime", "")).strip() or self._guess_publish_mime_type(
            Path(self._vault_item_display_name(vault_item)),
            selected_format=str(vault_item.get("selected_format", "Imported")),
        )
        relative_path = f"Download/DownloadVisual/{VAULT_PREVIEW_DIRNAME}"
        last_error: ValueError | None = None
        for secret in VAULT_ENCRYPTION_SECRETS:
            values = ContentValues()
            values.put(MediaColumns.DISPLAY_NAME, self._vault_item_display_name(vault_item))
            values.put(MediaColumns.MIME_TYPE, mime_type)
            if BuildVersion.SDK_INT >= 29:
                values.put(MediaColumns.RELATIVE_PATH, relative_path)

            uri = resolver.insert(MediaStoreDownloads.EXTERNAL_CONTENT_URI, values)
            if uri is None:
                raise OSError("Vault preview destination is unavailable.")
            uri_value = self._android_uri_to_string(uri)
            parcel = None
            try:
                parcel = resolver.openFileDescriptor(uri, "w")
                if parcel is None:
                    raise OSError("Vault preview destination is unavailable.")
                fd = parcel.detachFd()

                def external_progress(bytes_done: int) -> None:
                    self._raise_if_vault_operation_cancelled()
                    if progress is not None:
                        progress(bytes_done)

                with os.fdopen(fd, "wb") as output_file:
                    if self._vault_item_is_v2(vault_item):
                        decrypt_chunked_vault_file_to_stream(stored_path, secret, output_file, progress=external_progress)
                    else:
                        decrypt_vault_file_to_stream(stored_path, secret, output_file, progress=external_progress)
                    output_file.flush()
                    try:
                        os.fsync(output_file.fileno())
                    except OSError:
                        pass
                return {"ok": True, "uri": uri_value, "mime": mime_type}
            except ValueError as exc:
                last_error = exc
                self._delete_android_uri(uri_value)
                continue
            except Exception:
                self._delete_android_uri(uri_value)
                raise
            finally:
                if parcel is not None:
                    try:
                        parcel.close()
                    except Exception:
                        pass
        raise last_error or ValueError("Vault item could not be decrypted.")

    def _finish_vault_external_preview(self, vault_item: dict, published: dict, folder: str, *, close_progress: bool = True) -> None:
        if close_progress:
            self._close_vault_import_progress()
        if not publish_result_succeeded(published):
            self._show_popup(self._tr("vault_title"), self._tr("vault_preview_external_failed"))
            return
        uri_value = str(published.get("uri", ""))
        mime_type = str(published.get("mime", "")) or str(vault_item.get("mime", "")) or "*/*"
        try:
            from jnius import autoclass

            PythonActivity = autoclass("org.kivy.android.PythonActivity")
            Intent = autoclass("android.content.Intent")
            Uri = autoclass("android.net.Uri")

            intent = Intent(Intent.ACTION_VIEW)
            intent.setDataAndType(Uri.parse(uri_value), mime_type)
            intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
            intent.addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
            self._pending_vault_preview_uris.add(uri_value)
            self._vault_external_preview_active = True
            self._vault_external_preview_folder = self._normalize_vault_folder(folder)
            PythonActivity.mActivity.startActivity(intent)
        except Exception as exc:  # noqa: BLE001
            print(f"[VAULT] external private preview failed: {exc}")
            self._delete_android_uri(uri_value)
            self._pending_vault_preview_uris.discard(uri_value)
            self._vault_external_preview_active = False
            self._vault_external_preview_folder = ""
            self._show_popup(self._tr("vault_title"), self._tr("vault_preview_external_failed"))

    def _publish_temporary_vault_preview(self, source_path: Path, vault_item: dict) -> dict:
        try:
            import traceback
            from jnius import autoclass

            PythonActivity = autoclass("org.kivy.android.PythonActivity")
            ContentValues = autoclass("android.content.ContentValues")
            MediaStoreDownloads = autoclass("android.provider.MediaStore$Downloads")
            MediaColumns = autoclass("android.provider.MediaStore$MediaColumns")
            BuildVersion = autoclass("android.os.Build$VERSION")

            resolver = PythonActivity.mActivity.getContentResolver()
            mime_type = str(vault_item.get("mime", "")).strip() or self._guess_publish_mime_type(
                source_path,
                selected_format=str(vault_item.get("selected_format", "Imported")),
            )
            relative_path = f"Download/DownloadVisual/{VAULT_PREVIEW_DIRNAME}"
            destination_uri = MediaStoreDownloads.EXTERNAL_CONTENT_URI

            display_name = self._vault_item_display_name(vault_item)
            values = ContentValues()
            values.put(MediaColumns.DISPLAY_NAME, display_name)
            values.put(MediaColumns.MIME_TYPE, mime_type)
            if BuildVersion.SDK_INT >= 29:
                values.put(MediaColumns.RELATIVE_PATH, relative_path)

            uri = resolver.insert(destination_uri, values)
            if uri is None:
                return {"ok": False, "uri": "", "mime": mime_type}

            parcel = resolver.openFileDescriptor(uri, "w")
            if parcel is None:
                try:
                    resolver.delete(uri, None, None)
                except Exception:
                    pass
                return {"ok": False, "uri": "", "mime": mime_type}

            try:
                fd = parcel.detachFd()
                with source_path.open("rb") as source_file, os.fdopen(fd, "wb") as output_file:
                    shutil.copyfileobj(source_file, output_file)
            finally:
                try:
                    parcel.close()
                except Exception:
                    pass

            self._delete_preview_file(source_path)
            return {"ok": True, "uri": self._android_uri_to_string(uri), "mime": mime_type}
        except Exception:
            print("[VAULT] temp preview publish failed")
            print(traceback.format_exc().rstrip())
            self._delete_preview_file(source_path)
            return {"ok": False, "uri": "", "mime": ""}

    def _cleanup_pending_vault_preview_uris(self) -> None:
        self._prune_vault_stream_tokens()
        pending = list(self._pending_vault_preview_uris)
        self._pending_vault_preview_uris.clear()
        for uri_value in pending:
            self._delete_android_uri(uri_value)
        self._cleanup_vault_preview_directories()

    def _cleanup_stale_vault_preview_media(self) -> None:
        # 4 collections x 8 paths = 32 MediaProvider binder calls (~2s on the
        # Pixel): run them off the UI thread so closing the vault doesn't freeze.
        threading.Thread(target=self._cleanup_stale_vault_preview_media_sync, daemon=True).start()

    def _cleanup_stale_vault_preview_media_sync(self) -> None:
        self._cleanup_vault_preview_directories()

        try:
            from jnius import autoclass

            PythonActivity = autoclass("org.kivy.android.PythonActivity")
            MediaStoreAudioMedia = autoclass("android.provider.MediaStore$Audio$Media")
            MediaStoreDownloads = autoclass("android.provider.MediaStore$Downloads")
            MediaStoreImagesMedia = autoclass("android.provider.MediaStore$Images$Media")
            MediaStoreVideoMedia = autoclass("android.provider.MediaStore$Video$Media")
            MediaColumns = autoclass("android.provider.MediaStore$MediaColumns")

            resolver = PythonActivity.mActivity.getContentResolver()
            preview_paths = {
                f"Download/DownloadVisual/{VAULT_PREVIEW_DIRNAME}/",
                f"Download/DownloadVisual/{VAULT_PREVIEW_DIRNAME_LEGACY}/",
                f"Pictures/DownloadVisual/{VAULT_PREVIEW_DIRNAME}/",
                f"Pictures/DownloadVisual/{VAULT_PREVIEW_DIRNAME_LEGACY}/",
                f"Movies/DownloadVisual/{VAULT_PREVIEW_DIRNAME}/",
                f"Movies/DownloadVisual/{VAULT_PREVIEW_DIRNAME_LEGACY}/",
                f"Music/DownloadVisual/{VAULT_PREVIEW_DIRNAME}/",
                f"Music/DownloadVisual/{VAULT_PREVIEW_DIRNAME_LEGACY}/",
            }
            collections = (
                MediaStoreDownloads.EXTERNAL_CONTENT_URI,
                MediaStoreImagesMedia.EXTERNAL_CONTENT_URI,
                MediaStoreVideoMedia.EXTERNAL_CONTENT_URI,
                MediaStoreAudioMedia.EXTERNAL_CONTENT_URI,
            )
            for collection in collections:
                for relative_path in preview_paths:
                    try:
                        deleted_rows = int(
                            resolver.delete(
                                collection,
                                f"{MediaColumns.RELATIVE_PATH}=?",
                                [relative_path],
                            )
                        )
                        if deleted_rows > 0:
                            print(f"[VAULT] cleaned stale previews rows={deleted_rows} path={relative_path}")
                    except Exception as exc:
                        print(f"[VAULT] stale preview cleanup failed for {relative_path}: {exc}")
        except Exception as exc:
            print(f"[VAULT] stale preview cleanup unavailable: {exc}")

    def _cleanup_private_vault_preview_cache(self) -> None:
        try:
            self._vault_preview_dir.mkdir(parents=True, exist_ok=True)
            for child in sorted(self._vault_preview_dir.rglob("*"), reverse=True):
                try:
                    if child.is_file() or child.is_symlink():
                        child.unlink()
                    elif child.is_dir():
                        child.rmdir()
                except OSError:
                    pass
        except OSError as exc:
            print(f"[VAULT] private preview cleanup failed: {exc}")
        self._ensure_vault_nomedia_files()

    def _cleanup_vault_preview_directories(self) -> None:
        preview_dirs = [
            Path("/storage/emulated/0/Download/DownloadVisual") / VAULT_PREVIEW_DIRNAME,
            Path("/storage/emulated/0/Download/DownloadVisual") / VAULT_PREVIEW_DIRNAME_LEGACY,
            Path("/storage/emulated/0/Pictures/DownloadVisual") / VAULT_PREVIEW_DIRNAME,
            Path("/storage/emulated/0/Pictures/DownloadVisual") / VAULT_PREVIEW_DIRNAME_LEGACY,
            Path("/storage/emulated/0/Movies/DownloadVisual") / VAULT_PREVIEW_DIRNAME,
            Path("/storage/emulated/0/Movies/DownloadVisual") / VAULT_PREVIEW_DIRNAME_LEGACY,
            Path("/storage/emulated/0/Music/DownloadVisual") / VAULT_PREVIEW_DIRNAME,
            Path("/storage/emulated/0/Music/DownloadVisual") / VAULT_PREVIEW_DIRNAME_LEGACY,
        ]
        for preview_dir in preview_dirs:
            self._delete_tree_if_present(preview_dir)

    @staticmethod
    def _delete_tree_if_present(root: Path) -> None:
        if not root.exists():
            return
        try:
            for child in sorted(root.rglob("*"), reverse=True):
                try:
                    if child.is_file() or child.is_symlink():
                        child.unlink()
                    else:
                        child.rmdir()
                except OSError:
                    pass
            root.rmdir()
            print(f"[VAULT] removed preview directory {root}")
        except OSError as exc:
            print(f"[VAULT] preview directory cleanup failed for {root}: {exc}")

    def _delete_android_uri(self, uri_value: str) -> bool:
        try:
            from jnius import autoclass

            PythonActivity = autoclass("org.kivy.android.PythonActivity")
            Uri = autoclass("android.net.Uri")

            resolver = PythonActivity.mActivity.getContentResolver()
            deleted_rows = int(resolver.delete(Uri.parse(uri_value), None, None))
            return deleted_rows > 0
        except Exception as exc:
            print(f"[VAULT] preview cleanup failed: {exc}")
            return False

    @staticmethod
    def _android_uri_to_string(uri: object | None) -> str:
        if uri is None:
            return ""
        try:
            return str(uri.toString() or "").strip()
        except Exception:
            try:
                return str(uri).strip()
            except Exception:
                return ""

    @staticmethod
    def _sanitize_filename(value: str, default_stem: str = "file") -> str:
        candidate = re.sub(r'[<>:\"/\\\\|?*\\x00-\\x1f]+', "_", str(value or "")).strip().strip(".")
        return candidate or default_stem

    def _vault_item_display_name(self, vault_item: dict) -> str:
        original_name = Path(str(vault_item.get("original_name", "")).strip()).name
        if original_name:
            return self._sanitize_filename(original_name, "file")

        extension = str(vault_item.get("ext", "bin")).strip(".") or "bin"
        title = self._sanitize_filename(str(vault_item.get("title", "file")), "file")
        return f"{title}.{extension}"

    @staticmethod
    def _paint_rounded_background(widget: object, color_hex: str, *, radius: int):
        with widget.canvas.before:
            color = Color(rgba=get_color_from_hex(color_hex))
            rect = RoundedRectangle(pos=widget.pos, size=widget.size, radius=[dp(radius)] * 4)

        def sync_rect(instance: object, _value: object) -> None:
            rect.pos = instance.pos
            rect.size = instance.size

        widget.bind(pos=sync_rect, size=sync_rect)
        return color

    def _show_vault_image_preview(self, vault_item: dict, preview_path: Path) -> None:
        content = BoxLayout(orientation="vertical", spacing=dp(10), padding=dp(12))
        title = Label(
            text=self._tr("vault_preview_title", title=vault_item.get("title", "file")),
            size_hint_y=None,
            height=dp(28),
            color=get_color_from_hex("#1f2b54"),
        )
        content.add_widget(title)
        image = Image(source=str(preview_path), allow_stretch=True, keep_ratio=True)
        content.add_widget(image)
        close_button = Button(
            text=self._tr("settings_close"),
            size_hint_y=None,
            height=dp(44),
            background_normal="",
            background_color=get_color_from_hex("#ff8ab5"),
            color=get_color_from_hex("#ffffff"),
        )
        content.add_widget(close_button)
        popup = Popup(title=self._tr("vault_open_button"), content=content, size_hint=(0.95, 0.82))
        close_button.bind(on_release=lambda *_args: popup.dismiss())
        popup.bind(on_dismiss=lambda *_args: self._delete_preview_file(preview_path))
        self._register_vault_preview_popup(popup)
        popup.open()

    def _show_vault_audio_preview(self, vault_item: dict, preview_path: Path) -> None:
        sound = SoundLoader.load(str(preview_path))
        if sound is None:
            self._delete_preview_file(preview_path)
            self._show_popup(self._tr("vault_title"), self._tr("vault_preview_unavailable"))
            return

        content = BoxLayout(orientation="vertical", spacing=dp(10), padding=dp(12))
        title = Label(
            text=self._tr("vault_preview_title", title=vault_item.get("title", "file")),
            size_hint_y=None,
            height=dp(32),
            color=get_color_from_hex("#1f2b54"),
        )
        content.add_widget(title)
        hint = Label(
            text=self._tr("vault_audio_preview_hint"),
            size_hint_y=None,
            height=dp(28),
            color=get_color_from_hex("#4f5f8b"),
        )
        content.add_widget(hint)
        replay_button = Button(
            text=self._tr("vault_play_button"),
            size_hint_y=None,
            height=dp(44),
            background_normal="",
            background_color=get_color_from_hex("#6f7ca5"),
            color=get_color_from_hex("#fff3dc"),
        )
        close_button = Button(
            text=self._tr("settings_close"),
            size_hint_y=None,
            height=dp(44),
            background_normal="",
            background_color=get_color_from_hex("#ff8ab5"),
            color=get_color_from_hex("#ffffff"),
        )
        content.add_widget(replay_button)
        content.add_widget(close_button)
        popup = Popup(title=self._tr("vault_open_button"), content=content, size_hint=(0.9, 0.46))

        def start_playback(*_args: object) -> None:
            sound.stop()
            sound.play()

        replay_button.bind(on_release=start_playback)
        close_button.bind(on_release=lambda *_args: popup.dismiss())

        def cleanup(*_args: object) -> None:
            sound.stop()
            self._delete_preview_file(preview_path)

        popup.bind(on_open=start_playback, on_dismiss=cleanup)
        self._register_vault_preview_popup(popup)
        popup.open()

    def _show_vault_video_preview(self, vault_item: dict, preview_path: Path | None = None) -> None:
        content = BoxLayout(orientation="vertical", spacing=dp(10), padding=dp(12))
        title = Label(
            text=self._tr("vault_preview_title", title=vault_item.get("title", "file")),
            size_hint_y=None,
            height=dp(28),
            color=get_color_from_hex("#1f2b54"),
        )
        content.add_widget(title)

        preview_area = FloatLayout(size_hint=(1, 1))
        self._paint_rounded_background(preview_area, "#10182e", radius=16)
        thumbnail_path = self._cached_vault_video_thumbnail_path(vault_item)
        if not thumbnail_path.exists() and preview_path is not None:
            try:
                self._write_vault_video_thumbnail_from_source(preview_path, thumbnail_path)
            except Exception as exc:  # noqa: BLE001
                print(f"[VAULT] video preview thumbnail failed: {exc}")
        if thumbnail_path.exists():
            preview_area.add_widget(
                Image(
                    source=str(thumbnail_path),
                    allow_stretch=True,
                    keep_ratio=True,
                    size_hint=(1, 1),
                    pos_hint={"x": 0, "y": 0},
                )
            )
        else:
            fallback = Label(
                text=self._tr("vault_video_preview_start_hint"),
                color=get_color_from_hex("#fff3dc"),
                halign="center",
                valign="middle",
                size_hint=(1, 1),
                pos_hint={"x": 0, "y": 0},
            )
            fallback.bind(size=lambda instance, value: setattr(instance, "text_size", value))
            preview_area.add_widget(fallback)
        content.add_widget(preview_area)

        if self._vault_item_is_v3(vault_item):
            hint_key = "vault_video_native_provider_hint"
        elif self._vault_video_should_prepare_full(vault_item):
            hint_key = "vault_video_large_prepare_hint"
        elif self._vault_item_is_v2(vault_item):
            hint_key = "vault_video_external_hint"
        else:
            hint_key = "vault_video_legacy_hint"
        hint = Label(
            text=self._tr(hint_key),
            halign="left",
            valign="middle",
            size_hint_y=None,
            height=dp(42),
            color=get_color_from_hex("#4f5f8b"),
            font_size="12sp",
        )
        hint.bind(width=lambda instance, value: setattr(instance, "text_size", (value, None)))
        content.add_widget(hint)

        control_specs = [("vault_open_external_button", "#5f8a70", "#fff3dc")]
        control_specs.extend(
            [
                ("vault_export_button", "#6f7ca5", "#fff3dc"),
                ("settings_close", "#ff8ab5", "#ffffff"),
            ]
        )
        controls = GridLayout(
            cols=1,
            spacing=dp(8),
            size_hint_y=None,
            height=dp((44 * len(control_specs)) + (8 * max(0, len(control_specs) - 1))),
        )
        external_button = None
        export_button = None
        close_button = None
        for label_key, bg, text_color in control_specs:
            button = Button(
                text=self._tr(label_key),
                size_hint_y=None,
                height=dp(44),
                background_normal="",
                background_color=get_color_from_hex(bg),
                color=get_color_from_hex(text_color),
            )
            controls.add_widget(button)
            if label_key == "vault_open_external_button":
                external_button = button
            elif label_key == "vault_export_button":
                export_button = button
            elif label_key == "settings_close":
                close_button = button
        content.add_widget(controls)
        popup = Popup(title=self._tr("vault_open_button"), content=content, size_hint=(0.96, 0.84))
        if preview_path is None:
            if not self._vault_item_is_v2(vault_item):
                external_button.text = self._tr("vault_prepare_legacy_button")
            external_button.bind(on_release=lambda *_args: self._open_vault_video_external(vault_item, popup))
        else:
            external_button.bind(on_release=lambda *_args: self._open_materialized_vault_preview_external(preview_path, vault_item, popup))
        export_button.bind(on_release=lambda *_args: self._export_vault_item(vault_item, popup))
        close_button.bind(on_release=lambda *_args: popup.dismiss())

        def cleanup(*_args: object) -> None:
            if preview_path is not None:
                self._delete_preview_file(preview_path)

        popup.bind(on_dismiss=cleanup)
        self._register_vault_preview_popup(popup)
        popup.open()

    def _vault_items_under_folder(self, folder: str) -> list[dict]:
        folder = self._normalize_vault_folder(folder)
        prefix = f"{folder}/" if folder else ""
        items: list[dict] = []
        for item in self._vault_index:
            item_folder = self._normalize_vault_folder(item.get("vault_folder", ""))
            if item_folder == folder or (prefix and item_folder.startswith(prefix)) or (not folder):
                items.append(item)
        return items

    def _vault_duplicate_key(self, vault_item: dict) -> str:
        name = self._duplicate_vault_name(vault_item.get("original_name", ""))
        if not name:
            name = self._duplicate_vault_name(self._vault_item_display_name(vault_item))
        if not name:
            return ""
        try:
            size = int(vault_item.get("filesize_bytes", 0))
        except (TypeError, ValueError):
            size = 0
        if size <= 0:
            size_text = str(vault_item.get("filesize", "")).strip()
            if not size_text:
                return ""
            return f"{name}|{size_text}"
        return f"{name}|{size}"

    def _vault_duplicate_items_under_folder(self, folder: str) -> list[dict]:
        seen: set[str] = set()
        duplicates: list[dict] = []
        for item in self._vault_items_under_folder(folder):
            if not vault_item_succeeded(item):
                continue
            key = self._vault_duplicate_key(item)
            if not key:
                continue
            if key in seen:
                duplicates.append(item)
                continue
            seen.add(key)
        return duplicates

    def _delete_vault_duplicates(self, folder: str) -> None:
        folder = self._normalize_vault_folder(folder)
        duplicates = self._vault_duplicate_items_under_folder(folder)
        if not duplicates:
            self._show_popup(self._tr("vault_title"), self._tr("vault_delete_duplicates_none"))
            return
        total = len(duplicates)
        self._show_vault_import_progress(total, folder=folder)
        self._update_vault_import_progress(0, total, self._tr("vault_delete_duplicates_progress"))
        threading.Thread(target=self._delete_vault_duplicate_items, args=(duplicates, folder), daemon=True).start()

    def _delete_vault_duplicate_items(self, duplicates: list[dict], folder: str) -> None:
        removed_ids: set[str] = set()
        failed_count = 0
        total = len(duplicates)
        cancelled = False
        for index, item in enumerate(duplicates, start=1):
            try:
                self._raise_if_vault_operation_cancelled()
            except _VaultOperationCancelled:
                cancelled = True
                break
            Clock.schedule_once(
                lambda _dt, done=index, total_count=total: self._update_vault_import_progress(
                    done,
                    total_count,
                    self._tr("vault_delete_duplicates_progress"),
                )
            )
            try:
                stored_path = Path(str(item.get("path", "")))
                if stored_path.exists():
                    stored_path.unlink()
                self._delete_vault_item_preview_cache(item)
                removed_ids.add(str(item.get("id", "")))
            except OSError:
                failed_count += 1

        if removed_ids:
            self._vault_index = [item for item in self._vault_index if str(item.get("id", "")) not in removed_ids]
            self._save_vault_index()

        if cancelled:
            Clock.schedule_once(lambda _dt, target=folder: self._finish_vault_operation_cancelled(target))
            return

        Clock.schedule_once(
            lambda _dt, removed=len(removed_ids), failed=failed_count, target=folder: self._finish_vault_delete_duplicates(
                removed,
                failed,
                target,
            )
        )

    def _finish_vault_delete_duplicates(self, removed_count: int, failed_count: int, folder: str) -> None:
        self._close_vault_import_progress()
        self._refresh_vault_popup(folder)
        self._show_popup(
            self._tr("vault_title"),
            self._tr("vault_delete_duplicates_done", count=removed_count, failed=failed_count),
        )

    def _indexed_vault_item_filenames(self) -> set[str]:
        filenames: set[str] = set()
        for item in self._vault_index:
            stored_name = Path(str(item.get("stored_name", ""))).name
            if stored_name:
                filenames.add(stored_name)
            item_path = Path(str(item.get("path", ""))).name
            if item_path:
                filenames.add(item_path)
        return filenames

    def _vault_orphan_file_paths(self) -> list[Path]:
        indexed_names = self._indexed_vault_item_filenames()
        if not self._vault_items_dir.exists():
            return []
        return sorted(
            [
                path
                for path in self._vault_items_dir.iterdir()
                if path.is_file() and path.name not in indexed_names
            ],
            key=lambda value: value.name.lower(),
        )

    def _clean_vault_orphan_files(self) -> None:
        orphan_paths = self._vault_orphan_file_paths()
        if not orphan_paths:
            self._show_popup(self._tr("vault_title"), self._tr("vault_clean_orphans_none"))
            return
        total = len(orphan_paths)
        self._show_vault_import_progress(total, folder=self._active_vault_folder)
        self._update_vault_import_progress(0, total, self._tr("vault_clean_orphans_progress"))
        threading.Thread(target=self._delete_vault_orphan_files, args=(orphan_paths, self._active_vault_folder), daemon=True).start()

    def _delete_vault_orphan_files(self, orphan_paths: list[Path], folder: str) -> None:
        removed_count = 0
        failed_count = 0
        freed_bytes = 0
        total = len(orphan_paths)
        cancelled = False
        for index, orphan_path in enumerate(orphan_paths, start=1):
            try:
                self._raise_if_vault_operation_cancelled()
            except _VaultOperationCancelled:
                cancelled = True
                break
            Clock.schedule_once(
                lambda _dt, done=index, total_count=total: self._update_vault_import_progress(
                    done,
                    total_count,
                    self._tr("vault_clean_orphans_progress"),
                )
            )
            try:
                size = orphan_path.stat().st_size
                orphan_path.unlink()
                removed_count += 1
                freed_bytes += size
            except OSError:
                failed_count += 1

        if cancelled:
            Clock.schedule_once(lambda _dt, target=folder: self._finish_vault_operation_cancelled(target))
            return

        Clock.schedule_once(
            lambda _dt, removed=removed_count, failed=failed_count, freed=freed_bytes, target=folder: self._finish_vault_clean_orphans(
                removed,
                failed,
                freed,
                target,
            )
        )

    def _finish_vault_clean_orphans(self, removed_count: int, failed_count: int, freed_bytes: int, folder: str) -> None:
        self._close_vault_import_progress()
        self._refresh_vault_popup(folder)
        self._show_popup(
            self._tr("vault_title"),
            self._tr(
                "vault_clean_orphans_done",
                count=removed_count,
                failed=failed_count,
                size=format_size(freed_bytes),
            ),
        )

    def _migrate_vault_scope_to_v2(self, folder: str) -> None:
        folder = self._normalize_vault_folder(folder)
        items = [
            item
            for item in self._vault_items_under_folder(folder)
            if vault_item_succeeded(item) and not self._vault_item_is_v3(item)
        ]
        if not items:
            self._show_popup(self._tr("vault_title"), self._tr("vault_migrate_v2_none"))
            return
        total = len(items)
        self._show_vault_import_progress(total, folder=folder)
        self._update_vault_import_progress(0, total, self._tr("vault_migrate_v2_progress"))
        threading.Thread(target=self._migrate_vault_items_to_v2, args=(items, folder), daemon=True).start()

    def _migrate_vault_items_to_v2(self, items: list[dict], folder: str) -> None:
        migrated_count = 0
        failed_count = 0
        total = len(items)
        cancelled = False

        for index, item in enumerate(items, start=1):
            try:
                self._raise_if_vault_operation_cancelled()
            except _VaultOperationCancelled:
                cancelled = True
                break

            source_path = Path(str(item.get("path", "")))
            if not source_path.exists():
                failed_count += 1
                continue
            target_path = source_path.with_name(f"{source_path.stem}.dvlt3")
            temp_path = target_path.with_name(f"{target_path.name}.tmp")
            total_bytes = int(item.get("filesize_bytes", 0) or 0)
            last_emit_at = 0.0
            self._write_vault_migration_state(
                {
                    "folder": folder,
                    "index": index,
                    "total": total,
                    "item_id": str(item.get("id", "")),
                    "source": str(source_path),
                    "target": str(target_path),
                    "temp": str(temp_path),
                    "started_at": time.time(),
                }
            )

            def emit_progress(bytes_done: int, *, item_index: int = index) -> None:
                nonlocal last_emit_at
                self._raise_if_vault_operation_cancelled()
                now = time.monotonic()
                percent = int(round((bytes_done / max(total_bytes, 1)) * 100)) if total_bytes > 0 else 0
                percent = max(0, min(percent, 100))
                if now - last_emit_at < 0.35 and percent < 100:
                    return
                last_emit_at = now
                Clock.schedule_once(
                    lambda _dt, done=item_index, size=bytes_done, pct=percent: self._update_vault_import_progress(
                        done - 1,
                        total,
                        self._tr("vault_migrate_v2_bytes", size=format_size(size), percent=pct),
                    )
                )

            try:
                last_error: Exception | None = None
                for secret in VAULT_ENCRYPTION_SECRETS:
                    try:
                        convert_vault_file_to_v3(
                            source_path,
                            temp_path,
                            secret,
                            output_secret=VAULT_TRIGGER_CODE,
                            chunk_size=VAULT_V2_CHUNK_SIZE,
                            progress=emit_progress,
                        )
                        last_error = None
                        break
                    except _VaultOperationCancelled:
                        raise
                    except Exception as exc:  # noqa: BLE001
                        last_error = exc
                        self._delete_preview_file(temp_path)
                if last_error is not None:
                    raise last_error
                temp_path.replace(target_path)
                source_path.unlink()
                item["path"] = str(target_path)
                item["stored_name"] = target_path.name
                item["vault_format"] = "v3"
                migrated_count += 1
                Clock.schedule_once(
                    lambda _dt, done=index: self._update_vault_import_progress(
                        done,
                        total,
                        self._tr("vault_migrate_v2_progress"),
                    )
                )
            except _VaultOperationCancelled:
                cancelled = True
                self._delete_preview_file(temp_path)
                break
            except Exception as exc:  # noqa: BLE001
                print(f"[VAULT] v2 migration failed: {exc}")
                self._delete_preview_file(temp_path)
                failed_count += 1

        if migrated_count:
            self._save_vault_index()

        if cancelled:
            self._clear_vault_migration_state()
            Clock.schedule_once(lambda _dt, target=folder: self._finish_vault_operation_cancelled(target))
            return

        self._clear_vault_migration_state()

        Clock.schedule_once(
            lambda _dt, count=migrated_count, failed=failed_count, target=folder: self._finish_vault_migrate_v2(count, failed, target)
        )

    def _finish_vault_migrate_v2(self, migrated_count: int, failed_count: int, folder: str) -> None:
        self._close_vault_import_progress()
        self._refresh_vault_popup(folder)
        self._show_popup(
            self._tr("vault_title"),
            self._tr("vault_migrate_v2_done", count=migrated_count, failed=failed_count),
        )

    def _optimize_vault_video_previews(self, folder: str) -> None:
        folder = self._normalize_vault_folder(folder)
        items = [
            item
            for item in self._vault_items_under_folder(folder)
            if vault_item_succeeded(item)
            and self._vault_item_media_kind(item) == "video"
            and not self._cached_vault_video_thumbnail_path(item).exists()
        ]
        if not items:
            self._show_popup(self._tr("vault_title"), self._tr("vault_optimize_previews_none"))
            return
        total = len(items)
        self._show_vault_import_progress(total, folder=folder)
        self._update_vault_import_progress(0, total, self._tr("vault_optimize_previews_progress"))
        threading.Thread(target=self._optimize_vault_video_previews_worker, args=(items, folder), daemon=True).start()

    def _optimize_vault_video_previews_worker(self, items: list[dict], folder: str) -> None:
        created_count = 0
        skipped_count = 0
        failed_count = 0
        cancelled = False
        total = len(items)

        for index, item in enumerate(items, start=1):
            try:
                self._raise_if_vault_operation_cancelled()
            except _VaultOperationCancelled:
                cancelled = True
                break

            thumbnail_path = self._cached_vault_video_thumbnail_path(item)
            try:
                if thumbnail_path.exists():
                    skipped_count += 1
                elif self._ensure_vault_video_thumbnail(item, allow_full_fallback=True):
                    created_count += 1
                else:
                    failed_count += 1
            except Exception as exc:  # noqa: BLE001
                print(f"[VAULT] optimize previews failed: {exc}")
                failed_count += 1

            Clock.schedule_once(
                lambda _dt, done=index, total_count=total: self._update_vault_import_progress(
                    done,
                    total_count,
                    self._tr("vault_optimize_previews_progress"),
                )
            )

        if cancelled:
            Clock.schedule_once(lambda _dt, target=folder: self._finish_vault_operation_cancelled(target))
            return

        Clock.schedule_once(
            lambda _dt, created=created_count, skipped=skipped_count, failed=failed_count, target=folder: (
                self._finish_vault_optimize_previews(created, skipped, failed, target)
            )
        )

    def _finish_vault_optimize_previews(self, created_count: int, skipped_count: int, failed_count: int, folder: str) -> None:
        self._close_vault_import_progress()
        self._refresh_vault_popup(folder)
        self._show_popup(
            self._tr("vault_title"),
            self._tr(
                "vault_optimize_previews_done",
                count=created_count,
                skipped=skipped_count,
                failed=failed_count,
            ),
        )

    def _export_vault_scope(self, folder: str) -> None:
        folder = self._normalize_vault_folder(folder)
        items = [item for item in self._vault_items_under_folder(folder) if vault_item_succeeded(item)]
        if not items:
            self._show_popup(self._tr("vault_title"), self._tr("vault_export_all_empty"))
            return
        total = len(items)
        self._show_vault_import_progress(total, folder=folder)
        self._update_vault_import_progress(0, total, self._tr("vault_export_all_progress"))
        threading.Thread(target=self._export_vault_items, args=(items, folder), daemon=True).start()

    def _export_vault_item_to_public(self, vault_item: dict, *, progress=None, verify_progress=None) -> dict:
        preview_path = self._materialize_vault_item(vault_item, progress=progress, verify_progress=verify_progress)
        published = self._publish_file_to_public_downloads(
            preview_path,
            selected_format=str(vault_item.get("selected_format", "Best")),
        )
        if not publish_result_succeeded(published):
            self._delete_preview_file(preview_path)
            raise OSError("Vault export failed.")
        return published

    @staticmethod
    def _build_vault_export_history_entry(vault_item: dict, published: dict) -> dict:
        return {
            "title": str(vault_item.get("title", "file")),
            "ext": str(vault_item.get("ext", "bin")),
            "filesize": str(vault_item.get("filesize", "?")),
            "platform": str(vault_item.get("platform", "Vault")),
            "path": str(published.get("path", "")),
            "uri": str(published.get("uri", "")),
            "mime": str(published.get("mime", vault_item.get("mime", ""))),
            "folder_kind": str(published.get("folder_kind", "downloads")),
        }

    def _export_vault_items(self, items: list[dict], folder: str) -> None:
        history_entries: list[dict] = []
        removed_ids: set[str] = set()
        failed_count = 0
        total = len(items)
        cancelled = False
        for index, item in enumerate(items, start=1):
            try:
                self._raise_if_vault_operation_cancelled()
            except _VaultOperationCancelled:
                cancelled = True
                break
            Clock.schedule_once(
                lambda _dt, done=index, total_count=total: self._update_vault_import_progress(
                    done,
                    total_count,
                    self._tr("vault_export_all_progress"),
                )
            )
            try:
                published = self._export_vault_item_to_public(item)
                stored_path = Path(str(item.get("path", "")))
                if stored_path.exists():
                    stored_path.unlink()
                self._delete_vault_item_preview_cache(item)
                removed_ids.add(str(item.get("id", "")))
                history_entries.append(self._build_vault_export_history_entry(item, published))
            except _VaultOperationCancelled:
                cancelled = True
                break
            except Exception as exc:  # noqa: BLE001
                print(f"[VAULT] export all item failed: {exc}")
                failed_count += 1

        if removed_ids:
            self._vault_index = [item for item in self._vault_index if str(item.get("id", "")) not in removed_ids]
            self._save_vault_index()

        if cancelled:
            if history_entries:
                self._history.extend(history_entries)
                self._history = self._history[-MAX_HISTORY:]
                save_history(self._history, self._history_file)
                Clock.schedule_once(lambda _dt: self._refresh_history_text())
            Clock.schedule_once(lambda _dt, target=folder: self._finish_vault_operation_cancelled(target))
            return

        Clock.schedule_once(
            lambda _dt, exported=len(history_entries), failed=failed_count, entries=history_entries, target=folder: self._finish_vault_export_all(
                exported,
                failed,
                entries,
                target,
            )
        )

    def _finish_vault_export_all(self, exported_count: int, failed_count: int, history_entries: list[dict], folder: str) -> None:
        self._close_vault_import_progress()
        if history_entries:
            self._history.extend(history_entries)
            self._history = self._history[-MAX_HISTORY:]
            save_history(self._history, self._history_file)
            self._refresh_history_text()
        self._refresh_vault_popup(folder)
        self._show_popup(
            self._tr("vault_title"),
            self._tr("vault_export_all_done", count=exported_count, failed=failed_count),
        )

    def _export_vault_item(self, vault_item: dict, popup: Popup) -> None:
        target_id = str(vault_item.get("id", ""))
        current_item = next((item for item in self._vault_index if str(item.get("id", "")) == target_id), None)
        if current_item is None:
            popup.dismiss()
            Clock.schedule_once(lambda _dt: self._refresh_vault_popup(str(vault_item.get("vault_folder", ""))))
            return
        folder = str(current_item.get("vault_folder", ""))
        if popup is not self._active_vault_popup:
            popup.dismiss()
        self._show_vault_import_progress(100, folder=folder)
        self._update_vault_import_progress(0, 100, self._tr("vault_export_progress_preparing"))
        threading.Thread(target=self._export_single_vault_item, args=(dict(current_item), folder, popup is self._active_vault_popup), daemon=True).start()

    def _export_single_vault_item(self, current_item: dict, folder: str, rebuild_active_popup: bool) -> None:
        total_bytes = int(current_item.get("filesize_bytes", 0) or 0)
        last_emit_at = 0.0

        def emit_progress(message_key: str, bytes_done: int) -> None:
            nonlocal last_emit_at
            now = time.monotonic()
            percent = int(round((bytes_done / max(total_bytes, 1)) * 100)) if total_bytes > 0 else 0
            percent = max(0, min(percent, 100))
            if now - last_emit_at < 0.35 and percent < 100:
                return
            last_emit_at = now
            Clock.schedule_once(
                lambda _dt, key=message_key, pct=percent, done=bytes_done: self._update_vault_import_progress(
                    pct,
                    100,
                    self._tr(key, size=format_size(done), percent=pct),
                )
            )

        def verify_progress(bytes_done: int) -> None:
            emit_progress("vault_export_progress_verifying", bytes_done)

        def progress(bytes_done: int) -> None:
            emit_progress("vault_export_progress_bytes", bytes_done)

        try:
            published = self._export_vault_item_to_public(current_item, progress=progress, verify_progress=verify_progress)
        except _VaultOperationCancelled:
            Clock.schedule_once(lambda _dt, target=folder: self._finish_vault_operation_cancelled(target))
            return
        except Exception as exc:  # noqa: BLE001
            Clock.schedule_once(
                lambda _dt, error=exc: (
                    self._close_vault_import_progress(),
                    self._show_popup(self._tr("vault_title"), self._friendly_error_message(error)),
                )
            )
            return

        if not self._remove_vault_item(current_item):
            Clock.schedule_once(
                lambda _dt: (
                    self._close_vault_import_progress(),
                    self._show_popup(self._tr("vault_title"), self._tr("vault_delete_failed")),
                )
            )
            return

        history_entry = self._build_vault_export_history_entry(current_item, published)
        Clock.schedule_once(
            lambda _dt, entry=history_entry, item=current_item, target=folder, rebuild=rebuild_active_popup: self._finish_single_vault_export(
                entry,
                item,
                target,
                rebuild,
            )
        )

    def _finish_single_vault_export(self, history_entry: dict, current_item: dict, folder: str, rebuild_active_popup: bool) -> None:
        self._close_vault_import_progress()
        self._append_history(history_entry)
        self._refresh_history_text()
        if rebuild_active_popup and self._active_vault_popup is not None:
            self._dismiss_vault_popup_for_rebuild(self._active_vault_popup)
        Clock.schedule_once(lambda _dt, target=folder: self._refresh_vault_popup(target))
        self._set_status(
            self._tr("vault_export_success", title=current_item.get("title", "file")),
            stage_key="status_stage_saved",
            hint=self._tr("status_hint_saved"),
        )

    def _delete_vault_item(self, vault_item: dict, card_widget: BoxLayout) -> None:
        target_id = str(vault_item.get("id", ""))
        if not target_id:
            self._show_popup(self._tr("vault_title"), self._tr("vault_delete_failed"))
            return

        now = time.monotonic()
        previous_count, expires_at = self._vault_delete_taps.get(target_id, (0, 0.0))
        count = previous_count + 1 if now <= expires_at else 1
        if count < 3:
            self._vault_delete_taps[target_id] = (count, now + 2.4)
            self._extend_vault_session()
            return

        self._vault_delete_taps.pop(target_id, None)
        if not self._remove_vault_item(vault_item):
            self._show_popup(self._tr("vault_title"), self._tr("vault_delete_failed"))
            return

        parent = card_widget.parent
        if parent is not None:
            parent.remove_widget(card_widget)
        self._refresh_history_text()

    def _remove_vault_item(self, vault_item: dict) -> bool:
        stored_path = Path(str(vault_item.get("path", "")))
        try:
            if stored_path.exists():
                stored_path.unlink()
            self._delete_vault_item_preview_cache(vault_item)
        except OSError:
            return False

        target_id = str(vault_item.get("id", ""))
        self._vault_index = [item for item in self._vault_index if str(item.get("id", "")) != target_id]
        self._save_vault_index()
        return True

    def _delete_vault_item_preview_cache(self, vault_item: dict) -> None:
        for cached_path in (
            self._cached_vault_media_path(vault_item),
            self._cached_vault_image_thumbnail_path(vault_item),
            self._cached_vault_video_thumbnail_path(vault_item),
            self._cached_vault_partial_video_path(vault_item),
        ):
            self._delete_preview_file(cached_path)

    @staticmethod
    def _delete_preview_file(preview_path: Path) -> None:
        try:
            preview_path.unlink()
        except OSError:
            pass

    def _set_status(self, text: str, *, stage_key: str | None = None, hint: str | None = None) -> None:
        if stage_key is not None:
            self._root.status_stage_text = self._tr(stage_key)
        self._root.status_text = text
        if hint is not None:
            self._root.status_hint_text = hint

    def _publish_downloads(self, info: dict, *, selected_format: str) -> list[dict]:
        published_paths: list[dict] = []
        for source_path in self._collect_downloaded_files(info):
            published_item = self._publish_file_to_public_downloads(source_path, selected_format=selected_format)
            if publish_result_succeeded(published_item):
                published_paths.append(published_item)
        return published_paths

    @staticmethod
    def _collect_downloaded_files(info: dict) -> list[Path]:
        candidates: list[Path] = []
        seen: set[str] = set()

        def add_candidate(value: object) -> None:
            if not value:
                return
            try:
                candidate = Path(str(value))
            except (TypeError, ValueError):
                return
            if not candidate.exists():
                return
            key = str(candidate)
            if key in seen:
                return
            seen.add(key)
            candidates.append(candidate)

        for item in info.get("requested_downloads") or []:
            if isinstance(item, dict):
                add_candidate(item.get("filepath"))
                add_candidate(item.get("_filename"))
        add_candidate(info.get("filepath"))
        add_candidate(info.get("_filename"))
        # Instagram carousels and multi-video Facebook posts come back as a
        # playlist: the downloaded files live on each entry, not the top level.
        for entry in info.get("entries") or []:
            if isinstance(entry, dict):
                for path in DownloadAndroidApp._collect_downloaded_files(entry):
                    add_candidate(path)
        return candidates

    def _publish_file_to_public_downloads(self, source_path: Path, *, selected_format: str) -> dict:
        try:
            import traceback
            from jnius import autoclass

            PythonActivity = autoclass("org.kivy.android.PythonActivity")
            ContentValues = autoclass("android.content.ContentValues")
            Environment = autoclass("android.os.Environment")
            MediaStoreAudioMedia = autoclass("android.provider.MediaStore$Audio$Media")
            MediaStoreDownloads = autoclass("android.provider.MediaStore$Downloads")
            MediaColumns = autoclass("android.provider.MediaStore$MediaColumns")
            BuildVersion = autoclass("android.os.Build$VERSION")

            resolver = PythonActivity.mActivity.getContentResolver()
            mime_type = self._guess_publish_mime_type(source_path, selected_format=selected_format)
            is_audio = selected_format.startswith("Audio only") or mime_type.startswith("audio/")
            relative_path = "Download/DownloadVisual"
            destination_uri = MediaStoreDownloads.EXTERNAL_CONTENT_URI
            public_dir = self._public_download_dir
            folder_kind = "downloads"
            if is_audio:
                relative_path = f"{Environment.DIRECTORY_MUSIC}/DownloadVisual"
                destination_uri = MediaStoreAudioMedia.EXTERNAL_CONTENT_URI
                public_dir = self._public_music_dir
                folder_kind = "music"

            values = ContentValues()
            values.put(MediaColumns.DISPLAY_NAME, source_path.name)
            values.put(MediaColumns.MIME_TYPE, mime_type)
            if BuildVersion.SDK_INT >= 29:
                values.put(MediaColumns.RELATIVE_PATH, relative_path)

            uri = resolver.insert(destination_uri, values)
            if uri is None:
                print("[ERROR  ] Media publish failed: resolver.insert returned None")
                return {"ok": False, "path": "", "uri": "", "mime": mime_type, "folder_kind": folder_kind}

            parcel = resolver.openFileDescriptor(uri, "w")
            if parcel is None:
                print("[ERROR  ] Media publish failed: resolver.openFileDescriptor returned None")
                return {"ok": False, "path": "", "uri": "", "mime": mime_type, "folder_kind": folder_kind}

            try:
                fd = parcel.detachFd()
                with source_path.open("rb") as source_file, os.fdopen(fd, "wb") as output_file:
                    shutil.copyfileobj(source_file, output_file)
            finally:
                try:
                    parcel.close()
                except Exception:
                    pass

            try:
                source_path.unlink()
            except OSError:
                pass

            return {
                "ok": True,
                "path": f"{public_dir}/{source_path.name}",
                "uri": self._android_uri_to_string(uri),
                "mime": mime_type,
                "folder_kind": folder_kind,
            }
        except Exception:
            print("[ERROR  ] Media publish failed")
            print(traceback.format_exc().rstrip())
            return {"ok": False, "path": "", "uri": "", "mime": "", "folder_kind": "downloads"}

    @staticmethod
    def _guess_publish_mime_type(source_path: Path, *, selected_format: str) -> str:
        mime_type = mimetypes.guess_type(source_path.name)[0]
        if mime_type and not (selected_format.startswith("Audio only") and mime_type.startswith("video/")):
            return mime_type

        suffix = source_path.suffix.lower()
        if selected_format.startswith("Audio only"):
            extension_map = {
                ".m4a": "audio/mp4",
                ".mp3": "audio/mpeg",
                ".opus": "audio/ogg",
                ".oga": "audio/ogg",
                ".ogg": "audio/ogg",
                ".weba": "audio/webm",
                ".webm": "audio/webm",
                ".aac": "audio/aac",
                ".wav": "audio/wav",
                ".flac": "audio/flac",
            }
            return extension_map.get(suffix, "audio/*")
        return mime_type or "application/octet-stream"

    def _friendly_error_message(self, exc: Exception) -> str:
        message = str(exc).lower()
        if "unsupported url" in message or "unsupported" in message:
            return self._tr("error_need_public_post")
        if "private" in message or "login" in message or "sign in" in message:
            return self._tr("error_private_or_login")
        # Server hangs up at a fixed byte count (e.g. filestore "response_limit"); retrying never helps.
        if "more expected" in message or "incompleteread" in message:
            return self._tr("error_server_truncated")
        if "timed out" in message or "connection" in message or "proxy" in message or "network" in message:
            return self._tr("error_connection")
        if "unable to extract" in message or "extractor" in message:
            return self._tr("error_link_changed")
        if "too many requests" in message or "rate limit" in message or "429" in message:
            return self._tr("error_rate_limited")
        if "not found" in message or "404" in message or "unavailable" in message:
            return self._tr("error_not_found")
        # Show yt-dlp's own reason too, or "sometimes it fails" has no clue.
        reason = re.sub(r"\x1b\[[0-9;]*m|^error:\s*", "", str(exc).strip(), flags=re.I).split(";", 1)[0]
        generic = self._tr("error_download_generic")
        return f"{generic}\n\n{reason[:160]}" if reason else generic

    def open_latest_file(self) -> None:
        item = self._latest_history_item()
        if item is None:
            self._show_popup(self._tr("action_unavailable_title"), self._tr("action_unavailable_message"))
            return
        if not self._open_history_item(item):
            self._show_popup(self._tr("file_open_failed_title"), self._tr("file_open_failed_message"))

    def share_latest_file(self) -> None:
        item = self._latest_history_item()
        if item is None:
            self._show_popup(self._tr("action_unavailable_title"), self._tr("action_unavailable_message"))
            return
        if not self._share_history_item(item):
            self._show_popup(self._tr("share_failed_title"), self._tr("share_failed_message"))

    def show_latest_folder(self) -> None:
        item = self._latest_history_item()
        if item is None:
            self._show_popup(self._tr("action_unavailable_title"), self._tr("action_unavailable_message"))
            return
        self._open_public_folder(self._history_folder_kind(item))

    def remove_latest_history_item(self) -> None:
        if not self._history:
            self._show_popup(self._tr("action_unavailable_title"), self._tr("action_unavailable_message"))
            return
        self._history.pop()
        save_history(self._history, self._history_file)
        self._refresh_history_text()
        self._set_status(
            self._tr("history_removed"),
            stage_key="status_stage_ready",
            hint=self._tr("status_hint_ready"),
        )

    def open_downloads_folder(self) -> None:
        self._open_public_folder("downloads")

    def open_music_folder(self) -> None:
        self._open_public_folder("music")

    def _latest_history_item(self) -> dict | None:
        if not self._history:
            return None
        return self._history[-1]

    def _history_folder_kind(self, item: dict) -> str:
        folder_kind = str(item.get("folder_kind", "")).lower()
        if folder_kind in {"downloads", "music"}:
            return folder_kind
        if folder_kind == "vault":
            return "vault" if self._vault_enabled else "downloads"
        mime = str(item.get("mime", "")).lower()
        if mime.startswith("audio/"):
            return "music"
        return "music" if str(item.get("ext", "")).lower() in {"mp3", "m4a", "aac", "wav", "flac", "ogg", "opus"} else "downloads"

    def _open_history_item(self, item: dict) -> bool:
        uri_value = str(item.get("uri", "")).strip()
        if not uri_value:
            return False
        try:
            from jnius import autoclass

            PythonActivity = autoclass("org.kivy.android.PythonActivity")
            Intent = autoclass("android.content.Intent")
            Uri = autoclass("android.net.Uri")

            intent = Intent(Intent.ACTION_VIEW)
            intent.setDataAndType(Uri.parse(uri_value), str(item.get("mime", "")) or "*/*")
            intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
            intent.addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
            PythonActivity.mActivity.startActivity(intent)
            self._set_status(
                self._tr("file_opened", title=item.get("title", "file")),
                stage_key="status_stage_saved",
                hint=self._tr("status_hint_saved"),
            )
            return True
        except Exception:
            return False

    def _share_history_item(self, item: dict) -> bool:
        uri_value = str(item.get("uri", "")).strip()
        if not uri_value:
            return False
        try:
            from jnius import autoclass

            PythonActivity = autoclass("org.kivy.android.PythonActivity")
            Intent = autoclass("android.content.Intent")
            Uri = autoclass("android.net.Uri")

            share_intent = Intent(Intent.ACTION_SEND)
            share_intent.putExtra(Intent.EXTRA_STREAM, Uri.parse(uri_value))
            share_intent.setType(str(item.get("mime", "")) or "*/*")
            share_intent.addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
            share_intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
            PythonActivity.mActivity.startActivity(share_intent)
            self._set_status(
                self._tr("share_sheet_opened", title=item.get("title", "file")),
                stage_key="status_stage_saved",
                hint=self._tr("status_hint_saved"),
            )
            return True
        except Exception:
            return False

    def _open_public_folder(self, folder_kind: str) -> None:
        if folder_kind == "vault":
            if not self._vault_enabled:
                folder_kind = "downloads"
            else:
                self._open_vault()
                return
        folder_label = self._tr("downloads_folder_name" if folder_kind == "downloads" else "music_folder_name")
        folder_path = self._public_download_dir if folder_kind == "downloads" else self._public_music_dir
        try:
            from jnius import autoclass

            PythonActivity = autoclass("org.kivy.android.PythonActivity")
            Intent = autoclass("android.content.Intent")
            Uri = autoclass("android.net.Uri")

            target = "primary:Download/DownloadVisual" if folder_kind == "downloads" else "primary:Music/DownloadVisual"
            uri = Uri.parse(
                f"content://com.android.externalstorage.documents/document/{quote(target, safe='')}"
            )
            intent = Intent(Intent.ACTION_VIEW)
            intent.setDataAndType(uri, "vnd.android.document/directory")
            intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
            intent.addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
            PythonActivity.mActivity.startActivity(intent)
            self._set_status(
                self._tr("folder_opened", folder=folder_label),
                stage_key="status_stage_saved",
                hint=self._tr("status_hint_saved"),
            )
        except Exception:
            self._show_popup(
                self._tr("folder_open_failed_title"),
                self._tr("folder_open_failed_message", path=folder_path),
            )

    def _show_popup(self, title: str, message: str, on_dismiss: object | None = None) -> None:
        content = BoxLayout(orientation="vertical", padding=dp(12), spacing=dp(12))
        scroll = ScrollView(size_hint=(1, 1), do_scroll_x=False, bar_width=dp(4))
        message_label = Label(text=message, halign="left", valign="top", size_hint_y=None)
        message_label.bind(
            width=lambda instance, value: setattr(instance, "text_size", (value, None)),
            texture_size=lambda instance, value: setattr(instance, "height", value[1] + dp(16)),
        )
        scroll.add_widget(message_label)
        content.add_widget(scroll)
        close_button = Button(text=self._tr("ok"), size_hint_y=None, height=dp(44))
        content.add_widget(close_button)

        popup = Popup(title=title, content=content, size_hint=(0.92, 0.64))
        close_button.bind(on_release=lambda *_args: popup.dismiss())
        if callable(on_dismiss):
            popup.bind(on_dismiss=lambda *_args: on_dismiss())
        popup.open()

    @staticmethod
    def _request_android_permissions() -> None:
        try:
            from android.permissions import Permission, request_permissions

            request_permissions([Permission.INTERNET])
        except Exception:
            pass

    def _resolve_android_ffmpeg_location(self) -> Path | None:
        native_location = self._resolve_native_library_ffmpeg()
        if native_location is not None:
            return native_location

        bundled_location = self._extract_bundled_android_ffmpeg()
        if bundled_location is not None:
            return bundled_location
        return detect_ffmpeg_location()

    def _configure_android_runtime_env(self, ffmpeg_location: Path | None) -> None:
        native_library_dir = self._get_android_native_library_dir()
        if native_library_dir is not None:
            self._prepend_env_path("LD_LIBRARY_PATH", str(native_library_dir))

        if ffmpeg_location is not None:
            ffmpeg_env_location = str(ffmpeg_location.parent if ffmpeg_location.is_file() else ffmpeg_location)
            self._prepend_env_path("PATH", ffmpeg_env_location)
            os.environ["FFMPEG_LOCATION"] = str(ffmpeg_location)

    @staticmethod
    def _configure_android_mp3_encoder(ffmpeg_location: Path | None) -> None:
        if ffmpeg_location is None:
            return

        try:
            from yt_dlp.postprocessor.ffmpeg import ACODECS
        except Exception:
            return

        current_mapping = ACODECS.get("mp3")
        if current_mapping == ("mp3", "libshine", ()):
            return

        # Android builds in this app package FFmpeg with libshine for MP3
        # encoding. yt-dlp defaults to libmp3lame, so force the encoder mapping
        # at app startup instead of depending on post-install patching.
        ACODECS["mp3"] = ("mp3", "libshine", ())

    def _resolve_native_library_ffmpeg(self) -> Path | None:
        native_library_dir = self._get_android_native_library_dir()
        if native_library_dir is None:
            return None

        ffmpeg_binary = native_library_dir / "libffmpeg.so"
        ffprobe_binary = native_library_dir / "libffprobe.so"
        if ffmpeg_binary.exists() and ffprobe_binary.exists():
            return ffmpeg_binary
        return None

    def _extract_bundled_android_ffmpeg(self) -> Path | None:
        source_root = ROOT / "android_bins"
        if not source_root.exists():
            return None

        for abi in self._get_android_supported_abis():
            abi_dir = source_root / abi
            ffmpeg_source = abi_dir / "ffmpeg.bin"
            ffprobe_source = abi_dir / "ffprobe.bin"
            if not ffmpeg_source.exists() or not ffprobe_source.exists():
                continue

            target_dir = Path(self.user_data_dir) / "ffmpeg" / abi
            target_dir.mkdir(parents=True, exist_ok=True)
            ffmpeg_target = target_dir / "ffmpeg"
            ffprobe_target = target_dir / "ffprobe"
            shutil.copyfile(ffmpeg_source, ffmpeg_target)
            shutil.copyfile(ffprobe_source, ffprobe_target)
            os.chmod(ffmpeg_target, 0o755)
            os.chmod(ffprobe_target, 0o755)
            return target_dir

        return None

    @staticmethod
    def _prepend_env_path(key: str, value: str) -> None:
        current = os.environ.get(key, "")
        parts = [part for part in current.split(os.pathsep) if part]
        if value in parts:
            return
        os.environ[key] = os.pathsep.join([value, *parts]) if parts else value

    @staticmethod
    def _get_android_supported_abis() -> list[str]:
        try:
            from jnius import autoclass

            Build = autoclass("android.os.Build")
            supported = [str(abi) for abi in Build.SUPPORTED_ABIS]
            if supported:
                return supported
        except Exception:
            pass
        return ["arm64-v8a", "armeabi-v7a"]

    @staticmethod
    def _get_android_native_library_dir() -> Path | None:
        try:
            from jnius import autoclass

            PythonActivity = autoclass("org.kivy.android.PythonActivity")
            native_library_dir = PythonActivity.mActivity.getApplicationInfo().nativeLibraryDir
            if native_library_dir:
                return Path(str(native_library_dir))
        except Exception:
            pass
        return None

    def _resolve_android_download_dir(self) -> Path:
        fallback = Path(self.user_data_dir) / "downloads"
        try:
            from jnius import autoclass

            PythonActivity = autoclass("org.kivy.android.PythonActivity")
            Environment = autoclass("android.os.Environment")
            current_activity = PythonActivity.mActivity
            external_dir = current_activity.getExternalFilesDir(Environment.DIRECTORY_DOWNLOADS)
            if external_dir is not None:
                return Path(str(external_dir.getAbsolutePath())) / "DownloadVisual"
        except Exception:
            pass
        return fallback

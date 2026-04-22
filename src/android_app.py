from __future__ import annotations

import json
import mimetypes
import os
import re
import shutil
import subprocess
import threading
from pathlib import Path
from urllib.parse import quote

import yt_dlp
from kivy.app import App
from kivy.clock import Clock
from kivy.lang import Builder
from kivy.metrics import dp
from kivy.properties import BooleanProperty, StringProperty
from kivy.utils import get_color_from_hex
from kivy.uix.button import Button
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.label import Label
from kivy.uix.popup import Popup
from kivy.uix.scrollview import ScrollView

try:
    from download_core import (
        MAX_HISTORY,
        build_yt_dlp_options,
        detect_ffmpeg_location,
        format_size,
        get_available_formats,
        guess_platform,
        is_valid_url,
        load_history,
        normalize_url,
        save_history,
    )
    from i18n import Localizer
except ImportError:
    from src.download_core import (
        MAX_HISTORY,
        build_yt_dlp_options,
        detect_ffmpeg_location,
        format_size,
        get_available_formats,
        guess_platform,
        is_valid_url,
        load_history,
        normalize_url,
        save_history,
    )
    from src.i18n import Localizer


ROOT = Path(__file__).resolve().parent.parent


KV = """
#:import dp kivy.metrics.dp
#:import get_color_from_hex kivy.utils.get_color_from_hex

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

                    Button:
                        text: root.best_format_label + (root.selected_suffix if root.selected_format == "Best" else "")
                        size_hint_y: None
                        height: dp(44)
                        background_normal: ""
                        color: get_color_from_hex("#1f2b54")
                        background_color: get_color_from_hex("#cfd8ff" if root.selected_format == "Best" else "#eef2ff")
                        on_release: root.selected_format = "Best"

                    Button:
                        text: root.audio_format_button_label + (root.selected_suffix if root.selected_format == root.audio_format_key else "")
                        size_hint_y: None
                        height: dp(44)
                        background_normal: ""
                        color: get_color_from_hex("#1f2b54")
                        background_color: get_color_from_hex("#cfd8ff" if root.selected_format == root.audio_format_key else "#eef2ff")
                        on_release: root.selected_format = root.audio_format_key

                    Button:
                        text: root.video_720_label + (root.selected_suffix if root.selected_format == "Video <= 720p" else "")
                        size_hint_y: None
                        height: dp(44)
                        background_normal: ""
                        color: get_color_from_hex("#1f2b54")
                        background_color: get_color_from_hex("#cfd8ff" if root.selected_format == "Video <= 720p" else "#eef2ff")
                        on_release: root.selected_format = "Video <= 720p"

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
    video_720_label = StringProperty("")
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
        self._settings_file = Path(self.user_data_dir) / "settings_android.json"
        self._settings = self._load_settings()
        self._language_preference = str(self._settings.get("language", "auto"))
        self._i18n = self._build_localizer()
        self._queue_entries: list[dict] = []
        self._item_counter = 0
        self._active_item_id: str | None = None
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
        self._available_formats = get_available_formats(ffmpeg_available=self._ffmpeg_location is not None)

        Builder.load_string(KV)
        root = RootView()
        mascot_path = self._ui_asset_path("cinnamoroll_ref.jpg")
        if mascot_path.exists():
            root.mascot_source = str(mascot_path)
        root.selected_format = self._available_formats[0]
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
        self._root.video_720_label = self._tr("format_720p")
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
        about_hint = Label(
            text=self._tr("settings_about_hint"),
            size_hint_y=None,
            height=dp(18),
            color=get_color_from_hex("#6b78a6"),
            halign="left",
            valign="middle",
            font_size="12sp",
        )
        about_hint.bind(size=lambda instance, value: setattr(instance, "text_size", value))
        body.add_widget(about_hint)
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

    def _on_url_text_changed(self, _instance: object, text: str) -> None:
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
                match = re.search(r"https?://\S+", value)
                if not match:
                    continue
                candidate = match.group(0).rstrip(")")
                if is_valid_url(candidate):
                    return candidate
        except Exception:
            return ""
        return ""

    def add_to_queue(self) -> None:
        url = self._root.ids.url_input.text.strip()
        if not url:
            self._show_popup(self._tr("input_required_title"), self._tr("input_required_message"))
            return
        if not is_valid_url(url):
            self._show_popup(self._tr("invalid_url_title"), self._tr("invalid_url_message"))
            return

        try:
            cleaned = normalize_url(url)
        except ValueError as exc:
            self._show_popup(self._tr("unsupported_link_title"), self._friendly_error_message(exc))
            return

        entry = {
            "id": f"item_{self._item_counter}",
            "url": cleaned,
            "title": "",
            "platform": guess_platform(cleaned),
            "status": "Pending",
        }
        self._item_counter += 1
        self._queue_entries.append(entry)
        self._root.ids.url_input.text = ""
        self._refresh_queue_text()
        self._set_status(
            self._tr("queued_platform", platform=entry["platform"]),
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
        if self._available_formats:
            self._root.selected_format = self._available_formats[0]
        self._refresh_queue_text()
        self._refresh_detected_platform_text("")
        self._set_status(
            self._tr("draft_cleared"),
            stage_key="status_stage_ready",
            hint=self._tr("status_hint_ready"),
        )

    def download_now(self) -> None:
        before_count = len(self._queue_entries)
        if self._root.ids.url_input.text.strip():
            self.add_to_queue()
            if len(self._queue_entries) == before_count:
                return
        self.start_queue()

    def start_queue(self) -> None:
        pending = [entry for entry in self._queue_entries if entry["status"] == "Pending"]
        if not pending:
            self._show_popup(self._tr("no_pending_items_title"), self._tr("no_pending_items_message"))
            return

        self._root.is_downloading = True
        self._set_status(
            self._tr("download_started", count=len(pending)),
            stage_key="status_stage_queue",
            hint=self._tr("status_hint_downloading"),
        )
        threading.Thread(target=self._process_queue, daemon=True).start()

    def _process_queue(self) -> None:
        selected_format = self._root.selected_format
        if selected_format not in self._available_formats:
            selected_format = self._available_formats[0]

        for entry in self._queue_entries:
            if entry["status"] != "Pending":
                continue

            self._active_item_id = entry["id"]
            self._schedule_entry_update(entry["id"], status="Starting")
            try:
                options = build_yt_dlp_options(
                    download_dir=self._download_dir,
                    selected_format=selected_format,
                    platform=entry.get("platform"),
                    proxy_value=None,
                    ffmpeg_location=self._ffmpeg_location,
                )
                options["progress_hooks"] = [self._progress_hook]
                options["logger"] = self._logger
                options["quiet"] = True
                options["no_warnings"] = True
                with yt_dlp.YoutubeDL(options) as ydl:
                    info = ydl.extract_info(entry["url"], download=True)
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
                published_items = self._publish_downloads(info, selected_format=selected_format)
                default_public_dir = self._public_music_dir if selected_format.startswith("Audio only") else self._public_download_dir
                saved_location = published_items[0]["path"] if published_items else default_public_dir
                final_name = info.get("title", entry["url"])
                final_ext = info.get("ext", "")
                final_size = format_size(info.get("filesize"))
                primary_item = published_items[0] if published_items else {}
                if published_items:
                    final_path = Path(str(primary_item.get("path", "")))
                    final_name = final_path.stem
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
            for entry in self._queue_entries:
                if entry["id"] != item_id:
                    continue
                if name is not None:
                    entry["title"] = name
                if status is not None:
                    entry["status"] = status
                break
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
            "Audio only (.mp3)": self._tr("format_audio_mp3"),
            "Audio only": self._tr("format_audio_only"),
            "Video <= 720p": self._tr("format_720p"),
        }
        hint_map = {
            "Best": self._tr("hint_best"),
            "Audio only (.mp3)": self._tr("hint_audio_mp3"),
            "Audio only": self._tr("hint_audio_only"),
            "Video <= 720p": self._tr("hint_720p"),
        }
        selected = self._root.selected_format
        self._root.selected_format_label = label_map.get(selected, selected)
        self._root.audio_format_button_label = label_map.get(self._root.audio_format_key, self._root.audio_format_key)
        self._root.format_hint_text = hint_map.get(selected, "")

    def _set_status(self, text: str, *, stage_key: str | None = None, hint: str | None = None) -> None:
        if stage_key is not None:
            self._root.status_stage_text = self._tr(stage_key)
        self._root.status_text = text
        if hint is not None:
            self._root.status_hint_text = hint

    def _publish_downloads(self, info: dict, *, selected_format: str) -> list[dict]:
        published_paths: list[dict] = []
        for source_path in self._collect_downloaded_files(info):
            published_paths.append(
                self._publish_file_to_public_downloads(source_path, selected_format=selected_format)
            )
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
        return candidates

    def _publish_file_to_public_downloads(self, source_path: Path, *, selected_format: str) -> dict:
        fallback_path = str(source_path)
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
                return {"path": fallback_path, "uri": "", "mime": mime_type, "folder_kind": folder_kind}

            parcel = resolver.openFileDescriptor(uri, "w")
            if parcel is None:
                print("[ERROR  ] Media publish failed: resolver.openFileDescriptor returned None")
                return {"path": fallback_path, "uri": "", "mime": mime_type, "folder_kind": folder_kind}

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
                "path": f"{public_dir}/{source_path.name}",
                "uri": str(uri),
                "mime": mime_type,
                "folder_kind": folder_kind,
            }
        except Exception:
            print("[ERROR  ] Media publish failed")
            print(traceback.format_exc().rstrip())
            return {"path": fallback_path, "uri": "", "mime": "", "folder_kind": "downloads"}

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
        if "timed out" in message or "connection" in message or "proxy" in message or "network" in message:
            return self._tr("error_connection")
        if "unable to extract" in message or "extractor" in message:
            return self._tr("error_link_changed")
        if "too many requests" in message or "rate limit" in message or "429" in message:
            return self._tr("error_rate_limited")
        if "not found" in message or "404" in message or "unavailable" in message:
            return self._tr("error_not_found")
        return self._tr("error_download_generic")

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

    @staticmethod
    def _history_folder_kind(item: dict) -> str:
        folder_kind = str(item.get("folder_kind", "")).lower()
        if folder_kind in {"downloads", "music"}:
            return folder_kind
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
            chooser = Intent.createChooser(share_intent, self._tr("share_file"))
            chooser.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
            PythonActivity.mActivity.startActivity(chooser)
            self._set_status(
                self._tr("share_sheet_opened", title=item.get("title", "file")),
                stage_key="status_stage_saved",
                hint=self._tr("status_hint_saved"),
            )
            return True
        except Exception:
            return False

    def _open_public_folder(self, folder_kind: str) -> None:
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

    def _show_popup(self, title: str, message: str) -> None:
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

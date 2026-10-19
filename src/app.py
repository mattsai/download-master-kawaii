from __future__ import annotations

import ctypes
import sys
import threading
import tkinter as tk
from tkinter import messagebox, ttk
from pathlib import Path
from urllib.parse import urlparse

import yt_dlp

try:
    from .download_core import (
        DOWNLOAD_DIR,
        HISTORY_FILE,
        MAX_HISTORY,
        WATERMARK_CHOICES,
        build_download_attempts,
        derive_media_filename,
        describe_limit,
        download_from_page,
        download_media_url_direct,
        build_yt_dlp_options,
        detect_ffmpeg_location,
        extract_urls,
        format_size,
        get_visible_formats,
        guess_platform,
        is_file_locker,
        is_gofile_folder,
        is_katfile_url,
        KatfileAccessError,
        is_twitter_status,
        is_unextractable,
        list_dood_folder,
        list_landing_folder,
        is_valid_url,
        load_history,
        looks_like_media_url,
        normalize_url,
        resolve_watermark_choice,
        save_history,
        should_try_next_attempt,
        twitter_media,
    )
    from .tor_proxy import ensure_tor, ensure_tor_socks, fresh_exit
except ImportError:
    from download_core import (
        DOWNLOAD_DIR,
        HISTORY_FILE,
        MAX_HISTORY,
        WATERMARK_CHOICES,
        build_download_attempts,
        derive_media_filename,
        describe_limit,
        download_from_page,
        download_media_url_direct,
        build_yt_dlp_options,
        detect_ffmpeg_location,
        extract_urls,
        format_size,
        get_visible_formats,
        guess_platform,
        is_file_locker,
        is_gofile_folder,
        is_katfile_url,
        KatfileAccessError,
        is_twitter_status,
        is_unextractable,
        list_dood_folder,
        list_landing_folder,
        is_valid_url,
        load_history,
        looks_like_media_url,
        normalize_url,
        resolve_watermark_choice,
        save_history,
        should_try_next_attempt,
        twitter_media,
    )
    from tor_proxy import ensure_tor, ensure_tor_socks, fresh_exit


TOR_CHOICE = "Tor"
RETRYABLE = ("Failed", "Stopped", "Partial")
# Downloads at once. Lockers (katfile) allow one free download per IP at ~35 KB/s, and
# each goes out its own Tor exit, so the queue moves this many times faster.
PARALLEL_DOWNLOADS = 4  # ponytail: fixed; make it a setting if someone wants more or less
KATFILE_FRESH_EXIT_RETRIES = 20


def keep_awake(on: bool) -> None:
    """Stop Windows sleeping mid-queue: a locker's free link can't resume, so sleep restarts it from zero."""
    if sys.platform == "win32":
        # ES_CONTINUOUS | ES_SYSTEM_REQUIRED while on; ES_CONTINUOUS alone clears it. The screen may still turn off.
        ctypes.windll.kernel32.SetThreadExecutionState(0x80000000 | (0x00000001 if on else 0))


def _validate_download_info(info: dict) -> None:
    paths = []
    for item in info.get("requested_downloads") or []:
        if isinstance(item, dict):
            path = item.get("filepath") or item.get("_filename")
            if path:
                paths.append(Path(path))
    if not paths and info.get("filepath"):
        paths.append(Path(info["filepath"]))
    if not paths:
        raise RuntimeError("Downloader returned success without a saved file path.")
    for path in paths:
        if not path.is_file() or path.stat().st_size <= 0:
            raise RuntimeError(f"Download did not produce a nonempty file: {path}")


def gofile_code(url: str) -> str:
    """gofile.io/d/<code> -> <code>: the subfolder download_from_page saves the share into."""
    return url.rstrip("/").rsplit("/", 1)[-1]

THEMES = {
    "Blue kawaii": {
        "bg": "#eaf6ff", "card": "#ffffff", "accent": "#79c9f2", "accent_dark": "#347fa8",
        "soft": "#c8e8fa", "mint": "#d8f4e8", "bad": "#ffe2e8", "text": "#304b63",
        "sparkles": ("#69bde9", "#9bcdf2", "#b9b0f5", "#f2c96d"),
    },
    "Pink sakura": {
        "bg": "#fff0f6", "card": "#ffffff", "accent": "#ff8fc7", "accent_dark": "#c44f89",
        "soft": "#d8ccfa", "mint": "#d8f4e8", "bad": "#ffdce5", "text": "#5a3d5c",
        "sparkles": ("#ff8fc7", "#c9b6ff", "#8fd3ff", "#ffd36e"),
    },
}
KAOMOJI = ("(=^.^=)", "(=^w^=)", "(=^-^=)", "(=^.^=)")


class StopRequested(Exception):
    """Raised from progress hooks to abort the running download."""


class DownloadApp(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.title("Narmer__kun-downloader")
        self.geometry("1080x780")
        self.minsize(900, 650)
        self._stop_event = threading.Event()
        self._anim_step = 0

        self._history = self._load_history()
        self._queue_entries: dict[str, dict] = {}
        self._queue_order: list[str] = []
        self._direct_progress_seen: dict[str, object] = {}
        self._item_counter = 0
        self._active = threading.local()  # .item: the row each worker thread is on, for yt-dlp's hook
        self._queue_lock = threading.Lock()  # claiming rows and counting finished workers
        self._workers_left = 0
        self._claimed: set[str] = set()  # rows a worker took in this run
        self._waiting_retries: dict[str, threading.Timer] = {}
        self._is_downloading = False
        self._progress_total = 0
        self._progress_completed = 0
        self._ffmpeg_location = detect_ffmpeg_location()
        self._ffmpeg_available = self._ffmpeg_location is not None
        self._video_formats = get_visible_formats(ffmpeg_available=self._ffmpeg_available)
        self._video_format_labels = {
            "Best": "Mejor calidad :3",
            "Video <= 480p": "480p ligero",
            "Video <= 360p": "360p",
        }
        self._video_label_to_key = {
            label: key for key, label in self._video_format_labels.items() if key in self._video_formats
        }

        self.theme_var = tk.StringVar(value="Blue kawaii")
        self._palette = THEMES[self.theme_var.get()]
        self._apply_style()
        self._build_ui()
        self._animate()
        # Land the caret on the URL box so a paste works without an extra click.
        self.after(120, self._focus_url_entry)
        if not self._ffmpeg_available:
            self.after(0, lambda: messagebox.showwarning(
                "FFmpeg missing",
                "FFmpeg was not detected in PATH. Watermark removal and format merging may fail until FFmpeg is installed."
            ))

    # ------------------------------------------------------------------ UI SETUP
    def _apply_style(self) -> None:
        palette = self._palette
        self.configure(bg=palette["bg"])
        style = ttk.Style(self)
        style.theme_use("clam")  # the only built-in theme that honours custom colours
        style.configure(".", background=palette["bg"], foreground=palette["text"], fieldbackground=palette["card"], font=("Segoe UI", 11))
        style.configure("TLabelframe", background=palette["bg"], bordercolor=palette["soft"], relief="solid")
        style.configure("TLabelframe.Label", background=palette["bg"], foreground=palette["accent_dark"], font=("Segoe UI", 11, "bold"))
        style.configure("TButton", background=palette["accent"], foreground=palette["text"], bordercolor=palette["accent"], focuscolor=palette["accent"], padding=(14, 7), font=("Segoe UI", 10, "bold"))
        style.map("TButton", background=[("disabled", palette["soft"]), ("pressed", palette["accent_dark"]), ("active", palette["accent_dark"])])
        style.configure("Soft.TButton", background=palette["soft"], bordercolor=palette["soft"], focuscolor=palette["soft"])
        style.map("Soft.TButton", background=[("disabled", palette["bg"]), ("pressed", palette["accent"]), ("active", palette["accent"])])
        style.configure("TCheckbutton", background=palette["bg"], indicatorbackground=palette["card"], indicatorforeground=palette["accent_dark"])
        style.map("TCheckbutton", background=[("active", palette["bg"])])
        style.configure("TEntry", bordercolor=palette["soft"], lightcolor=palette["soft"], padding=5)
        style.configure("TCombobox", bordercolor=palette["soft"], arrowcolor=palette["accent_dark"], padding=4)
        style.map("TCombobox", fieldbackground=[("readonly", palette["card"])], background=[("readonly", palette["card"])], selectbackground=[("readonly", palette["card"])], selectforeground=[("readonly", palette["text"])])
        style.configure("Treeview", background=palette["card"], fieldbackground=palette["card"], foreground=palette["text"], rowheight=30, bordercolor=palette["soft"], font=("Segoe UI", 10))
        style.configure("Treeview.Heading", background=palette["soft"], foreground=palette["text"], font=("Segoe UI", 10, "bold"), padding=(6, 7))
        style.map("Treeview", background=[("selected", palette["accent"])], foreground=[("selected", palette["text"])])
        style.configure("Horizontal.TProgressbar", background=palette["accent"], troughcolor=palette["card"], bordercolor=palette["soft"], lightcolor=palette["accent"], darkcolor=palette["accent"], thickness=16)
        style.configure("Vertical.TScrollbar", background=palette["soft"], troughcolor=palette["bg"], arrowcolor=palette["text"], bordercolor=palette["bg"])

    def _change_theme(self, _event=None) -> None:
        self._palette = THEMES.get(self.theme_var.get(), THEMES["Blue kawaii"])
        self._apply_style()
        self.mascot_label.configure(foreground=self._palette["accent_dark"])
        self.support_label.configure(foreground=self._palette["accent_dark"])
        self.history_list.configure(
            bg=self._palette["card"], fg=self._palette["text"],
            selectbackground=self._palette["accent"], selectforeground=self._palette["text"],
        )
        self.queue_tree.tag_configure("done", background=self._palette["mint"])
        self.queue_tree.tag_configure("bad", background=self._palette["bad"])
        self.title_label.configure(foreground=self._palette["accent"])

    def _focus_url_entry(self) -> None:
        """Put the caret in the URL box when the window opens, so Ctrl+V just works."""
        self.url_entry.focus_force()
        self.url_entry.icursor(tk.END)

    def _animate(self) -> None:
        """Header sparkle + a kaomoji that bounces while the queue runs."""
        self._anim_step += 1
        self.title_label.configure(foreground=self._palette["sparkles"][self._anim_step // 4 % len(self._palette["sparkles"])])
        if self._is_downloading:
            self.mascot_label.configure(text=KAOMOJI[self._anim_step % len(KAOMOJI)], padding=(0, self._anim_step % 2 * 3, 0, 0))
        else:
            self.mascot_label.configure(text="(=^-ω-^=)  zzz" if self._anim_step // 6 % 2 else "(=^-ω-^=)  zz", padding=0)
        self.after(250, self._animate)

    def _build_ui(self) -> None:
        main = ttk.Frame(self, padding=12)
        main.pack(fill=tk.BOTH, expand=True)
        main.columnconfigure(1, weight=1)
        main.rowconfigure(8, weight=2)  # queue and library soak up extra height when resized
        main.rowconfigure(9, weight=1)

        header = ttk.Frame(main)
        header.grid(row=0, column=0, columnspan=3, sticky=tk.EW)
        self.title_label = ttk.Label(header, text="Narmer Kawaii Downloader", font=("Segoe UI", 16, "bold"))
        self.title_label.pack(side=tk.LEFT)
        theme_picker = ttk.Frame(header)
        theme_picker.pack(side=tk.RIGHT, padx=(10, 0))
        ttk.Label(theme_picker, text="Theme").pack(side=tk.LEFT, padx=(0, 6))
        self.theme_combo = ttk.Combobox(
            theme_picker, textvariable=self.theme_var, values=tuple(THEMES), state="readonly", width=14,
        )
        self.theme_combo.pack(side=tk.LEFT)
        self.theme_combo.bind("<<ComboboxSelected>>", self._change_theme)
        self.mascot_label = ttk.Label(header, font=("Segoe UI", 12), foreground=self._palette["accent_dark"])
        self.mascot_label.pack(side=tk.RIGHT)
        self.support_label = ttk.Label(main, text="Supported: YouTube, TikTok, Facebook, Instagram", foreground=self._palette["accent_dark"])
        self.support_label.grid(row=1, column=0, columnspan=3, sticky=tk.W, pady=(3, 14))

        ttk.Label(main, text="Paste link:").grid(row=2, column=0, sticky=tk.W)
        self.url_var = tk.StringVar()
        self.url_entry = ttk.Entry(main, textvariable=self.url_var, width=60)
        self.url_entry.grid(row=2, column=1, sticky=tk.EW, pady=(0, 6))
        input_actions = ttk.Frame(main)
        input_actions.grid(row=2, column=2, padx=(8, 0), sticky=tk.EW)
        self.add_button = ttk.Button(input_actions, text="Add to queue", command=self._add_to_queue)
        self.add_button.pack(side=tk.LEFT)
        self.download_now_button = ttk.Button(input_actions, text="Download now", command=self._download_now)
        self.download_now_button.pack(side=tk.LEFT, padx=(6, 0))

        ttk.Label(main, text="Output format:").grid(row=3, column=0, sticky=tk.W)
        self.format_var = tk.StringVar(value=self._video_format_labels[self._video_formats[0]])
        ttk.Combobox(
            main,
            textvariable=self.format_var,
            values=[self._video_format_labels[key] for key in self._video_formats],
            state="readonly",
            width=24,
        ).grid(row=3, column=1, sticky=tk.W)
        self.audio_mode_var = tk.BooleanVar(value=False)
        audio_label = "MP3 audio ^_^" if self._ffmpeg_available else "Audio only"
        ttk.Checkbutton(main, text=audio_label, variable=self.audio_mode_var).grid(row=3, column=2, sticky=tk.W)

        ttk.Label(main, text="Watermark removal:").grid(row=4, column=0, sticky=tk.W)
        self.watermark_var = tk.StringVar(value="Auto")
        ttk.Combobox(
            main,
            textvariable=self.watermark_var,
            values=WATERMARK_CHOICES,
            state="readonly",
            width=24,
        ).grid(row=4, column=1, sticky=tk.W)

        options_frame = ttk.Frame(main)
        options_frame.grid(row=5, column=0, columnspan=3, sticky=tk.W, pady=(6, 6))
        self.subtitles_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(options_frame, text="Download subtitles", variable=self.subtitles_var).grid(row=0, column=0, padx=(0, 12))
        self.thumbnails_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(options_frame, text="Download thumbnails", variable=self.thumbnails_var).grid(row=0, column=1)

        proxy_frame = ttk.LabelFrame(main, text="Proxy (optional)")
        proxy_frame.grid(row=6, column=0, columnspan=3, sticky=tk.EW, pady=(8, 8))
        proxy_frame.columnconfigure(1, weight=1)
        ttk.Label(proxy_frame, text="HTTP/HTTPS proxy:").grid(row=0, column=0, sticky=tk.W, padx=(6, 4), pady=6)
        self.proxy_var = tk.StringVar()
        # "Tor" starts tor on first use (tor_proxy.ensure_tor); still editable for any http:// proxy.
        ttk.Combobox(proxy_frame, textvariable=self.proxy_var, values=("", TOR_CHOICE)).grid(row=0, column=1, sticky=tk.EW, pady=6)
        # Reuse the logged-in browser session so member/owner-only hosts (e.g.
        # filestore.app "full_view") issue the full file instead of a capped preview.
        ttk.Label(proxy_frame, text="Use cookies from browser:").grid(row=1, column=0, sticky=tk.W, padx=(6, 4), pady=6)
        self.cookies_browser_var = tk.StringVar()
        ttk.Combobox(
            proxy_frame,
            textvariable=self.cookies_browser_var,
            values=("", "chrome", "edge", "firefox", "brave", "opera", "vivaldi", "chromium"),
            state="readonly",
        ).grid(row=1, column=1, sticky=tk.EW, pady=6)

        controls = ttk.Frame(main)
        controls.grid(row=7, column=0, columnspan=3, pady=(6, 12))
        self.start_button = ttk.Button(controls, text="Download", command=self.start_queue)
        self.start_button.grid(row=0, column=0, padx=4)
        self.stop_button = ttk.Button(controls, text="Stop", style="Soft.TButton", command=self.stop_queue, state=tk.DISABLED)
        self.stop_button.grid(row=0, column=1, padx=4)
        ttk.Button(controls, text="Retry failed", style="Soft.TButton", command=self.retry_items).grid(row=0, column=2, padx=4)
        ttk.Button(controls, text="Clear draft", style="Soft.TButton", command=self._clear_fields).grid(row=0, column=3, padx=4)

        queue_frame = ttk.LabelFrame(main, text="Active queue")
        queue_frame.grid(row=8, column=0, columnspan=3, sticky=tk.NSEW, pady=(6, 12))
        queue_frame.columnconfigure(0, weight=1)
        queue_frame.rowconfigure(0, weight=1)

        columns = ("link", "platform", "name", "status")
        self.queue_tree = ttk.Treeview(queue_frame, columns=columns, show="headings", height=8)
        self.queue_tree.tag_configure("done", background=self._palette["mint"])
        self.queue_tree.tag_configure("bad", background=self._palette["bad"])
        self.queue_tree.heading("link", text="Link")
        self.queue_tree.heading("platform", text="Platform")
        self.queue_tree.heading("name", text="Name")
        self.queue_tree.heading("status", text="Status")
        self.queue_tree.column("link", width=360, minwidth=180, anchor=tk.W, stretch=True)
        self.queue_tree.column("platform", width=115, minwidth=90, anchor=tk.W, stretch=False)
        self.queue_tree.column("name", width=270, minwidth=150, anchor=tk.W, stretch=True)
        self.queue_tree.column("status", width=245, minwidth=170, anchor=tk.W, stretch=True)
        self.queue_tree.grid(row=0, column=0, sticky=tk.NSEW, padx=6, pady=6)
        # Double-click shows details; right-click exposes copy actions for the selected row.
        self.queue_tree.bind("<Double-1>", self._show_queue_details)
        self.queue_tree.bind("<Button-3>", self._show_queue_menu)
        self.queue_tree.bind("<Control-c>", self._copy_queue_urls)

        queue_scroll = ttk.Scrollbar(queue_frame, orient=tk.VERTICAL, command=self.queue_tree.yview)
        queue_scroll.grid(row=0, column=1, sticky=tk.NS)
        self.queue_tree.configure(yscrollcommand=queue_scroll.set)

        queue_xscroll = ttk.Scrollbar(queue_frame, orient=tk.HORIZONTAL, command=self.queue_tree.xview)
        queue_xscroll.grid(row=1, column=0, sticky=tk.EW, padx=6)
        self.queue_tree.configure(xscrollcommand=queue_xscroll.set)

        progress_frame = ttk.Frame(queue_frame)
        progress_frame.grid(row=2, column=0, columnspan=2, sticky=tk.EW, padx=6, pady=(5, 6))
        progress_frame.columnconfigure(0, weight=1)
        self.queue_progress = ttk.Progressbar(progress_frame, maximum=1)
        self.queue_progress.grid(row=0, column=0, sticky=tk.EW)
        self.progress_label = ttk.Label(progress_frame, text="Queue idle")
        self.progress_label.grid(row=1, column=0, sticky=tk.W, pady=(4, 0))

        queue_actions = ttk.Frame(queue_frame)
        queue_actions.grid(row=3, column=0, columnspan=2, sticky=tk.EW, padx=6, pady=(0, 7))
        ttk.Button(queue_actions, text="Copy URL", style="Soft.TButton", command=self._copy_queue_urls).pack(side=tk.LEFT, padx=(0, 6))
        ttk.Button(queue_actions, text="Copy error", style="Soft.TButton", command=self._copy_queue_errors).pack(side=tk.LEFT, padx=(0, 6))
        ttk.Button(queue_actions, text="Details", style="Soft.TButton", command=self._show_selected_queue_details).pack(side=tk.LEFT)
        self.copy_feedback = ttk.Label(queue_actions, text="Select a queue row to copy its link or error")
        self.copy_feedback.pack(side=tk.RIGHT, padx=5)

        history_frame = ttk.LabelFrame(main, text="Recent library")
        history_frame.grid(row=9, column=0, columnspan=3, sticky=tk.NSEW)
        history_frame.columnconfigure(0, weight=1)
        history_frame.rowconfigure(0, weight=1)

        self.history_list = tk.Listbox(
            history_frame, height=7, bg=self._palette["card"], fg=self._palette["text"],
            selectbackground=self._palette["accent"], selectforeground=self._palette["text"],
            highlightthickness=1, highlightbackground=self._palette["soft"], borderwidth=0,
            font=("Segoe UI", 10), selectmode=tk.EXTENDED,
        )
        self.history_list.grid(row=0, column=0, sticky=tk.NSEW, padx=6, pady=6)
        history_scroll = ttk.Scrollbar(history_frame, orient=tk.VERTICAL, command=self.history_list.yview)
        history_scroll.grid(row=0, column=1, sticky=tk.NS)
        self.history_list.configure(yscrollcommand=history_scroll.set)
        self.history_list.bind("<Delete>", lambda _e: self._remove_history_selected())
        history_actions = ttk.Frame(history_frame)
        history_actions.grid(row=1, column=0, sticky=tk.E, padx=6, pady=(0, 6))
        ttk.Button(history_actions, text="Remove selected (Del)", style="Soft.TButton", command=self._remove_history_selected).grid(row=0, column=0, padx=(0, 6))
        ttk.Button(history_actions, text="Remove all", style="Soft.TButton", command=self._remove_history_all).grid(row=0, column=1)

        self._refresh_history_view()

    # ------------------------------------------------------------------ QUEUE MANAGEMENT
    def _download_now(self) -> None:
        """Resolve the pasted link, then start the queue without a second click."""
        if self.url_var.get().strip():
            self._add_to_queue(auto_start=True)
        else:
            self.start_queue()

    def _add_to_queue(self, *, auto_start: bool = False) -> None:
        text = self.url_var.get().strip()
        if not text:
            messagebox.showwarning("Input required", "Please provide a video or playlist URL.")
            return

        # One pasted line can hold several links separated by spaces (1, 2, 3...):
        # queue every one of them instead of rejecting the whole input.
        cleaned_urls: list[str] = []
        for candidate in extract_urls(text):
            if not self._is_valid_url(candidate):
                continue
            cleaned = self._normalize_url(candidate)
            if cleaned is not None:
                cleaned_urls.append(cleaned)

        if not cleaned_urls:
            messagebox.showerror("Invalid URL", "The provided text has no valid URL.")
            return

        self.url_var.set("")

        # A link that already points at a media file needs no metadata round trip.
        to_resolve = []
        for cleaned in cleaned_urls:
            if looks_like_media_url(cleaned):
                self._finalize_single_entry(cleaned, Path(derive_media_filename(cleaned)).stem, "Direct file")
            else:
                to_resolve.append(cleaned)

        if to_resolve:
            self.add_button.configure(state=tk.DISABLED)
            if auto_start:
                self.download_now_button.configure(state=tk.DISABLED)
            threading.Thread(
                target=self._resolve_and_enqueue_many,
                args=(to_resolve, auto_start),
                daemon=True,
            ).start()
        elif auto_start:
            self.after_idle(lambda: self._finish_add_resolution(auto_start=True))

    def _resolve_and_enqueue_many(self, urls: list[str], auto_start: bool = False) -> None:
        for url in urls:
            self._resolve_and_enqueue(url, auto_start=auto_start)
        if auto_start:
            # Per-link callbacks were queued first, so start after they enqueue results.
            self.after(0, lambda: self._finish_add_resolution(auto_start=True))

    def _finish_add_resolution(self, *, auto_start: bool) -> None:
        self.download_now_button.configure(state=tk.NORMAL)
        if auto_start and any(
            self._queue_entries[item_id]["status"] == "Pending"
            for item_id in self._queue_order
        ):
            self.start_queue()

    def _normalize_url(self, url: str) -> str | None:
        try:
            return normalize_url(url)
        except ValueError as exc:
            messagebox.showerror("Unsupported link", str(exc))
            return None

    def _resolve_and_enqueue(self, url: str, *, auto_start: bool = False) -> None:
        if is_gofile_folder(url):
            # yt-dlp's own gofile extractor would list it as a playlist and save it flat:
            # one queue row instead, download_from_page keeps subfolders and skips intact files.
            self.after(0, lambda: self._finalize_single_entry(url, gofile_code(url), "Gofile"))
            return
        if is_katfile_url(url):
            # yt-dlp has no Katfile extractor. Queue the link directly for our
            # resolver instead of logging an expected "Unsupported URL" probe.
            self.after(0, lambda: self._finalize_single_entry(url, None, "Katfile"))
            return
        host = (urlparse(url).hostname or "").lower()
        if host.endswith(".onion") and looks_like_media_url(url):
            # Onion media endpoints are direct files. Avoid yt-dlp's metadata
            # probe here: a slow Tor circuit can time out before the item ever
            # reaches the background download queue.
            try:
                self._proxy_for_url(url)
            except RuntimeError as exc:
                self.after(0, lambda e=exc: self._handle_add_error(url, e))
                return
            self.after(0, lambda: self._finalize_single_entry(url, None, "Direct file"))
            return
        try:
            proxy = self._proxy_for_url(url)
        except RuntimeError as exc:  # Tor picked but it cannot start: say so instead of going direct
            self.after(0, lambda e=exc: self._handle_add_error(url, e))
            return
        try:
            options = {
                "proxy": proxy or "",  # the lookup itself must not bypass the proxy either
                "quiet": True,
                "skip_download": True,
                "extract_flat": "in_playlist",
                "noplaylist": False,
            }
            with yt_dlp.YoutubeDL(options) as ydl:
                info = ydl.extract_info(url, download=False)
        except Exception as exc:  # noqa: BLE001
            if is_twitter_status(url):
                # yt-dlp tombstones age-restricted tweets; a mirror still has the media.
                title, media = twitter_media(url, proxy=proxy)
                if media:
                    self.after(0, lambda t=title: self._finalize_single_entry(url, t, "X (Twitter)"))
                else:
                    self.after(0, lambda e=exc: self._handle_add_error(url, e))
                return
            if is_unextractable(exc):
                # A share folder (twimgs.cc...): offer every video in it, like a playlist.
                folder = list_landing_folder(url, proxy=proxy) or list_dood_folder(url, proxy=proxy)
                if folder:
                    queued = {entry["url"] for entry in self._queue_entries.values()}
                    fresh = [{"url": u, "title": t, "platform": "Direct file", "subdir": d} for u, t, d in folder if u not in queued]
                    if fresh:
                        self.after(
                            0,
                            lambda: self._prompt_playlist_selection(
                                url, fresh, auto_start=auto_start,
                            ),
                        )
                    else:
                        self.after(0, lambda: self._handle_add_error(url, RuntimeError("Every video in this folder is already queued")))
                    return
                # yt-dlp has no extractor for this host, but the page can still
                # hold the media: luluvdo/luluvid hide it in packed player JS and
                # jav-noni only embeds another player page. Queue the link as it
                # is so the download stage can fall back to download_from_page.
                self.after(0, lambda: self._finalize_single_entry(url, None, self._guess_platform(url)))
                return
            self.after(0, lambda e=exc: self._handle_add_error(url, e))
            return


        if not info:
            self.after(0, lambda: self._handle_add_error(url, RuntimeError("No metadata returned")))
            return

        entries = info.get("entries") or []
        if entries:
            playlist_title = info.get("title", "Playlist")
            prepared: list[dict] = []
            for entry in entries:
                entry_url = entry.get("webpage_url") or entry.get("url")
                if not entry_url:
                    continue
                prepared.append({
                    "url": entry_url,
                    "title": entry.get("title", "unknown"),
                    "platform": self._guess_platform(entry_url),
                })
            if not prepared:
                self.after(0, lambda: self._handle_add_error(url, RuntimeError("Playlist has no downloadable entries")))
                return
            self.after(
                0,
                lambda: self._prompt_playlist_selection(
                    playlist_title, prepared, auto_start=auto_start,
                ),
            )
        else:
            title = info.get("title")
            platform = self._guess_platform(url)
            self.after(0, lambda: self._finalize_single_entry(url, title, platform))

    def _handle_add_error(self, url: str, exc: Exception) -> None:
        messagebox.showerror("Add failed", f"{url}\n\n{exc}")
        self.add_button.configure(state=tk.NORMAL)

    def _finalize_single_entry(self, url: str, title: str | None, platform: str) -> None:
        self._enqueue_entry(url, title or "", platform)
        self.url_var.set("")
        self.add_button.configure(state=tk.NORMAL)

    def _prompt_playlist_selection(
        self, title: str, entries: list[dict], *, auto_start: bool = False,
    ) -> None:
        if auto_start:
            for entry in entries:
                self._enqueue_entry(
                    entry["url"],
                    entry.get("title", ""),
                    entry.get("platform", self._guess_platform(entry["url"])),
                    entry.get("subdir", ""),
                )
            return

        dialog = tk.Toplevel(self)
        dialog.title(f"Select items from {title}")
        dialog.geometry("600x440")
        dialog.transient(self)
        dialog.grab_set()

        ttk.Label(dialog, text=f"Select videos to add ({len(entries)} available):").pack(anchor=tk.W, padx=12, pady=(12, 4))

        listbox = tk.Listbox(dialog, selectmode=tk.EXTENDED, height=16)
        listbox.pack(fill=tk.BOTH, expand=True, padx=12)
        for idx, entry in enumerate(entries):
            label = f"[{entry['platform']}] {entry['title']}"
            listbox.insert(tk.END, label)
        listbox.select_set(0, tk.END)

        button_row = ttk.Frame(dialog)
        button_row.pack(fill=tk.X, padx=12, pady=12)

        ttk.Button(button_row, text="Select all", command=lambda: listbox.select_set(0, tk.END)).pack(side=tk.LEFT)
        ttk.Button(button_row, text="Clear", command=lambda: listbox.selection_clear(0, tk.END)).pack(side=tk.LEFT, padx=(8, 0))

        def confirm() -> None:
            selected = listbox.curselection()
            if not selected:
                messagebox.showwarning("Nothing selected", "Pick at least one video to add.")
                return
            for idx in selected:
                entry = entries[idx]
                self._enqueue_entry(entry["url"], entry.get("title", ""), entry.get("platform", self._guess_platform(entry["url"])), entry.get("subdir", ""))
            self.url_var.set("")
            dialog.destroy()
            self.add_button.configure(state=tk.NORMAL)

        def cancel() -> None:
            dialog.destroy()
            self.add_button.configure(state=tk.NORMAL)

        ttk.Button(button_row, text="Add selected", command=confirm).pack(side=tk.RIGHT)
        ttk.Button(button_row, text="Cancel", command=cancel).pack(side=tk.RIGHT, padx=(0, 8))

        dialog.protocol("WM_DELETE_WINDOW", cancel)

    def _enqueue_entry(self, url: str, title: str, platform: str, subdir: str = "") -> None:
        item_id = f"item_{self._item_counter}"
        self._item_counter += 1
        watermark_choice = self._resolve_watermark_choice(platform)
        entry = {
            "id": item_id,
            "url": url,
            "title": title,
            "platform": platform,
            "status": "Pending",
            "watermark": watermark_choice,
            "subdir": subdir,  # a share folder's videos land together in their own folder
        }
        self._queue_entries[item_id] = entry
        self._queue_order.append(item_id)
        self.queue_tree.insert("", tk.END, iid=item_id, values=(url, platform, title, "Pending"))

    def start_queue(self) -> None:
        if self._is_downloading:
            messagebox.showinfo("Queue running", "A download queue is already running.")
            return

        pending = [eid for eid in self._queue_order if self._queue_entries[eid]["status"] == "Pending"]
        if not pending:
            messagebox.showinfo("No pending items", "Add links to the queue before starting.")
            return

        self._is_downloading = True
        self._stop_event.clear()
        self.start_button.configure(state=tk.DISABLED)
        self.stop_button.configure(state=tk.NORMAL)
        self._progress_total = len(pending)
        self._progress_completed = 0
        self._update_global_status()
        self._claimed.clear()
        keep_awake(True)  # from the Tk thread: _queue_finished clears it from the same thread
        self._workers_left = min(PARALLEL_DOWNLOADS, len(pending))
        for _ in range(self._workers_left):
            threading.Thread(target=self._process_queue, daemon=True).start()

    def stop_queue(self) -> None:
        """Abort the running item; the rest stay Pending for the next Download/Retry."""
        self._stop_event.set()
        for item_id, timer in list(self._waiting_retries.items()):
            timer.cancel()
            self._waiting_retries.pop(item_id, None)
            self._schedule_queue_update(item_id, status="Pending")
        self.stop_button.configure(state=tk.DISABLED)
        self.progress_label.configure(text="Stopping... (｡•́︿•̀｡)")

    def retry_items(self) -> None:
        """Re-queue the selected rows (or every failed/stopped one) and start; proxy/cookies are re-read then."""
        selected = self.queue_tree.selection() or self._queue_order
        retried = [eid for eid in selected if self._queue_entries[eid]["status"].startswith(RETRYABLE)]
        if not retried:
            messagebox.showinfo("Nothing to retry", "No failed or stopped items (selected or in the queue).")
            return
        for eid in retried:
            self._queue_entries[eid].pop("error", None)
            with self._queue_lock:
                self._claimed.discard(eid)  # a worker still running picks it up again
            self._schedule_queue_update(eid, status="Pending")
        if not self._is_downloading:
            self.after(0, self.start_queue)  # queued behind the Pending updates

    def _process_queue(self) -> None:
        """One worker: takes the next Pending row until none is left (several run at once)."""
        while not self._stop_event.is_set():
            with self._queue_lock:  # status updates land later on the UI thread: claim it now
                pending = [eid for eid in self._queue_order
                           if self._queue_entries[eid]["status"] == "Pending" and eid not in self._claimed]
                if not pending:
                    break
                item_id = pending[0]
                self._claimed.add(item_id)
            entry = self._queue_entries[item_id]
            self._active.item = item_id
            self._schedule_queue_update(item_id, status="Starting")

            try:
                info = None
                last_error: Exception | None = None
                partial_note: str | None = None
                deferred = False
                # A locker page can end in .mp4 (katfile.biz/<code>/name.mp4) but serves HTML:
                # it goes through the locker resolver below, not a direct fetch.
                if looks_like_media_url(entry["url"]) and not is_file_locker(entry["url"]):
                    self._schedule_queue_update(item_id, status="Connecting")
                    host = (urlparse(entry["url"]).hostname or "").lower()
                    result = download_media_url_direct(
                        entry["url"],
                        proxy=self._proxy_for_url(entry["url"]),
                        # Onion services can take longer to open a circuit and
                        # answer the initial probe than ordinary web servers.
                        timeout=90 if host.endswith(".onion") else 30,
                        progress_hook=lambda done, total: self._direct_progress_hook(item_id, done, total),
                    )
                    info = {
                        "title": result.path.stem,
                        "ext": result.path.suffix.lstrip("."),
                        "filesize": result.downloaded,
                        "filepath": str(result.path),
                    }
                    if result.truncated:
                        partial_note = describe_limit(result)
                elif is_katfile_url(entry["url"]):
                    info = self._download_katfile(entry, item_id)
                elif is_gofile_folder(entry["url"]):
                    self._schedule_queue_update(item_id, status="Listing folder")
                    info = download_from_page(entry["url"], self._build_yt_dlp_options(entry))
                    if info is None:
                        raise RuntimeError("gofile: nothing downloaded (folder gone, private, or the API refused)")
                else:
                    for attempt in build_download_attempts(
                        self._selected_format(),
                        ffmpeg_available=self._ffmpeg_available,
                        platform=entry.get("platform"),
                    ):
                        if bool(attempt.get("is_fallback")):
                            self._schedule_queue_update(item_id, status="Trying fallback")
                        opts = self._build_yt_dlp_options(entry, attempt=attempt)
                        try:
                            with yt_dlp.YoutubeDL(opts) as ydl:
                                info = ydl.extract_info(entry["url"], download=True)
                            break
                        except Exception as exc:  # noqa: BLE001
                            last_error = exc
                            if self._stop_event.is_set() or not should_try_next_attempt(exc):
                                break  # "Unsupported URL" etc.: another format fails the same way
                    if info is None and last_error is not None and not self._stop_event.is_set():
                        # A locker is unlocked over Tor; only if that fails does a browser window open.
                        status = "Unlocking free download (Tor)" if is_file_locker(entry["url"]) else "Searching page"
                        self._schedule_queue_update(item_id, status=status)
                        info = download_from_page(entry["url"], opts)
                        if info is None:
                            raise last_error
                    elif info is None and last_error is not None:
                        raise last_error
                if info is None:
                    raise RuntimeError("The downloader finished without producing a file.")
                _validate_download_info(info)
            except Exception as exc:  # noqa: BLE001
                if self._stop_event.is_set():
                    entry["error"] = "Stopped by you"
                    self._schedule_queue_update(item_id, status="Stopped")
                    continue
                if isinstance(exc, KatfileAccessError) and exc.retry_after is not None:
                    deferred = True
                    delay = exc.retry_after
                    entry.pop("error", None)
                    self._schedule_queue_update(item_id, status=f"Waiting for Katfile ({self._format_wait(delay)})")
                    with self._queue_lock:
                        self._claimed.discard(item_id)
                    old_timer = self._waiting_retries.pop(item_id, None)
                    if old_timer:
                        old_timer.cancel()
                    timer = threading.Timer(delay, lambda iid=item_id: self._retry_waiting_item(iid))
                    timer.daemon = True
                    self._waiting_retries[item_id] = timer
                    timer.start()
                else:
                    # No dialog per item: an unattended queue would pile them up. The row
                    # says why, and _queue_finished lists every failure once.
                    entry["error"] = str(exc).strip() or type(exc).__name__  # whole text: double-click the row to read it
                    self._schedule_queue_update(item_id, status=f"Failed: {entry['error'].splitlines()[0][:120]}")
            else:
                title = info.get("title", entry["title"] or "unknown")
                if is_gofile_folder(entry["url"]):  # the row names the folder on disk, not its first file
                    title = f"{gofile_code(entry['url'])} ({len(info.get('requested_downloads') or [info])} files)"
                filesize = self._format_size(info.get("filesize"))
                platform = entry.get("platform") or self._guess_platform(entry["url"])
                if partial_note:
                    entry["error"] = partial_note
                status = "Partial" if partial_note else "Completed"
                self._schedule_queue_update(item_id, name=title, status=status, platform=platform)
                history_entry = {
                    "title": title,
                    "ext": info.get("ext", ""),
                    "filesize": filesize,
                    "platform": platform,
                }
                self.after(0, lambda item=history_entry: self._append_history(item))
            finally:
                self._active.item = None
                self._direct_progress_seen.pop(item_id, None)
                if not deferred:
                    with self._queue_lock:
                        self._progress_completed += 1
                    self.after(0, self._update_global_status)

        with self._queue_lock:
            self._workers_left -= 1
            last = self._workers_left == 0
        if last:  # the queue is done when its last worker is
            self.after(0, self._queue_finished)

    @staticmethod
    def _format_wait(seconds: int) -> str:
        hours, remainder = divmod(seconds, 3600)
        minutes, seconds = divmod(remainder, 60)
        return f"{hours:02d}:{minutes:02d}:{seconds:02d}"

    def _download_katfile(self, entry: dict, item_id: str) -> dict | None:
        """Try fresh isolated Tor identities after Katfile reports an IP wait."""
        url = entry["url"]
        proxy_choice = self.proxy_var.get().strip()
        # Katfile free links are tied to the exit IP. Use the bundled Tor route
        # by default for this host; an explicitly entered custom proxy remains respected.
        use_tor = proxy_choice in ("", TOR_CHOICE)
        if use_tor:
            # Start/validate Tor before creating an isolated proxy identity.
            ensure_tor()

        last_wait: KatfileAccessError | None = None
        last_error: Exception | None = None
        max_attempts = 1 + (KATFILE_FRESH_EXIT_RETRIES if use_tor else 0)
        for attempt in range(max_attempts):
            options = self._build_yt_dlp_options(entry)
            if use_tor:
                # A distinct proxy auth token asks Tor for a separate circuit.
                options["proxy"] = fresh_exit()
                print(f"[KATFILE] attempt {attempt + 1}/{max_attempts} through isolated Tor identity")
            if attempt:
                self._schedule_queue_update(
                    item_id,
                    status=f"Katfile limited this exit; trying fresh Tor exit {attempt}/{KATFILE_FRESH_EXIT_RETRIES}",
                )
            else:
                self._schedule_queue_update(item_id, status="Resolving Katfile free download")
            try:
                info = download_from_page(
                    url,
                    options,
                    status_callback=lambda status: self._schedule_queue_update(item_id, status=status),
                )
                if info is not None:
                    return info
                # One-shot link spent on a cut transfer or a "Wrong IP" exit: another exit may work.
                last_error = RuntimeError("Katfile did not provide a downloadable free link.")
            except KatfileAccessError as exc:
                if not use_tor:
                    raise
                last_error = exc
                if exc.retry_after is not None:
                    last_wait = exc
            print(f"[KATFILE] exit {attempt + 1}/{max_attempts} failed ({last_error}); rotating identity")
        assert last_error is not None
        raise last_wait or last_error

    def _retry_waiting_item(self, item_id: str) -> None:
        """Return a rate-limited Katfile item to the queue after the host's wait expires."""
        self._waiting_retries.pop(item_id, None)
        if item_id not in self._queue_entries:
            return
        self._schedule_queue_update(item_id, status="Pending")
        # Check after the Pending status update. This also closes the race where
        # a queue-finished callback was already waiting on Tk's event loop.
        self.after(0, self._start_pending_queue_if_idle)

    def _start_pending_queue_if_idle(self) -> None:
        if self._stop_event.is_set() or self._is_downloading:
            return
        if any(entry["status"] == "Pending" for entry in self._queue_entries.values()):
            self.start_queue()

    def _queue_finished(self) -> None:
        keep_awake(False)
        self._is_downloading = False
        self.start_button.configure(state=tk.NORMAL)
        self.stop_button.configure(state=tk.DISABLED)
        if self._stop_event.is_set():
            self.title("Narmer__kun-downloader")
            self.progress_label.configure(text="Stopped. Fix the proxy/cookies and hit Retry ↻")
            return
        if any(entry["status"] == "Pending" for entry in self._queue_entries.values()):
            self.after(0, self.start_queue)
            return
        completed = sum(1 for entry in self._queue_entries.values() if entry["status"] == "Completed")
        problems = [entry for entry in self._queue_entries.values() if entry["status"].startswith(("Failed", "Partial"))]
        message = f"Queue finished. Completed: {completed}."
        waiting = [entry for entry in self._queue_entries.values() if entry.get("status", "").startswith("Waiting for Katfile")]
        if waiting:
            message += f" {len(waiting)} Katfile download(s) will retry automatically when the host's wait expires."
        if problems:
            message += f" Failed or partial: {len(problems)}.\n"
            # ponytail: first 10 in the dialog, the queue rows hold the rest
            message += "".join(f"\n{entry.get('title') or entry['url']}\n    {entry.get('error', '')[:200]}" for entry in problems[:10])
        self.title("Narmer__kun-downloader")
        (messagebox.showwarning if problems else messagebox.showinfo)("Queue finished", message)

    def _schedule_queue_update(self, item_id: str, name: str | None = None, status: str | None = None, platform: str | None = None) -> None:
        def update() -> None:
            entry = self._queue_entries[item_id]
            if name is not None:
                entry["title"] = name
            if status is not None:
                entry["status"] = status
            if platform is not None:
                entry["platform"] = platform
            values = (entry["url"], entry.get("platform", ""), entry.get("title", ""), entry.get("status", ""))
            state = entry.get("status", "")
            tags = ("done",) if state == "Completed" else ("bad",) if state.startswith(RETRYABLE) else ()
            self.queue_tree.item(item_id, values=values, tags=tags)

        self.after(0, update)

    def _update_global_status(self) -> None:
        total = max(self._progress_total, 1)
        self.queue_progress.configure(maximum=total, value=self._progress_completed)
        if self._progress_total:
            self.progress_label.configure(text=f"{self._progress_completed} of {self._progress_total} completed")
        else:
            self.progress_label.configure(text="Queue idle")

    # ------------------------------------------------------------------ HISTORY
    def _load_history(self) -> list[dict]:
        return load_history(HISTORY_FILE)

    def _save_history(self) -> None:
        save_history(self._history, HISTORY_FILE)

    def _refresh_history_view(self) -> None:
        self.history_list.delete(0, tk.END)
        for item in reversed(self._history):
            platform = item.get("platform") or "?"
            desc = f"[{platform}] {item['title']} ({item['ext']} {item['filesize']})"
            self.history_list.insert(tk.END, desc)

    def _remove_history_selected(self) -> None:
        # The list shows newest first: row i is _history[-1 - i].
        doomed = {len(self._history) - 1 - i for i in self.history_list.curselection()}
        if not doomed:
            messagebox.showinfo("Nothing selected", "Select one or more items in Recent library first.")
            return
        self._history = [item for i, item in enumerate(self._history) if i not in doomed]
        self._save_history()
        self._refresh_history_view()

    def _remove_history_all(self) -> None:
        if not self._history:
            messagebox.showinfo("Nothing to remove", "Recent library is already empty.")
            return
        if not messagebox.askyesno("Remove all", f"Remove all {len(self._history)} items from Recent library?"):
            return
        self._history = []
        self._save_history()
        self._refresh_history_view()

    def _selected_queue_ids(self) -> list[str]:
        selected = list(self.queue_tree.selection())
        if not selected:
            focused = self.queue_tree.focus()
            if focused:
                selected = [focused]
        return [item_id for item_id in selected if item_id in self._queue_entries]

    def _copy_to_clipboard(self, text: str, label: str) -> None:
        if not text:
            self.copy_feedback.configure(text=f"No {label.lower()} available")
            return
        self.clipboard_clear()
        self.clipboard_append(text)
        count = text.count("\n") + 1
        self.copy_feedback.configure(text=f"Copied {count} {label.lower()} to clipboard")
        self.after(3500, lambda: self.copy_feedback.configure(text=""))

    def _copy_queue_urls(self, _event=None) -> str:
        entries = [self._queue_entries[item_id] for item_id in self._selected_queue_ids()]
        if not entries:
            self.copy_feedback.configure(text="Select one or more queue rows first")
            return "break"
        self._copy_to_clipboard("\n".join(entry["url"] for entry in entries), "URL(s)")
        return "break"

    def _copy_queue_errors(self) -> None:
        entries = [self._queue_entries[item_id] for item_id in self._selected_queue_ids()]
        if not entries:
            self.copy_feedback.configure(text="Select a queue row first")
            return
        text = "\n\n".join(
            f"{entry['url']}\n{entry.get('error') or entry.get('status', 'No error details')}"
            for entry in entries
        )
        self._copy_to_clipboard(text, "error details")

    def _show_queue_menu(self, event) -> str:
        item_id = self.queue_tree.identify_row(event.y)
        if item_id:
            if item_id not in self.queue_tree.selection():
                self.queue_tree.selection_set(item_id)
            self.queue_tree.focus(item_id)
        menu = tk.Menu(self, tearoff=False, background=self._palette["card"], foreground=self._palette["text"])
        menu.add_command(label="Copy URL", command=self._copy_queue_urls)
        menu.add_command(label="Copy error details", command=self._copy_queue_errors)
        menu.add_command(label="Show details", command=self._show_selected_queue_details)
        try:
            menu.tk_popup(event.x_root, event.y_root)
        finally:
            menu.grab_release()
        return "break"

    def _show_queue_details(self, event) -> None:
        item_id = self.queue_tree.identify_row(event.y)
        if item_id:
            self.queue_tree.selection_set(item_id)
            self.queue_tree.focus(item_id)
            self._show_selected_queue_details()

    def _show_selected_queue_details(self) -> None:
        item_ids = self._selected_queue_ids()
        if not item_ids:
            self.copy_feedback.configure(text="Select a queue row to view details")
            return
        if len(item_ids) > 1:
            self.copy_feedback.configure(text="Choose one row to view details; copy actions support multiple rows")
            return
        entry = self._queue_entries[item_ids[0]]
        dialog = tk.Toplevel(self)
        dialog.title("Download details")
        dialog.geometry("760x430")
        dialog.minsize(580, 340)
        dialog.transient(self)
        dialog.configure(bg=self._palette["bg"])
        dialog.columnconfigure(0, weight=1)
        dialog.rowconfigure(3, weight=1)

        ttk.Label(dialog, text=entry.get("title") or "Download item", font=("Segoe UI", 13, "bold")).grid(
            row=0, column=0, sticky=tk.W, padx=14, pady=(14, 4),
        )
        ttk.Label(dialog, text=f"Status: {entry.get('status', 'Unknown')}").grid(
            row=1, column=0, sticky=tk.W, padx=14, pady=(0, 8),
        )
        url_box = ttk.Entry(dialog)
        url_box.grid(row=2, column=0, sticky=tk.EW, padx=14, pady=(0, 8))
        url_box.insert(0, entry["url"])
        url_box.configure(state="readonly")

        error_text = tk.Text(
            dialog, wrap=tk.WORD, height=10, font=("Segoe UI", 10),
            bg=self._palette["card"], fg=self._palette["text"],
            relief=tk.SOLID, borderwidth=1, padx=8, pady=8,
        )
        error_text.grid(row=3, column=0, sticky=tk.NSEW, padx=14, pady=(0, 10))
        error_text.insert("1.0", entry.get("error") or "No error details are recorded for this item.")
        error_text.configure(state=tk.DISABLED)

        actions = ttk.Frame(dialog)
        actions.grid(row=4, column=0, sticky=tk.EW, padx=14, pady=(0, 12))
        ttk.Button(actions, text="Copy URL", style="Soft.TButton", command=lambda: self._copy_to_clipboard(entry["url"], "URL")).pack(side=tk.LEFT)
        ttk.Button(
            actions, text="Copy error", style="Soft.TButton",
            command=lambda: self._copy_to_clipboard(entry.get("error") or entry.get("status", "No error details"), "error details"),
        ).pack(side=tk.LEFT, padx=6)
        ttk.Button(actions, text="Close", command=dialog.destroy).pack(side=tk.RIGHT)

    def _append_history(self, entry: dict) -> None:
        self._history.append(entry)
        self._history = self._history[-MAX_HISTORY:]
        self._save_history()
        self._refresh_history_view()

    # ------------------------------------------------------------------ HELPERS
    def _proxy(self) -> str | None:
        """The proxy URL for a download; "Tor" starts tor first (run from worker threads, never the UI)."""
        value = self.proxy_var.get().strip()
        if value == TOR_CHOICE:
            return ensure_tor()
        return value or None

    def _proxy_for_url(self, url: str) -> str | None:
        """Route onion services through Tor even when the optional proxy field is blank."""
        host = (urlparse(url).hostname or "").lower()
        onion = host.endswith(".onion")
        value = self.proxy_var.get().strip()
        if value:
            if value == TOR_CHOICE:
                return ensure_tor_socks() if onion else ensure_tor()
            return value
        # Blank means direct: only onions need Tor. Katfile starts Tor itself (_download_katfile).
        return ensure_tor_socks() if onion else None

    def _clear_fields(self) -> None:
        self.url_var.set("")
        self.proxy_var.set("")

    def _resolve_watermark_choice(self, platform: str) -> str | None:
        return resolve_watermark_choice(self.watermark_var.get(), platform)

    def _build_yt_dlp_options(self, entry: dict, *, attempt: dict[str, object] | None = None) -> dict:
        attempt = attempt or {
            "selected_format": self._selected_format(),
            "format_selector_override": None,
            "prefer_mp4_merge": True,
        }
        options = build_yt_dlp_options(
            download_dir=DOWNLOAD_DIR / entry.get("subdir", ""),
            selected_format=str(attempt["selected_format"]),
            platform=entry.get("platform"),
            format_selector_override=attempt.get("format_selector_override"),
            proxy_value=self._proxy_for_url(entry["url"]),
            subtitles=self.subtitles_var.get(),
            thumbnails=self.thumbnails_var.get(),
            watermark_filter_key=entry.get("watermark"),
            ffmpeg_location=self._ffmpeg_location,
            prefer_mp4_merge=bool(attempt.get("prefer_mp4_merge", True)),
            cookies_from_browser=self.cookies_browser_var.get().strip() or None,
            # yt-dlp calls every bare manifest "playlist": keep the name the folder listing gave.
            title=entry.get("title") if ".m3u8" in entry["url"] else None,
        )
        options["progress_hooks"] = [self._progress_hook]
        return options

    def _progress_hook(self, data: dict) -> None:
        if self._stop_event.is_set():
            raise StopRequested
        item_id = getattr(self._active, "item", None)
        if not item_id:
            return
        status = data.get("status")
        if status == "downloading":
            percent = data.get("_percent_str", "0%")
            self._schedule_queue_update(item_id, status=f"Downloading {percent.strip()}")
            self.after(0, lambda: self.title(f"Narmer__kun-downloader - {percent.strip()}"))
        elif status == "finished":
            self._schedule_queue_update(item_id, status="Processing")
            self.after(0, lambda: self.title("Narmer__kun-downloader - Processing"))

    def _direct_progress_hook(self, item_id: str, done: int, total: int | None) -> None:
        """Progress for direct media URLs, where yt-dlp's hooks never run."""
        if self._stop_event.is_set():
            raise StopRequested
        # The hook fires on every read block: only repaint on a visible change or
        # the Tk queue would drown in updates on a fast connection.
        if total:
            percent = f"{done / total * 100:.1f}%"
            marker: object = percent
            label = f"Downloading {percent}"
        else:
            percent = self._format_size(done)
            marker = done // (2 * 1024 * 1024)
            label = f"Downloading {percent}"
        if self._direct_progress_seen.get(item_id) == marker:
            return
        self._direct_progress_seen[item_id] = marker
        self._schedule_queue_update(item_id, status=label)
        self.after(0, lambda text=percent: self.title(f"Narmer__kun-downloader - {text}"))

    @staticmethod
    def _guess_platform(url: str) -> str:
        return guess_platform(url)

    @staticmethod
    def _format_size(size: int | None) -> str:
        return format_size(size)

    @staticmethod
    def _is_valid_url(url: str) -> bool:
        return is_valid_url(url)

    def _selected_format(self) -> str:
        if self.audio_mode_var.get():
            return "Audio only (.mp3)" if self._ffmpeg_available else "Audio only"
        return self._video_label_to_key.get(self.format_var.get(), self._video_formats[0])

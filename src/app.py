from __future__ import annotations

import threading
import tkinter as tk
from tkinter import messagebox, ttk

import yt_dlp

try:
    from .download_core import (
        DOWNLOAD_DIR,
        HISTORY_FILE,
        WATERMARK_CHOICES,
        build_download_attempts,
        build_yt_dlp_options,
        detect_ffmpeg_location,
        format_size,
        get_visible_formats,
        guess_platform,
        is_valid_url,
        load_history,
        normalize_url,
        resolve_watermark_choice,
        save_history,
    )
except ImportError:
    from download_core import (
        DOWNLOAD_DIR,
        HISTORY_FILE,
        WATERMARK_CHOICES,
        build_download_attempts,
        build_yt_dlp_options,
        detect_ffmpeg_location,
        format_size,
        get_visible_formats,
        guess_platform,
        is_valid_url,
        load_history,
        normalize_url,
        resolve_watermark_choice,
        save_history,
    )


class DownloadApp(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.title("Narmer__kun-downloader")
        self.geometry("840x650")
        self.resizable(False, False)

        self._history = self._load_history()
        self._queue_entries: dict[str, dict] = {}
        self._queue_order: list[str] = []
        self._item_counter = 0
        self._active_item: str | None = None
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

        self._build_ui()
        if not self._ffmpeg_available:
            self.after(0, lambda: messagebox.showwarning(
                "FFmpeg missing",
                "FFmpeg was not detected in PATH. Watermark removal and format merging may fail until FFmpeg is installed."
            ))

    # ------------------------------------------------------------------ UI SETUP
    def _build_ui(self) -> None:
        main = ttk.Frame(self, padding=12)
        main.pack(fill=tk.BOTH, expand=True)
        main.columnconfigure(1, weight=1)

        ttk.Label(main, text="Narmer__kun-downloader", font=("", 15, "bold")).grid(row=0, column=0, columnspan=3, sticky=tk.W)
        ttk.Label(main, text="Supported right now: YouTube, TikTok, Facebook, Instagram", foreground="#4b63b6").grid(row=1, column=0, columnspan=3, sticky=tk.W, pady=(2, 10))

        ttk.Label(main, text="Paste link:").grid(row=2, column=0, sticky=tk.W)
        self.url_var = tk.StringVar()
        ttk.Entry(main, textvariable=self.url_var, width=60).grid(row=2, column=1, sticky=tk.EW, pady=(0, 6))
        self.add_button = ttk.Button(main, text="Add to queue", command=self._add_to_queue)
        self.add_button.grid(row=2, column=2, padx=(8, 0))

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
        ttk.Entry(proxy_frame, textvariable=self.proxy_var).grid(row=0, column=1, sticky=tk.EW, pady=6)

        controls = ttk.Frame(main)
        controls.grid(row=7, column=0, columnspan=3, pady=(6, 12))
        self.start_button = ttk.Button(controls, text="Download", command=self.start_queue)
        self.start_button.grid(row=0, column=0, padx=4)
        ttk.Button(controls, text="Clear draft", command=self._clear_fields).grid(row=0, column=1, padx=4)

        queue_frame = ttk.LabelFrame(main, text="Active queue")
        queue_frame.grid(row=8, column=0, columnspan=3, sticky=tk.NSEW, pady=(6, 12))
        queue_frame.columnconfigure(0, weight=1)
        queue_frame.rowconfigure(0, weight=1)

        columns = ("link", "platform", "name", "status")
        self.queue_tree = ttk.Treeview(queue_frame, columns=columns, show="headings", height=8)
        self.queue_tree.heading("link", text="Link")
        self.queue_tree.heading("platform", text="Platform")
        self.queue_tree.heading("name", text="Name")
        self.queue_tree.heading("status", text="Status")
        self.queue_tree.column("link", width=340, anchor=tk.W)
        self.queue_tree.column("platform", width=140, anchor=tk.W)
        self.queue_tree.column("name", width=210, anchor=tk.W)
        self.queue_tree.column("status", width=150, anchor=tk.W)
        self.queue_tree.grid(row=0, column=0, sticky=tk.NSEW, padx=6, pady=6)

        queue_scroll = ttk.Scrollbar(queue_frame, orient=tk.VERTICAL, command=self.queue_tree.yview)
        queue_scroll.grid(row=0, column=1, sticky=tk.NS)
        self.queue_tree.configure(yscrollcommand=queue_scroll.set)

        progress_frame = ttk.Frame(queue_frame)
        progress_frame.grid(row=1, column=0, columnspan=2, sticky=tk.EW, padx=6, pady=(0, 6))
        progress_frame.columnconfigure(0, weight=1)
        self.queue_progress = ttk.Progressbar(progress_frame, maximum=1)
        self.queue_progress.grid(row=0, column=0, sticky=tk.EW)
        self.progress_label = ttk.Label(progress_frame, text="Queue idle")
        self.progress_label.grid(row=1, column=0, sticky=tk.W, pady=(4, 0))

        history_frame = ttk.LabelFrame(main, text="Recent library")
        history_frame.grid(row=9, column=0, columnspan=3, sticky=tk.NSEW)
        history_frame.columnconfigure(0, weight=1)
        history_frame.rowconfigure(0, weight=1)

        self.history_list = tk.Listbox(history_frame, height=9)
        self.history_list.grid(row=0, column=0, sticky=tk.NSEW, padx=6, pady=6)
        history_scroll = ttk.Scrollbar(history_frame, orient=tk.VERTICAL, command=self.history_list.yview)
        history_scroll.grid(row=0, column=1, sticky=tk.NS)
        self.history_list.configure(yscrollcommand=history_scroll.set)

        self._refresh_history_view()

    # ------------------------------------------------------------------ QUEUE MANAGEMENT
    def _add_to_queue(self) -> None:
        url = self.url_var.get().strip()
        if not url:
            messagebox.showwarning("Input required", "Please provide a video or playlist URL.")
            return
        if not self._is_valid_url(url):
            messagebox.showerror("Invalid URL", "The provided URL is not valid.")
            return

        cleaned = self._normalize_url(url)
        if cleaned is None:
            return

        self.add_button.configure(state=tk.DISABLED)
        threading.Thread(target=self._resolve_and_enqueue, args=(cleaned,), daemon=True).start()

    def _normalize_url(self, url: str) -> str | None:
        try:
            return normalize_url(url)
        except ValueError as exc:
            messagebox.showerror("Unsupported link", str(exc))
            return None

    def _resolve_and_enqueue(self, url: str) -> None:
        try:
            options = {
                "quiet": True,
                "skip_download": True,
                "extract_flat": "in_playlist",
                "noplaylist": False,
            }
            with yt_dlp.YoutubeDL(options) as ydl:
                info = ydl.extract_info(url, download=False)
        except Exception as exc:  # noqa: BLE001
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
            self.after(0, lambda: self._prompt_playlist_selection(playlist_title, prepared))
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

    def _prompt_playlist_selection(self, title: str, entries: list[dict]) -> None:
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
                self._enqueue_entry(entry["url"], entry.get("title", ""), entry.get("platform", self._guess_platform(entry["url"])))
            self.url_var.set("")
            dialog.destroy()
            self.add_button.configure(state=tk.NORMAL)

        def cancel() -> None:
            dialog.destroy()
            self.add_button.configure(state=tk.NORMAL)

        ttk.Button(button_row, text="Add selected", command=confirm).pack(side=tk.RIGHT)
        ttk.Button(button_row, text="Cancel", command=cancel).pack(side=tk.RIGHT, padx=(0, 8))

        dialog.protocol("WM_DELETE_WINDOW", cancel)

    def _enqueue_entry(self, url: str, title: str, platform: str) -> None:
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
        self.start_button.configure(state=tk.DISABLED)
        self._progress_total = len(pending)
        self._progress_completed = 0
        self._update_global_status()
        threading.Thread(target=self._process_queue, daemon=True).start()

    def _process_queue(self) -> None:
        while True:
            pending = [eid for eid in self._queue_order if self._queue_entries[eid]["status"] == "Pending"]
            if not pending:
                break
            item_id = pending[0]
            entry = self._queue_entries[item_id]
            self._active_item = item_id
            self._schedule_queue_update(item_id, status="Starting")

            try:
                info = None
                last_error: Exception | None = None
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
                if info is None and last_error is not None:
                    raise last_error
            except Exception as exc:  # noqa: BLE001
                self._schedule_queue_update(item_id, status="Failed")
                self.after(0, lambda msg=str(exc), url=entry["url"]: messagebox.showerror("Download failed", f"{url}\n\n{msg}"))
            else:
                title = info.get("title", entry["title"] or "unknown")
                filesize = self._format_size(info.get("filesize"))
                platform = entry.get("platform") or self._guess_platform(entry["url"])
                self._schedule_queue_update(item_id, name=title, status="Completed", platform=platform)
                history_entry = {
                    "title": title,
                    "ext": info.get("ext", ""),
                    "filesize": filesize,
                    "platform": platform,
                }
                self.after(0, lambda item=history_entry: self._append_history(item))
            finally:
                self._active_item = None
                self._progress_completed += 1
                self.after(0, self._update_global_status)

        self.after(0, self._queue_finished)

    def _queue_finished(self) -> None:
        self._is_downloading = False
        self.start_button.configure(state=tk.NORMAL)
        completed = sum(1 for entry in self._queue_entries.values() if entry["status"] == "Completed")
        failed = sum(1 for entry in self._queue_entries.values() if entry["status"] == "Failed")
        message = f"Queue finished. Completed: {completed}."
        if failed:
            message += f" Failed: {failed}."
        self.title("Narmer__kun-downloader")
        messagebox.showinfo("Queue finished", message)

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
            self.queue_tree.item(item_id, values=values)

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

    def _append_history(self, entry: dict) -> None:
        self._history.append(entry)
        self._history = self._history[-MAX_HISTORY:]
        self._save_history()
        self._refresh_history_view()

    # ------------------------------------------------------------------ HELPERS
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
            download_dir=DOWNLOAD_DIR,
            selected_format=str(attempt["selected_format"]),
            platform=entry.get("platform"),
            format_selector_override=attempt.get("format_selector_override"),
            proxy_value=self.proxy_var.get().strip() or None,
            subtitles=self.subtitles_var.get(),
            thumbnails=self.thumbnails_var.get(),
            watermark_filter_key=entry.get("watermark"),
            ffmpeg_location=self._ffmpeg_location,
            prefer_mp4_merge=bool(attempt.get("prefer_mp4_merge", True)),
        )
        options["progress_hooks"] = [self._progress_hook]
        return options

    def _progress_hook(self, data: dict) -> None:
        item_id = self._active_item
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

from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import tkinter as tk
from pathlib import Path
from tkinter import messagebox, ttk
from urllib.parse import urlparse

import yt_dlp


ROOT = Path(__file__).resolve().parent.parent
DOWNLOAD_DIR = ROOT / "downloads"
DOWNLOAD_DIR.mkdir(parents=True, exist_ok=True)

HISTORY_FILE = ROOT / "history.json"
MAX_HISTORY = 500
SETTINGS_FILE = ROOT / "settings.json"

FORMATS = {
    "Best": "bestvideo+bestaudio/best",
    "Audio only": "bestaudio/best",
    "Video <= 720p": "bv*[height<=720]+ba/b[height<=720]",
}

PLATFORM_LABELS = {
    "youtube.com": "YouTube",
    "youtu.be": "YouTube",
    "m.youtube.com": "YouTube",
    "music.youtube.com": "YouTube Music",
    "twitter.com": "X (Twitter)",
    "x.com": "X (Twitter)",
    "instagram.com": "Instagram",
    "www.instagram.com": "Instagram",
    "facebook.com": "Facebook",
    "fb.watch": "Facebook Watch",
    "tiktok.com": "TikTok",
    "www.tiktok.com": "TikTok",
    "reddit.com": "Reddit",
    "vimeo.com": "Vimeo",
    "soundcloud.com": "SoundCloud",
    "bandcamp.com": "Bandcamp",
}


class DownloadApp(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.title("Download Visual")
        self.geometry("800x610")
        self.resizable(False, False)

        self._history = self._load_history()
        self._queue_order: list[str] = []
        self._queue_entries: dict[str, dict] = {}
        self._item_counter = 0
        self._active_entry_id: str | None = None
        self._is_downloading = False
        self._progress_total = 0
        self._progress_completed = 0
        self._session_settings = self._load_settings()
        self._settings_job: str | None = None
        self._settings_ready = False

        self._build_ui()
        self._apply_settings()
        self._settings_ready = True

    # ------------------------------------------------------------------ UI helpers
    def _build_ui(self) -> None:
        main = ttk.Frame(self, padding=12)
        main.pack(fill=tk.BOTH, expand=True)
        main.columnconfigure(1, weight=1)

        ttk.Label(main, text="Video or playlist URL:").grid(row=0, column=0, sticky=tk.W)
        self.url_var = tk.StringVar()
        entry_row = ttk.Frame(main)
        entry_row.grid(row=0, column=1, sticky=tk.EW, pady=(0, 6))
        entry_row.columnconfigure(0, weight=1)
        self.url_entry = ttk.Entry(entry_row, textvariable=self.url_var, width=60)
        self.url_entry.grid(row=0, column=0, sticky=tk.EW)
        ttk.Button(entry_row, text="Paste", command=self._paste_clipboard).grid(row=0, column=1, padx=(6, 0))
        ttk.Button(entry_row, text="History", command=self._show_history_menu).grid(row=0, column=2, padx=(6, 0))
        ttk.Button(entry_row, text="Downloads", command=self._open_download_folder).grid(row=0, column=3, padx=(6, 0))

        self.add_button = ttk.Button(main, text="Add", command=self._add_to_queue)
        self.add_button.grid(row=0, column=2, padx=(8, 0))

        ttk.Label(main, text="Output format:").grid(row=1, column=0, sticky=tk.W)
        self.format_var = tk.StringVar(value="Best")
        ttk.Combobox(
            main,
            textvariable=self.format_var,
            values=list(FORMATS.keys()),
            state="readonly",
            width=20,
        ).grid(row=1, column=1, sticky=tk.W)

        options_frame = ttk.Frame(main)
        options_frame.grid(row=2, column=0, columnspan=3, sticky=tk.W, pady=(4, 6))
        self.subtitles_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(options_frame, text="Download subtitles", variable=self.subtitles_var).grid(row=0, column=0, padx=(0, 12))
        self.thumbnails_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(options_frame, text="Download thumbnails", variable=self.thumbnails_var).grid(row=0, column=1)
        self.open_folder_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(options_frame, text="Open folder after queue", variable=self.open_folder_var).grid(row=0, column=2, padx=(12, 0))

        proxy_frame = ttk.LabelFrame(main, text="Proxy (optional)")
        proxy_frame.grid(row=3, column=0, columnspan=3, sticky=tk.EW, pady=(8, 6))
        proxy_frame.columnconfigure(1, weight=1)

        ttk.Label(proxy_frame, text="HTTP/HTTPS proxy:").grid(row=0, column=0, sticky=tk.W, padx=(6, 4), pady=6)
        self.proxy_var = tk.StringVar()
        ttk.Entry(proxy_frame, textvariable=self.proxy_var).grid(row=0, column=1, sticky=tk.EW, pady=6)

        controls = ttk.Frame(main)
        controls.grid(row=4, column=0, columnspan=3, pady=(6, 12))
        self.start_button = ttk.Button(controls, text="Start", command=self.start_queue)
        self.start_button.grid(row=0, column=0, padx=4)
        ttk.Button(controls, text="Clear input", command=self._clear_fields).grid(row=0, column=1, padx=4)
        ttk.Button(controls, text="Remove selected", command=self._remove_selected).grid(row=0, column=2, padx=4)
        ttk.Button(controls, text="Clear queue", command=self._clear_queue).grid(row=0, column=3, padx=4)

        queue_frame = ttk.LabelFrame(main, text="Download queue")
        queue_frame.grid(row=5, column=0, columnspan=3, sticky=tk.NSEW, pady=(6, 12))
        queue_frame.columnconfigure(0, weight=1)
        queue_frame.rowconfigure(0, weight=1)

        columns = ("link", "platform", "name", "status")
        self.queue_tree = ttk.Treeview(queue_frame, columns=columns, show="headings", height=8)
        self.queue_tree.heading("link", text="Link")
        self.queue_tree.heading("platform", text="Platform")
        self.queue_tree.heading("name", text="Name")
        self.queue_tree.heading("status", text="Status")
        self.queue_tree.column("link", width=320, anchor=tk.W)
        self.queue_tree.column("platform", width=120, anchor=tk.W)
        self.queue_tree.column("name", width=200, anchor=tk.W)
        self.queue_tree.column("status", width=140, anchor=tk.W)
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

        history_frame = ttk.LabelFrame(main, text="Recent downloads")
        history_frame.grid(row=6, column=0, columnspan=3, sticky=tk.NSEW)
        history_frame.columnconfigure(0, weight=1)
        history_frame.rowconfigure(0, weight=1)

        self.history_list = tk.Listbox(history_frame, height=9)
        self.history_list.grid(row=0, column=0, sticky=tk.NSEW, padx=6, pady=6)
        history_scroll = ttk.Scrollbar(history_frame, orient=tk.VERTICAL, command=self.history_list.yview)
        history_scroll.grid(row=0, column=1, sticky=tk.NS)
        self.history_list.configure(yscrollcommand=history_scroll.set)

        self._refresh_history_view()

    # ------------------------------------------------------------------ Queue management
    def _add_to_queue(self) -> None:
        url = self.url_var.get().strip()
        if not url:
            messagebox.showwarning("Input required", "Please provide a video or playlist URL.")
            return
        if not self._is_valid_url(url):
            messagebox.showerror("Invalid URL", "The provided URL is not valid.")
            return

        self.add_button.configure(state=tk.DISABLED)
        threading.Thread(target=self._resolve_and_enqueue, args=(url,), daemon=True).start()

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
            self.after(0, lambda err=exc: self._handle_add_error(url, err))
            return

        if not info:
            self.after(0, lambda: self._handle_add_error(url, RuntimeError("No metadata returned")))
            return

        entries = info.get("entries") or []
        if entries:
            playlist_title = info.get("title", "Playlist")
            prepared_entries: list[dict] = []
            for entry in entries:
                video_url = entry.get("webpage_url") or entry.get("url")
                if not video_url:
                    continue
                title = entry.get("title", "unknown")
                prepared_entries.append({"url": video_url, "title": title})

            if not prepared_entries:
                self.after(0, lambda: self._handle_add_error(url, RuntimeError("Playlist has no downloadable entries")))
            else:
                self.after(0, lambda: self._prompt_playlist_selection(playlist_title, prepared_entries))
        else:
            title = info.get("title")
            self.after(0, lambda: self._finish_single_add(url, title))

    def _handle_add_error(self, url: str, exc: Exception) -> None:
        messagebox.showerror("Add failed", f"{url}\n\n{exc}")
        self.add_button.configure(state=tk.NORMAL)

    def _finish_single_add(self, url: str, title: str | None) -> None:
        self._enqueue_entry(url, title)
        self.url_var.set("")
        self.add_button.configure(state=tk.NORMAL)

    def _prompt_playlist_selection(self, title: str, entries: list[dict]) -> None:
        dialog = tk.Toplevel(self)
        dialog.title(f"Select items from {title}")
        dialog.geometry("560x420")
        dialog.transient(self)
        dialog.grab_set()

        ttk.Label(dialog, text=f"Select the videos to add ({len(entries)} available):").pack(anchor=tk.W, padx=12, pady=(12, 4))

        listbox = tk.Listbox(dialog, selectmode=tk.EXTENDED, height=16)
        listbox.pack(fill=tk.BOTH, expand=True, padx=12)
        for idx, entry in enumerate(entries):
            name = entry.get("title", f"Item {idx+1}")
            listbox.insert(tk.END, name)
        listbox.select_set(0, tk.END)

        button_row = ttk.Frame(dialog)
        button_row.pack(fill=tk.X, padx=12, pady=12)

        def select_all() -> None:
            listbox.select_set(0, tk.END)

        def clear_selection() -> None:
            listbox.selection_clear(0, tk.END)

        def confirm() -> None:
            selected = listbox.curselection()
            if not selected:
                messagebox.showwarning("Nothing selected", "Pick at least one video to add.")
                return
            for idx in selected:
                entry = entries[idx]
                self._enqueue_entry(entry["url"], entry.get("title"))
            self.url_var.set("")
            dialog.destroy()
            self.add_button.configure(state=tk.NORMAL)

        def cancel() -> None:
            dialog.destroy()
            self.add_button.configure(state=tk.NORMAL)

        ttk.Button(button_row, text="Select all", command=select_all).pack(side=tk.LEFT)
        ttk.Button(button_row, text="Clear", command=clear_selection).pack(side=tk.LEFT, padx=(8, 0))
        ttk.Button(button_row, text="Add selected", command=confirm).pack(side=tk.RIGHT)
        ttk.Button(button_row, text="Cancel", command=cancel).pack(side=tk.RIGHT, padx=(0, 8))

        dialog.protocol("WM_DELETE_WINDOW", cancel)

    def _enqueue_entry(self, url: str, preset_name: str | None) -> None:
        item_id = f"item_{self._item_counter}"
        self._item_counter += 1
        entry = {
            "id": item_id,
            "url": url,
            "name": preset_name or "",
            "status": "Pending",
        }
        self._queue_entries[item_id] = entry
        self._queue_order.append(item_id)
        values = (url, entry["name"], entry["status"])
        self.queue_tree.insert("", tk.END, iid=item_id, values=values)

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
            self._active_entry_id = item_id
            self._schedule_queue_update(item_id, status="Starting")

            try:
                opts = self._build_yt_dlp_options()
                with yt_dlp.YoutubeDL(opts) as ydl:
                    info = ydl.extract_info(entry["url"], download=True)
            except Exception as exc:  # noqa: BLE001
                error_text = str(exc)
                self._schedule_queue_update(item_id, status="Failed")
                self.after(0, lambda msg=error_text, url=entry["url"]: messagebox.showerror("Download failed", f"{url}\n\n{msg}"))
            else:
                title = info.get("title", entry.get("name", "unknown"))
                filesize = self._format_size(info.get("filesize"))
                self._schedule_queue_update(item_id, name=title, status="Completed")
                history_entry = {
                    "title": title,
                    "ext": info.get("ext", ""),
                    "filesize": filesize,
                }
                self.after(0, lambda item=history_entry: self._append_history(item))
            finally:
                self._active_entry_id = None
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
        self.title("Download Visual")
        messagebox.showinfo("Queue finished", message)

    def _schedule_queue_update(self, item_id: str, name: str | None = None, status: str | None = None) -> None:
        def update() -> None:
            entry = self._queue_entries[item_id]
            if name is not None:
                entry["name"] = name
            if status is not None:
                entry["status"] = status
            values = (entry["url"], entry.get("name", ""), entry.get("status", ""))
            self.queue_tree.item(item_id, values=values)

        self.after(0, update)

    def _update_global_status(self) -> None:
        total = max(self._progress_total, 1)
        self.queue_progress.configure(maximum=total, value=self._progress_completed)
        if self._progress_total:
            self.progress_label.configure(text=f"{self._progress_completed} of {self._progress_total} completed")
        else:
            self.progress_label.configure(text="Queue idle")

    # ------------------------------------------------------------------ History
    def _load_history(self) -> list[dict]:
        if not HISTORY_FILE.exists():
            return []
        try:
            return json.loads(HISTORY_FILE.read_text(encoding="utf-8"))[:MAX_HISTORY]
        except json.JSONDecodeError:
            return []

    def _save_history(self) -> None:
        HISTORY_FILE.write_text(json.dumps(self._history[-MAX_HISTORY:], indent=2), encoding="utf-8")

    def _refresh_history_view(self) -> None:
        self.history_list.delete(0, tk.END)
        for item in reversed(self._history):
            desc = f"{item['title']} ({item['ext']} {item['filesize']})"
            self.history_list.insert(tk.END, desc)

    def _append_history(self, entry: dict) -> None:
        self._history.append(entry)
        self._history = self._history[-MAX_HISTORY:]
        self._save_history()
        self._refresh_history_view()

    def _clear_fields(self) -> None:
        self.url_var.set("")
        self.proxy_var.set("")

    # ------------------------------------------------------------------ Download helpers
    def _build_yt_dlp_options(self) -> dict:
        proxy_value = self.proxy_var.get().strip() or None
        options: dict = {
            "format": FORMATS[self.format_var.get()],
            "outtmpl": str(DOWNLOAD_DIR / "%(title)s.%(ext)s"),
            "noplaylist": True,
            "progress_hooks": [self._progress_hook],
            "overwrites": False,
            "quiet": False,
        }
        if proxy_value:
            options["proxy"] = proxy_value
        if self.subtitles_var.get():
            options.update({
                "writesubtitles": True,
                "writeautomaticsub": True,
                "allsubtitles": True,
            })
        if self.thumbnails_var.get():
            options["writethumbnail"] = True
        return options

    def _progress_hook(self, data: dict) -> None:
        item_id = self._active_entry_id
        if not item_id:
            return
        status = data.get("status")
        if status == "downloading":
            percent = data.get("_percent_str", "0%")
            self._schedule_queue_update(item_id, status=f"Downloading {percent.strip()}")
            self.after(0, lambda: self.title(f"Download Visual - {percent.strip()}"))
        elif status == "finished":
            self._schedule_queue_update(item_id, status="Processing")
            self.after(0, lambda: self.title("Download Visual - Processing"))

    # ------------------------------------------------------------------ Utilities
    @staticmethod
    def _format_size(size: int | None) -> str:
        if not size or size <= 0:
            return "?"
        value = float(size)
        for unit in ["B", "KB", "MB", "GB"]:
            if value < 1024:
                return f"{value:.1f} {unit}"
            value /= 1024
        return f"{value:.1f} TB"

    @staticmethod
    def _is_valid_url(url: str) -> bool:
        parsed = urlparse(url)
        return parsed.scheme in {"http", "https"} and bool(parsed.netloc)


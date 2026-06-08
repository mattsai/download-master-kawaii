from __future__ import annotations

import concurrent.futures
import base64
import html
import html.parser
import io
import json
import hashlib
import os
import re
import shutil
import socket
import subprocess
import tarfile
import threading
import time
import tkinter as tk
import urllib.request
from pathlib import Path
from tkinter import messagebox, ttk
from urllib.parse import urljoin, urlparse, unquote

import yt_dlp

VIDEO_EXTS = {".mp4", ".webm", ".avi", ".mov", ".mkv", ".flv", ".wmv", ".m4v", ".3gp", ".mpeg"}
AUDIO_EXTS = {".mp3", ".m4a", ".aac", ".ogg", ".wav", ".flac"}

try:
    from .download_core import (
        DOWNLOAD_DIR,
        FORMATS,
        HISTORY_FILE,
        CONFIG_FILE,
        MAX_HISTORY,
        WATERMARK_CHOICES,
        build_yt_dlp_options,
        detect_ffmpeg_location,
        format_size,
        guess_platform,
        is_valid_url,
        load_config,
        load_history,
        normalize_url,
        resolve_watermark_choice,
        save_config,
        save_history,
    )
except ImportError:
    from download_core import (
        DOWNLOAD_DIR,
        FORMATS,
        HISTORY_FILE,
        CONFIG_FILE,
        MAX_HISTORY,
        WATERMARK_CHOICES,
        build_yt_dlp_options,
        detect_ffmpeg_location,
        format_size,
        guess_platform,
        is_valid_url,
        load_config,
        load_history,
        normalize_url,
        resolve_watermark_choice,
        save_config,
        save_history,
    )


class DownloadApp(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.title("Narmer__kun-downloader")
        self.geometry("840x650")
        self.update_idletasks()
        self.geometry(
            f"+{(self.winfo_screenwidth() - 840) // 2}"
            f"+{(self.winfo_screenheight() - 650) // 2}"
        )
        self.resizable(False, False)

        self._tor_process = None
        self._cfg = load_config()
        self._history: list[dict] = []
        if self._cfg.get("save_history"):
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
        if self._ffmpeg_location:
            os.environ["FFMPEG_LOCATION"] = str(self._ffmpeg_location)
            ffmpeg_dir = str(self._ffmpeg_location)
            if ffmpeg_dir not in os.environ.get("PATH", ""):
                os.environ["PATH"] = ffmpeg_dir + os.pathsep + os.environ.get("PATH", "")

        self._build_ui()
        if not self._ffmpeg_available:
            self.after(0, lambda: messagebox.showwarning(
                "FFmpeg missing",
                "FFmpeg was not detected in PATH. Watermark removal and format merging may fail until FFmpeg is installed."
            ))

    def destroy(self) -> None:
        if self._tor_process and self._tor_process.poll() is None:
            self._tor_process.terminate()
            try:
                self._tor_process.wait(timeout=5)
            except Exception:
                self._tor_process.kill()
        super().destroy()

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
        self.format_var = tk.StringVar(value="Best")
        ttk.Combobox(
            main,
            textvariable=self.format_var,
            values=list(FORMATS.keys()),
            state="readonly",
            width=24,
        ).grid(row=3, column=1, sticky=tk.W)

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
        self.history_var = tk.BooleanVar(value=self._cfg.get("save_history", False))
        def _toggle_history():
            self._cfg["save_history"] = self.history_var.get()
            save_config(self._cfg)
            if self.history_var.get():
                self._history = self._load_history()
            else:
                self._history.clear()
            self._refresh_history_view()
        ttk.Checkbutton(options_frame, text="Save history", variable=self.history_var, command=_toggle_history).grid(row=0, column=2, padx=(12, 0))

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
        raw = self.url_var.get().strip()
        if not raw:
            messagebox.showwarning("Input required", "Please provide a video or playlist URL.")
            return

        urls = [u.strip() for u in raw.replace("\n", "\r").split("\r") if u.strip()]
        if not urls:
            return

        added = 0
        for url in urls:
            if not self._is_valid_url(url):
                continue
            cleaned = self._normalize_url(url)
            if cleaned is None:
                continue
            item_id = self._enqueue_raw_entry(cleaned)
            threading.Thread(target=self._resolve_entry, args=(item_id,), daemon=True).start()
            added += 1

        if added:
            self.url_var.set("")
        if added > 1:
            messagebox.showinfo("Added", f"Added {added} URLs to the queue.")

    def _enqueue_raw_entry(self, url: str, platform: str | None = None,
                           original_url: str | None = None) -> str:
        """Add a URL to the queue immediately with 'Resolving...' status."""
        item_id = f"item_{self._item_counter}"
        self._item_counter += 1
        p = platform or self._guess_platform(url)
        entry = {
            "id": item_id,
            "url": url,
            "title": "",
            "platform": p,
            "status": "Resolving...",
            "watermark": self._resolve_watermark_choice(p),
            "proxy": self.proxy_var.get().strip() or None,
            "original_url": original_url or url,
        }
        self._queue_entries[item_id] = entry
        self._queue_order.append(item_id)
        self.queue_tree.insert("", tk.END, iid=item_id,
                               values=(url, p, "", "Resolving..."))
        self.url_var.set("")
        return item_id

    def _resolve_entry(self, item_id: str) -> None:
        """Resolve a raw URL to find the actual video source (async)."""
        entry = self._queue_entries.get(item_id)
        if not entry:
            return
        url = entry["url"]

        # Step 1 — yt-dlp for ALL sites (fast)
        for proxy_try in (None, self._ensure_tor()):
            print(f"[yt-dlp] trying{'' if not proxy_try else ' via Tor'}...")
            info = self._try_ytdlp_extract(url, proxy=proxy_try)
            if info:
                self._handle_ytdlp_result(item_id, url, info)
                return

        # Step 2 — static HTML scraping
        print(f"[scrape] {url}")
        scraped = self._scrape_video_sources(url)
        if scraped:
            self._on_resolved(item_id, scraped)
            return

        # Step 3 — scrape through Tor with retries
        tor_proxy = self._ensure_tor()
        tag = "tor" if tor_proxy else "scrape"
        for attempt in range(1, 4):
            label = "Tor" if tor_proxy else "scrape"
            print(f"[{tag}] no video, retry {attempt}/3 in 6s...")
            time.sleep(6)
            scraped = self._scrape_video_sources(url, proxy=tor_proxy)
            if scraped:
                self._on_resolved(item_id, scraped)
                return
            print(f"[{tag}] still no video after retry {attempt}")

        # Resolution failed
        self.after(0, lambda: self._schedule_queue_update(
            item_id, status="Failed", platform=entry.get("platform")))
        print(f"[error] No video sources found on {url}")

    def _on_resolved(self, item_id: str, sources: list[dict]) -> None:
        """Update queue entry with resolved video info."""
        if not sources:
            return
        src = sources[0]  # Take best source
        p = self._guess_platform(src["url"])
        self.after(0, lambda: self._schedule_queue_update(
            item_id, url=src["url"], title=src["title"],
            platform=p, status="Pending"))

    def _handle_ytdlp_result(self, item_id: str, url: str, info: dict) -> None:
        """Process yt-dlp result — update entry or show playlist dialog."""
        entries = info.get("entries") or []
        if entries:
            # Playlist — show selection dialog on main thread
            self.after(0, lambda: self._prompt_playlist_selection(
                info.get("title", "Playlist"),
                [{
                    "url": e.get("webpage_url") or e.get("url"),
                    "title": e.get("title", "unknown"),
                    "platform": self._guess_platform(e.get("webpage_url") or e.get("url", "")),
                } for e in entries if e.get("webpage_url") or e.get("url")],
                after_add=lambda: self._schedule_queue_update(item_id, status="Removed"),
            ))
            self.after(0, lambda: self._schedule_queue_update(
                item_id, status="Playlist expanded"))
        else:
            title = info.get("title")
            p = self._guess_platform(url)
            self.after(0, lambda: self._schedule_queue_update(
                item_id, url=url, title=title or "",
                platform=p, status="Pending"))

    def _normalize_url(self, url: str) -> str | None:
        try:
            return normalize_url(url)
        except ValueError as exc:
            messagebox.showerror("Unsupported link", str(exc))
            return None

    def _try_ytdlp_extract(self, url: str, proxy: str | None = None) -> dict | None:
        """Try yt-dlp extraction with increasingly aggressive fallback options."""
        attempts = [
            {"quiet": True, "skip_download": True, "extract_flat": "in_playlist", "noplaylist": False},
            {"quiet": True, "skip_download": True, "extract_flat": False, "noplaylist": True,
             "ignore_no_formats_error": True},
            {"quiet": True, "skip_download": True, "extract_flat": False, "noplaylist": True,
             "force_generic_extractor": True, "ignore_no_formats_error": True},
        ]
        for opts in attempts:
            if proxy:
                opts = {**opts, "proxy": proxy}
            try:
                with yt_dlp.YoutubeDL(opts) as ydl:
                    info = ydl.extract_info(url, download=False)
                if _ytdlp_result_is_valid(info):
                    return info
            except Exception:
                continue
        return None

    @staticmethod
    def _decode_chunked(data: bytes) -> bytes:
        """Decode HTTP chunked transfer encoding."""
        result = b""
        pos = 0
        while pos < len(data):
            eol = data.find(b"\r\n", pos)
            if eol == -1:
                break
            try:
                chunk_size = int(data[pos:eol], 16)
            except ValueError:
                break
            pos = eol + 2
            if chunk_size == 0:
                break
            result += data[pos:pos + chunk_size]
            pos += chunk_size + 2
        return result

    @staticmethod
    def _fetch_url(url: str, proxy: str | None = None, timeout: int = 15) -> str | None:
        """Fetch a page, supporting SOCKS5 via raw sockets (no PySocks needed)."""
        import gzip as _gzip
        parsed = urlparse(url)

        browser_headers = (
            f"Host: {parsed.hostname}\r\n"
            "User-Agent: Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/120.0.0.0 Safari/537.36\r\n"
            "Accept: text/html,application/xhtml+xml,application/xml;q=0.9,"
            "image/avif,image/webp,image/apng,*/*;q=0.8\r\n"
            "Accept-Language: en-US,en;q=0.9\r\n"
            "Accept-Encoding: gzip, deflate\r\n"
            "Connection: close\r\n"
            "Upgrade-Insecure-Requests: 1\r\n"
        )

        if proxy and proxy.startswith("socks"):
            # SOCKS5 tunnel via raw sockets
            import ssl as _ssl
            pu = urlparse(proxy)
            socks_host = pu.hostname or "127.0.0.1"
            socks_port = pu.port or 9050
            dest_host = parsed.hostname
            dest_port = parsed.port or (443 if parsed.scheme == "https" else 80)

            try:
                s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                s.settimeout(timeout)
                s.connect((socks_host, socks_port))

                # SOCKS5 handshake (no auth)
                s.sendall(b"\x05\x01\x00")
                if s.recv(2) != b"\x05\x00":
                    raise OSError("SOCKS5 handshake rejected")

                # Connect request (domain)
                hb = dest_host.encode() if isinstance(dest_host, str) else dest_host
                s.sendall(b"\x05\x01\x00\x03" + bytes([len(hb)]) + hb + dest_port.to_bytes(2, "big"))
                resp = s.recv(4)
                if resp[1] != 0x00:
                    raise OSError(f"SOCKS5 connect rejected: {resp.hex()}")

                # Drain remaining address bytes
                atyp = resp[3]
                if atyp == 1:
                    s.recv(6)
                elif atyp == 3:
                    alen = s.recv(1)[0]
                    s.recv(alen + 2)
                elif atyp == 4:
                    s.recv(18)

                # Wrap with SSL if HTTPS
                if parsed.scheme == "https":
                    ctx = _ssl.create_default_context()
                    ctx.check_hostname = False
                    ctx.verify_mode = _ssl.CERT_NONE
                    s = ctx.wrap_socket(s, server_hostname=dest_host)

                # Send HTTP request with browser-like headers
                path = parsed.path or "/"
                if parsed.query:
                    path += "?" + parsed.query
                req_bytes = (
                    f"GET {path} HTTP/1.1\r\n"
                    + browser_headers
                    + "\r\n"
                ).encode()
                s.sendall(req_bytes)

                # Read response
                data = b""
                while True:
                    chunk = s.recv(65536)
                    if not chunk:
                        break
                    data += chunk
                s.close()

                # Split headers from body
                idx = data.find(b"\r\n\r\n")
                if idx == -1:
                    return None
                header_part = data[:idx]
                body = data[idx + 4:]

                # Check HTTP status (only 200 is success)
                status_line = header_part.split(b"\r\n")[0]
                if b"200" not in status_line.split(b" ")[1:2]:
                    return None

                # Collect response headers as dict
                resp_headers = {}
                for line in header_part.split(b"\r\n")[1:]:
                    if b":" in line:
                        k, v = line.split(b":", 1)
                        resp_headers[k.strip().lower()] = v.strip()

                # Decode chunked transfer encoding if present
                if resp_headers.get(b"transfer-encoding", b"").lower() == b"chunked":
                    body = DownloadApp._decode_chunked(body)

                # Decompress if gzip/deflate
                ce = resp_headers.get(b"content-encoding", b"").lower()
                if ce == b"gzip":
                    body = _gzip.decompress(body)
                elif ce in (b"deflate", b"zlib"):
                    import zlib as _zlib
                    body = _zlib.decompress(body)

                return body.decode("utf-8", errors="replace")
            except Exception as e:
                print(f"[fetch] SOCKS5 error: {e}")
                return None

        # Normal or HTTP-proxied request
        try:
            req = urllib.request.Request(url, headers={
                "User-Agent": (
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/120.0.0.0 Safari/537.36"
                ),
                "Accept": "text/html,application/xhtml+xml,*/*",
            })
            if proxy:
                opener = urllib.request.build_opener(
                    urllib.request.ProxyHandler({"http": proxy, "https": proxy})
                )
                resp = opener.open(req, timeout=timeout)
            else:
                resp = urllib.request.urlopen(req, timeout=timeout)
            with resp:
                return resp.read().decode("utf-8", errors="replace")
        except Exception as e:
            print(f"[fetch] error: {e}")
            return None

    def _scrape_video_sources(self, url: str, proxy: str | None = None) -> list[dict]:
        """Scrape a web page for video sources, prioritized by reliability tier."""
        parsed = urlparse(url)
        ext = os.path.splitext(parsed.path)[1].lower()
        if ext in VIDEO_EXTS | AUDIO_EXTS:
            title = os.path.splitext(os.path.basename(parsed.path))[0] or "video"
            return [{"url": url, "title": title, "page_url": url, "source_tier": 2}]

        html_content = self._fetch_url(url, proxy=proxy, timeout=15)
        if not html_content:
            return []

        # Decode JS-obfuscated pages (base64 inside a script tag)
        decoded = _decode_js_html(html_content)
        if decoded is not None:
            html_content = decoded

        # Extract heading title (h1 > h2 > h3 > h4) for filename
        page_title = _extract_heading_title(html_content)

        seen: set[str] = set()
        iframe_seen: set[str] = set()
        results: list[dict] = []

        def add(url_str: str, tier: int) -> None:
            abs_url = urljoin(url, url_str.strip().strip("\"'").strip())
            if not abs_url or abs_url in seen:
                return
            seen.add(abs_url)
            pu = urlparse(abs_url)
            pl = pu.path.lower()
            if pl.startswith(("/css", "/js/", "/javascript/", "/scripts/", "/images/",
                             "/img/", "/icons/", "/fonts/", "/favicon", "/styles/",
                             "/assets/css", "/assets/js", "/static/css", "/static/js",
                             "/wp-content/themes", "/wp-content/plugins", "/wp-content/uploads")):
                return
            if pl.endswith((".css", ".js", ".json", ".svg", ".png", ".jpg", ".jpeg",
                           ".gif", ".ico", ".woff", ".woff2", ".eot", ".ttf", ".xml",
                           ".webp", ".avif", ".bmp", ".tiff")):
                return
            # Filter .html/.htm from high-tier candidates only
            if tier <= 2 and pl.endswith((".html", ".htm")):
                return
            if not pu.scheme.startswith(("http", "blob")):
                return
            title = page_title or (
                "blob_video" if pu.scheme == "blob" else
                os.path.splitext(os.path.basename(pu.path))[0] or "video"
            )
            results.append({"url": abs_url, "title": title, "page_url": url, "source_tier": tier})

        # Tier 1: JSON-LD structured data
        jsonld_urls = _extract_json_ld(html_content)
        for u in jsonld_urls:
            add(u, 1)

        # Run the scraper — get_found() populates tier2_urls with
        # script-scanned URLs (JS variable assignments, etc.)
        scraper = _VideoScraper(url)
        scraper.feed(html_content)

        # Tier 1: Meta tags via scraper
        for u in scraper.get_tier1_urls():
            add(u, 1)

        # Call get_found() to populate tier2_urls from script content
        # (stream manifests, media URLs in JS variable assignments)
        scan_urls = scraper.get_found()

        # Tier 2: Media elements + script-found URLs
        for u in scraper.tier2_urls:
            add(u, 2)

        # Tier 3: All remaining scanned URLs
        # (duplicates already in `seen` will be skipped)
        for u in scan_urls:
            add(u, 3)

        # Detect MACCMS/ewave player config — extract video URL from
        # player_aaaa JSON object (handles both inline URLs and iframe-based)
        player_config = _extract_player_aaaa(html_content)
        if player_config:
            video_url = player_config.get("url", "").strip()
            encrypt = player_config.get("encrypt", 0)
            pfrm = player_config.get("from", "")

            if video_url:
                # URL-encoded when encrypt=1
                if encrypt == 1:
                    try:
                        video_url = unquote(video_url)
                    except Exception:
                        pass
                abs_url = urljoin(url, video_url)
                add(abs_url, 2)
            elif pfrm == "ppvodm3u8":
                # URL loaded via dynamic iframe — reconstruct it
                pid = player_config.get("id", "")
                sid = player_config.get("sid", "1")
                nid = player_config.get("nid", "1")
                site_url = player_config.get("site_url", "")
                if not site_url:
                    parsed_p = urlparse(url)
                    site_url = f"{parsed_p.scheme}://{parsed_p.netloc}"
                else:
                    site_url = site_url.replace("\\/", "/")
                maccms_iframe = f"{site_url}/index.php/m3u8play/play/id/{pid}/nid/{nid}/sid/{sid}"
                if maccms_iframe not in iframe_seen:
                    iframe_seen.add(maccms_iframe)
                    iframe_html = self._fetch_url(maccms_iframe, proxy=proxy, timeout=10)
                    if iframe_html:
                        iframe_decoded = _decode_js_html(iframe_html)
                        if iframe_decoded is not None:
                            iframe_html = iframe_decoded
                        iframe_scraper = _VideoScraper(maccms_iframe)
                        iframe_scraper.feed(iframe_html)
                        for u in iframe_scraper.get_tier1_urls():
                            add(u, 2)
                        iframe_scan = iframe_scraper.get_found()
                        for u in iframe_scraper.tier2_urls:
                            add(u, 2)
                        for u in iframe_scan:
                            add(u, 3)

        # Recursively scrape iframes (1 level deep)
        for iframe_src in scraper.iframe_srcs:
            iframe_url = urljoin(url, iframe_src.strip())
            if not iframe_url or iframe_url in iframe_seen:
                continue
            iframe_seen.add(iframe_url)
            iframe_html = self._fetch_url(iframe_url, proxy=proxy, timeout=10)
            if not iframe_html:
                continue

            iframe_scraper = _VideoScraper(iframe_url)
            iframe_scraper.feed(iframe_html)
            for u in iframe_scraper.get_tier1_urls():
                add(u, 2)
            # get_found() populates tier2_urls from script scanning
            iframe_scan = iframe_scraper.get_found()
            for u in iframe_scraper.tier2_urls:
                add(u, 2)
            for u in iframe_scan:
                add(u, 3)

        return _score_and_sort_video_sources(results)[:1]

    def _prompt_playlist_selection(self, title: str, entries: list[dict],
                                    after_add: Callable[[], None] | None = None) -> None:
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
                self._enqueue_raw_entry(
                    entry["url"], entry.get("platform", self._guess_platform(entry["url"])))
            dialog.destroy()
            if after_add:
                after_add()

        def cancel() -> None:
            dialog.destroy()
            if after_add:
                after_add()

        ttk.Button(button_row, text="Add selected", command=confirm).pack(side=tk.RIGHT)
        ttk.Button(button_row, text="Cancel", command=cancel).pack(side=tk.RIGHT, padx=(0, 8))

        dialog.protocol("WM_DELETE_WINDOW", cancel)

    def start_queue(self) -> None:
        if self._is_downloading:
            messagebox.showinfo("Queue running", "A download queue is already running.")
            return

        pending = [eid for eid in self._queue_order if self._queue_entries[eid]["status"] == "Pending"]
        resolving = [eid for eid in self._queue_order if self._queue_entries[eid]["status"] == "Resolving..."]
        if not pending and not resolving:
            messagebox.showinfo("No pending items", "Add links to the queue before starting.")
            return

        self._is_downloading = True
        self.start_button.configure(state=tk.DISABLED)
        self._progress_total = len(pending) + len(resolving)
        self._progress_completed = 0
        self._update_global_status()
        threading.Thread(target=self._process_queue, daemon=True).start()

    def _process_queue(self) -> None:
        max_workers = max(2, min(5, (os.cpu_count() or 2) + 1))
        if self._cfg.get("save_history"):
            history = load_history(HISTORY_FILE)
            downloaded_urls = {h["url"] for h in history if h.get("url")}
            downloaded_titles = {h["title"] for h in history if h.get("title")}
        else:
            downloaded_urls = set()
            downloaded_titles = set()

        with concurrent.futures.ThreadPoolExecutor(max_workers=max_workers) as executor:
            futures: dict[concurrent.futures.Future, str] = {}
            while self._is_downloading:
                # Submit pending items up to max_workers
                pending = [eid for eid in self._queue_order
                           if self._queue_entries[eid]["status"] == "Pending"]
                active = sum(1 for f in futures if not f.done())
                slots = max_workers - active

                for item_id in pending[:slots]:
                    entry = self._queue_entries[item_id]

                    # Skip duplicates — URL check
                    if entry["url"] in downloaded_urls:
                        self._schedule_queue_update(item_id, status="Skipped (duplicate)")
                        self._cleanup_download_item()
                        continue

                    # Skip duplicates — title / filename check
                    title = (entry.get("title") or "").strip()
                    if title:
                        safe_stem = re.sub(r'[\\/*?:"<>|]', "_", title)[:200]
                        # Check history titles
                        if title in downloaded_titles:
                            self._schedule_queue_update(item_id, status="Skipped (duplicate)")
                            self._cleanup_download_item()
                            continue
                        # Check files on disk (any media extension + .part)
                        if any(
                            f.stem.lower() == safe_stem.lower()
                            for f in DOWNLOAD_DIR.iterdir()
                            if f.is_file() and f.suffix.lower() in (VIDEO_EXTS | AUDIO_EXTS | {".part"})
                        ):
                            self._schedule_queue_update(item_id, status="Skipped (duplicate)")
                            self._cleanup_download_item()
                            continue

                    downloaded_urls.add(entry["url"])
                    if title:
                        downloaded_titles.add(title)
                    self._schedule_queue_update(item_id, status="Starting")
                    future = executor.submit(self._download_one, item_id)
                    futures[future] = item_id

                # Collect completed futures
                done_futures = [f for f in futures if f.done()]
                for f in done_futures:
                    item_id = futures.pop(f)
                    try:
                        result = f.result()
                        if result:
                            title = result.get("title", self._queue_entries[item_id]["title"] or "unknown")
                            filesize = self._format_size(result.get("filesize"))
                            platform = self._queue_entries[item_id].get("platform") or self._guess_platform(
                                self._queue_entries[item_id]["url"])

                            # SHA-256 content dedup
                            ext = result.get("ext", "mp4")
                            safe_stem = re.sub(r'[\\/*?:"<>|]', "_", title)[:200]
                            url_hash = hashlib.sha256(self._queue_entries[item_id]["url"].encode()).hexdigest()[:8]
                            out_file = DOWNLOAD_DIR / f"{safe_stem}_{url_hash}.{ext}"
                            is_dup = False
                            if out_file.exists():
                                file_sha256 = self._compute_sha256(out_file)
                                for existing in DOWNLOAD_DIR.iterdir():
                                    if (existing.is_file() and existing is not out_file
                                            and existing.suffix.lower() in (VIDEO_EXTS | AUDIO_EXTS)):
                                        try:
                                            if self._compute_sha256(existing) == file_sha256:
                                                out_file.unlink()
                                                is_dup = True
                                                break
                                        except Exception:
                                            pass
                            else:
                                file_sha256 = ""

                            if is_dup:
                                self._schedule_queue_update(item_id, status="Skipped (duplicate)")
                                self._cleanup_download_item()
                            else:
                                self._schedule_queue_update(item_id, title=title, status="Completed", platform=platform)
                                history_entry = {
                                    "url": self._queue_entries[item_id]["url"],
                                    "title": title,
                                    "ext": ext,
                                    "filesize": filesize,
                                    "platform": platform,
                                    "sha256": file_sha256,
                                }
                                self.after(0, lambda item=history_entry: self._append_history(item))
                        else:
                            self._schedule_queue_update(item_id, status="Failed")
                    except Exception as exc:
                        url = self._queue_entries[item_id]["url"]
                        self._schedule_queue_update(item_id, status="Failed")
                        self.after(0, lambda msg=str(exc), u=url:
                                   messagebox.showerror("Download failed", f"{u}\n\n{msg}"))
                    self._cleanup_download_item()

                # Wait for resolution if nothing pending
                resolving = [eid for eid in self._queue_order
                             if self._queue_entries[eid]["status"] == "Resolving..."]
                if not pending and not resolving and not futures:
                    break
                time.sleep(0.5)

        self.after(0, self._queue_finished)

    def _download_one(self, item_id: str) -> dict | None:
        """Download a single queue entry. Runs in thread pool."""
        entry = self._queue_entries[item_id]
        try:
            opts = self._build_yt_dlp_options(entry)
            # Use entry title + short URL hash for unique filenames
            # (yt-dlp's %(title)s is often "index"/"playlist" for m3u8 URLs)
            safe_stem = re.sub(r'[\\/*?:"<>|]', "_", (entry.get("title") or "video"))[:200]
            url_hash = hashlib.sha256(entry["url"].encode()).hexdigest()[:8]
            opts["outtmpl"] = str(DOWNLOAD_DIR / f"{safe_stem}_{url_hash}.%(ext)s")
            # Wrap progress hook with this item's ID
            orig_hook = opts.get("progress_hooks", [])
            def progress_hook(data):
                if data.get("status") == "downloading":
                    percent = data.get("_percent_str", "0%")
                    self._schedule_queue_update(item_id, status=f"Downloading {percent.strip()}")
                    self.after(0, lambda p=percent: self.title(f"Narmer__kun-downloader - {p.strip()}"))
                elif data.get("status") == "finished":
                    self._schedule_queue_update(item_id, status="Processing")
                    self.after(0, lambda: self.title("Narmer__kun-downloader - Processing"))
            opts["progress_hooks"] = list(orig_hook) + [progress_hook]
            info = self._download_with_fallback(entry, opts)
            return info
        except Exception:
            return None

    def _cleanup_download_item(self) -> None:
        self._active_item = None
        self._progress_completed += 1
        # Clean up any .part files left by failed yt-dlp downloads
        for f in DOWNLOAD_DIR.glob("*.part"):
            try:
                f.unlink(missing_ok=True)
            except Exception:
                pass
        self.after(0, self._update_global_status)

    _TOR_DIR = Path(os.path.expanduser("~")) / "AppData" / "Local" / "kun_downloader" / "tor"
    _TOR_VERSION = "15.0.15"
    _TOR_URL = (
        "https://dist.torproject.org/torbrowser/"
        f"{_TOR_VERSION}/tor-expert-bundle-windows-x86_64-{_TOR_VERSION}.tar.gz"
    )

    def _ensure_tor(self) -> str | None:
        """Auto-download Tor Expert Bundle if not running, launch it, return proxy."""
        # Check if already running
        result = self._detect_tor()
        if result:
            return result

        # If we already launched it, wait for it
        if self._tor_process and self._tor_process.poll() is None:
            print("[tor] already launching, waiting for port...")
            for _ in range(30):
                time.sleep(1)
                result = self._detect_tor()
                if result:
                    print(f"[tor] ready on {result}")
                    return result
            return None

        # Need to download and launch
        tor_exe = self._TOR_DIR / "tor.exe"
        torrc_path = self._TOR_DIR / "torrc"
        data_dir = self._TOR_DIR / "data"

        if not tor_exe.exists():
            self._TOR_DIR.mkdir(parents=True, exist_ok=True)
            print(f"[tor] downloading {self._TOR_VERSION}...")
            try:
                req = urllib.request.Request(self._TOR_URL, headers={
                    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"
                })
                resp = urllib.request.urlopen(req, timeout=120)
                total = int(resp.headers.get("Content-Length", 0))
                downloaded = 0
                chunks = []
                while True:
                    chunk = resp.read(65536)
                    if not chunk:
                        break
                    chunks.append(chunk)
                    downloaded += len(chunk)
                    if total:
                        pct = downloaded * 100 // total
                        print(f"\r[tor] downloading... {pct}%", end="")
                print()
                data = b"".join(chunks)
                with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tar:
                    for member in tar.getmembers():
                        fname = Path(member.name).name
                        if fname in ("tor.exe", "libgcc_s_seh-1.dll",
                                     "libevent_core-2-1-7.dll", "libevent_extra-2-1-7.dll",
                                     "libwinpthread-1.dll", "ssleay32.dll", "zlib1.dll"):
                            tar.extract(member, path=self._TOR_DIR, filter="data" if hasattr(tarfile, "data_filter") else None)
                            src = self._TOR_DIR / member.name
                            dst = self._TOR_DIR / fname
                            if src != dst:
                                if dst.exists():
                                    dst.unlink()
                                src.rename(dst)
                print("[tor] extracted successfully")
            except Exception as e:
                print(f"[tor] download/extract failed: {e}")
                return None

        if not tor_exe.exists():
            print(f"[tor] tor.exe not found in {self._TOR_DIR}")
            return None

        data_dir.mkdir(parents=True, exist_ok=True)
        torrc_path.write_text(
            f"SocksPort 9050\n"
            f"DataDirectory {data_dir}\n"
            f"Log warn stdout\n"
            f"CircuitBuildTimeout 30\n"
            f"LearnCircuitBuildTimeout 0\n"
        )

        print(f"[tor] launching {tor_exe}...")
        self._tor_process = subprocess.Popen(
            [str(tor_exe), "-f", str(torrc_path)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )

        for i in range(30):
            time.sleep(1)
            result = self._detect_tor()
            if result:
                print(f"[tor] ready on {result} after {i+1}s")
                return result

        print("[tor] failed to start (check logs)")
        return None

    @staticmethod
    def _detect_tor() -> str | None:
        """Check if Tor SOCKS proxy is running on common ports.
        
        Returns proxy URL string (e.g. 'socks5://127.0.0.1:9050') or None.
        """
        for port in (9050, 9150):
            try:
                s = socket.create_connection(("127.0.0.1", port), timeout=2)
                s.close()
                return f"socks5://127.0.0.1:{port}"
            except Exception:
                continue
        return None

    @staticmethod
    def _head_content_type(url: str, timeout: int = 8) -> str | None:
        """Check Content-Type of a URL via HEAD request."""
        try:
            req = urllib.request.Request(url, method="HEAD")
            req.add_header("User-Agent", (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/120.0.0.0 Safari/537.36"
            ))
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.headers.get("Content-Type")
        except Exception:
            return None

    def _download_with_fallback(self, entry: dict, opts: dict) -> dict | None:
        platform = entry.get("platform", "Universal")
        item_id = entry["id"]
        url = entry["url"]
        original_url = entry.get("original_url")

        page_url = entry.get("page_url") or original_url or url
        proxy = entry.get("proxy")
        # For Universal URLs, try direct download of the URL first
        # if Content-Type looks like video/media
        if platform == "Universal":
            ct = self._head_content_type(url)
            if ct and (ct.startswith("video/") or ct.startswith("audio/")
                       or "octet-stream" in ct or "binary" in ct):
                result = self._try_direct_download(url, entry["title"], item_id, page_url=page_url, proxy=proxy)
                if result:
                    return result

        for attempt_idx, (label, format_override) in enumerate([
            ("primary", None),
            ("fallback", "best"),
            ("last_resort", "worst"),
        ]):
            if label != "primary":
                if platform != "Universal":
                    break
                retry_opts = dict(opts)
                retry_opts["format"] = format_override
                retry_opts.pop("merge_output_format", None)
                retry_opts.pop("postprocessor_args", None)
                retry_opts.pop("postprocessors", None)
                retry_opts.pop("writethumbnail", None)
                self._schedule_queue_update(item_id, status=f"Retrying ({label})")
                time.sleep(3)
            else:
                retry_opts = opts

            try:
                with yt_dlp.YoutubeDL(retry_opts) as ydl:
                    info = ydl.extract_info(url, download=True)
                return info
            except Exception as exc:  # noqa: BLE001
                last_error = exc

            if label == "last_resort" or platform != "Universal":
                # All yt-dlp attempts failed — try URL direct download
                self._schedule_queue_update(item_id, status="Trying direct download")
                for candidate_url in filter(None, [url, original_url]):
                    result = self._try_direct_download(
                        candidate_url, entry["title"], item_id, page_url=page_url, proxy=proxy
                    )
                    if result:
                        return result
                # All normal attempts failed — try Tor as last resort
                tor_proxy = self._ensure_tor()
                if tor_proxy:
                    self._schedule_queue_update(item_id, status="Retrying via Tor")
                    time.sleep(2)
                    # yt-dlp through Tor
                    tor_opts = dict(opts)
                    tor_opts["proxy"] = tor_proxy
                    try:
                        with yt_dlp.YoutubeDL(tor_opts) as ydl:
                            info = ydl.extract_info(url, download=True)
                        return info
                    except Exception:
                        pass
                    # Direct download through Tor
                    for candidate_url in filter(None, [url, original_url]):
                        result = self._try_direct_download(
                            candidate_url, entry["title"], item_id, page_url=page_url, proxy=tor_proxy
                        )
                        if result:
                            return result
                self._schedule_queue_update(item_id, status="Failed")
                self.after(0, lambda msg=str(last_error), url=url: messagebox.showerror("Download failed", f"{url}\n\n{msg}"))
                return None

        return None

    def _make_headers(self, url: str, page_url: str | None = None) -> dict[str, str]:
        headers = {
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/120.0.0.0 Safari/537.36"
            ),
            "Accept": "video/*, audio/*, */*",
        }
        if page_url:
            headers["Referer"] = page_url
            parsed = urlparse(page_url)
            headers["Origin"] = f"{parsed.scheme}://{parsed.netloc}"
        return headers

    def _try_stream_download(self, url: str, title: str, item_id: str,
                               page_url: str | None = None, proxy: str | None = None) -> dict | None:
        """Download HLS (m3u8) or DASH (mpd) streams using ffmpeg with retries."""
        url_lower = url.lower()
        if not (".m3u8" in url_lower or ".mpd" in url_lower):
            return None

        ffmpeg_path = shutil.which("ffmpeg")
        if not ffmpeg_path:
            return None

        safe_title = re.sub(r'[\\/*?:"<>|]', "_", title or "stream")[:200]
        dest = DOWNLOAD_DIR / f"{safe_title}.mp4"
        dest = self._unique_path(dest)

        import subprocess
        import time

        base_cmd = [
            ffmpeg_path, "-y",
            "-headers", f"Referer: {page_url or url}\r\nUser-Agent: Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/120.0.0.0 Safari/537.36\r\n",
            "-reconnect", "1",
            "-reconnect_at_eof", "1",
            "-reconnect_streamed", "1",
            "-reconnect_delay_max", "10",
        ]
        if proxy:
            base_cmd += ["-http_proxy", proxy]
        base_cmd += [
            "-i", url,
            "-c", "copy",
            "-movflags", "+faststart",
            str(dest),
        ]

        max_retries = 3
        for attempt in range(max_retries):
            if attempt > 0:
                wait = 5 * attempt  # 5s, 10s
                self._schedule_queue_update(item_id, status=f"Stream retry in {wait}s ({attempt}/{max_retries})")
                time.sleep(wait)
            self._schedule_queue_update(item_id, status=f"Stream download ({attempt+1}/{max_retries})")
            dest.unlink(missing_ok=True)
            try:
                subprocess.run(base_cmd, check=True, capture_output=True, timeout=600)
                if dest.exists() and dest.stat().st_size > 10240:
                    file_size = dest.stat().st_size
                    self._schedule_queue_update(item_id, status="Completed")
                    return {"title": title or dest.stem, "ext": "mp4", "filesize": file_size}
            except subprocess.TimeoutExpired:
                self._schedule_queue_update(item_id, status=f"Stream timeout ({attempt+1}/{max_retries})")
            except Exception:
                self._schedule_queue_update(item_id, status=f"Stream error ({attempt+1}/{max_retries})")

        dest.unlink(missing_ok=True)
        return None

    def _try_direct_download(self, url: str, title: str, item_id: str,
                              page_url: str | None = None, proxy: str | None = None) -> dict | None:
        """Download a URL directly as a media file with content sniffing."""
        # First check if it's an HLS/DASH stream
        result = self._try_stream_download(url, title, item_id, page_url)
        if result:
            return result

        # HEAD check: only reject if we're SURE it's not media
        reject = False
        ext: str | None = None
        ct = self._head_content_type(url, timeout=10)
        if ct is not None:
            is_html = "text/html" in ct
            is_media = (ct.startswith("video/") or ct.startswith("audio/")
                        or "octet-stream" in ct or "binary" in ct)
            if not is_media and is_html:
                return None
            if is_media:
                type_to_ext = {
                    "video/mp4": ".mp4", "video/webm": ".webm", "video/x-msvideo": ".avi",
                    "video/quicktime": ".mov", "video/x-matroska": ".mkv",
                    "video/x-flv": ".flv", "video/x-ms-wmv": ".wmv",
                    "video/mpeg": ".mpeg", "video/3gpp": ".3gp",
                    "audio/mpeg": ".mp3", "audio/mp4": ".m4a", "audio/aac": ".aac",
                    "audio/ogg": ".ogg", "audio/wav": ".wav", "audio/flac": ".flac",
                }
                for ctype_part in ct.split(";"):
                    ctype_part = ctype_part.strip()
                    if ctype_part in type_to_ext:
                        ext = type_to_ext[ctype_part]
                        break
                else:
                    ext = ".mp4"

        # Determine extension from URL path as fallback
        if not ext:
            parsed = urlparse(url)
            url_ext = os.path.splitext(parsed.path)[1].lower()
            if url_ext in VIDEO_EXTS | AUDIO_EXTS:
                ext = url_ext
        if not ext:
            ext = ".mp4"

        safe_title = re.sub(r'[\\/*?:"<>|]', "_", title or "download")[:200]
        dest = DOWNLOAD_DIR / f"{safe_title}{ext}"
        dest = self._unique_path(dest)
        self._schedule_queue_update(item_id, status=f"Direct download ({ext})")

        try:
            req = urllib.request.Request(
                url,
                headers=self._make_headers(url, page_url),
            )
            _open = (
                urllib.request.build_opener(
                    urllib.request.ProxyHandler({"http": proxy, "https": proxy})
                ).open
                if proxy
                else urllib.request.urlopen
            )
            with _open(req, timeout=120) as resp:
                # Content sniff: read first bytes, reject if HTML
                first_chunk = resp.read(4096)
                if not first_chunk:
                    return None
                sniff = first_chunk[:512].lstrip()
                if sniff.startswith(b"<!doctype") or sniff.startswith(b"<html"):
                    return None
                # Determine real ext from response Content-Type if not set yet
                if not ext:
                    resp_ct = resp.headers.get("Content-Type", "")
                    type_to_ext = {
                        "video/mp4": ".mp4", "video/webm": ".webm", "video/x-msvideo": ".avi",
                        "video/quicktime": ".mov", "video/x-matroska": ".mkv",
                        "video/x-flv": ".flv", "video/x-ms-wmv": ".wmv",
                        "video/mpeg": ".mpeg", "video/3gpp": ".3gp",
                        "audio/mpeg": ".mp3", "audio/mp4": ".m4a", "audio/aac": ".aac",
                        "audio/ogg": ".ogg", "audio/wav": ".wav", "audio/flac": ".flac",
                    }
                    for ctype_part in resp_ct.split(";"):
                        ctype_part = ctype_part.strip()
                        if ctype_part in type_to_ext:
                            ext = type_to_ext[ctype_part]
                            break
                total = int(resp.headers.get("Content-Length", 0))
                downloaded = len(first_chunk)
                with open(dest, "wb") as f:
                    f.write(first_chunk)
                    while True:
                        chunk = resp.read(8192)
                        if not chunk:
                            break
                        f.write(chunk)
                        downloaded += len(chunk)
                        if total:
                            self._schedule_queue_update(
                                item_id, status=f"Direct DL {int(downloaded/total*100)}%"
                            )

            file_size = dest.stat().st_size
            if file_size < 1024:
                dest.unlink(missing_ok=True)
                return None

            self._schedule_queue_update(item_id, status="Completed")
            return {
                "title": title or dest.stem,
                "ext": ext.lstrip("."),
                "filesize": file_size,
            }
        except Exception:
            dest.unlink(missing_ok=True)
            return None

    @staticmethod
    def _unique_path(path: Path) -> Path:
        if not path.exists():
            return path
        stem = path.stem
        suffix = path.suffix
        parent = path.parent
        for i in range(1, 100):
            candidate = parent / f"{stem} ({i}){suffix}"
            if not candidate.exists():
                return candidate
        return parent / f"{stem} ({id(path)}){suffix}"

    @staticmethod
    def _compute_sha256(path: Path) -> str:
        return hashlib.sha256(path.read_bytes()).hexdigest()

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

    def _schedule_queue_update(self, item_id: str, url: str | None = None, title: str | None = None,
                                status: str | None = None, platform: str | None = None) -> None:
        def update() -> None:
            entry = self._queue_entries[item_id]
            if url is not None:
                entry["url"] = url
            if title is not None:
                entry["title"] = title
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
        if not self._cfg.get("save_history"):
            return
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

    def _build_yt_dlp_options(self, entry: dict) -> dict:
        options = build_yt_dlp_options(
            download_dir=DOWNLOAD_DIR,
            selected_format=self.format_var.get(),
            platform=entry.get("platform"),
            proxy_value=self.proxy_var.get().strip() or None,
            subtitles=self.subtitles_var.get(),
            thumbnails=self.thumbnails_var.get(),
            watermark_filter_key=entry.get("watermark"),
            ffmpeg_location=self._ffmpeg_location,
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


class _VideoScraper(html.parser.HTMLParser):
    """HTML parser that collects video URLs organized by reliability tier.

    Tier 1 — meta tags (og:video, twitter:player:stream, etc.)
    Tier 2 — <video>/<audio>/<source> elements + script-found URLs
    Tier 3 — general attribute scanning + text regex (least reliable)
    """

    _META_VIDEO_PROPS = {
        "og:video", "og:video:url", "og:video:secure_url",
        "twitter:player:stream", "twitter:player",
        "video_src", "video_url", "videourl",
    }
    _META_VIDEO_ITEMPROPS = {"video", "contenturl", "embedurl"}

    _MEDIA_TAGS = {"video", "audio"}
    _SOURCE_TAGS = {"source", "track"}

    _ATTRS = {
        "src", "data-src", "data-url", "data-video", "data-video-url",
        "data-source", "href", "data-href", "data-link", "data-lazy-src",
        "data-original", "data-hls-src", "data-dash-src", "data-mp4",
        "data-video-source", "data-videosrc", "data-play-url",
        "data-config", "data-setup", "data-player", "data-media",
    }
    _GENERAL_TAGS = {"iframe", "embed", "object", "a", "button"}
    _SKIP_TAGS = {"style", "noscript"}

    def __init__(self, base_url: str) -> None:
        super().__init__()
        self.base_url = base_url
        self.tier1_urls: set[str] = set()
        self.tier2_urls: set[str] = set()
        self.tier3_urls: list[str] = []
        self._text_chunks: list[str] = []
        self._script_chunks: list[str] = []
        self.iframe_srcs: list[str] = []
        self._skip_depth = 0
        self._in_script = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr_dict = {k.lower(): v for k, v in attrs if v is not None}
        tag = tag.lower()

        if tag == "script":
            self._in_script = True
            return

        if tag in self._SKIP_TAGS:
            self._skip_depth += 1
            return
        if self._skip_depth > 0:
            return

        # --- Tier 1: meta tags ---
        if tag == "meta":
            self._handle_meta(attr_dict)
            return

        # --- Tier 2: media elements ---
        if tag in self._MEDIA_TAGS:
            src = attr_dict.get("src")
            if src:
                self.tier2_urls.add(src)
            poster = attr_dict.get("poster")
            if poster and poster.startswith("http"):
                self.tier3_urls.append(poster)
            return

        if tag in self._SOURCE_TAGS:
            src = attr_dict.get("src")
            if src:
                self.tier2_urls.add(src)
            return

        # --- Track iframe sources for recursive scraping ---
        if tag == "iframe":
            src = attr_dict.get("src")
            if src:
                self.iframe_srcs.append(src)

        # --- Tier 3: general attrs on embeds/links ---
        if tag in self._GENERAL_TAGS:
            for attr_name in self._ATTRS:
                value = attr_dict.get(attr_name)
                if value:
                    self.tier3_urls.append(value)

    def _handle_meta(self, attr_dict: dict) -> None:
        prop = (attr_dict.get("property") or attr_dict.get("name") or "").lower()
        content = attr_dict.get("content")
        if not content:
            return

        if prop in self._META_VIDEO_PROPS:
            if prop == "og:video:type" and not content.startswith("http"):
                return
            self.tier1_urls.add(content)
            return

        itemprop = attr_dict.get("itemprop", "").lower()
        if itemprop in self._META_VIDEO_ITEMPROPS:
            self.tier1_urls.add(content)

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() == "script":
            self._in_script = False
            return
        if tag.lower() in self._SKIP_TAGS:
            self._skip_depth = max(0, self._skip_depth - 1)

    def handle_data(self, data: str) -> None:
        if self._in_script:
            self._script_chunks.append(data)
        elif self._skip_depth == 0:
            self._text_chunks.append(data)

    def get_found(self) -> list[str]:
        """Return all found URLs, tier-ordered (Tier 1 → Tier 2 → Tier 3)."""
        # Scan script content for video URLs (Tier 2)
        script_text = " ".join(self._script_chunks)
        if script_text.strip():
            # Common JS patterns: const url = '...mp4/m3u8'; var videoUrl="...";
            for m in re.finditer(
                r"""(?:url|src|video|videoUrl|video_url|hls|stream|source|file|link)\s*[=:]\s*['"](https?://[^'"]+(?:\.(?:m3u8|mpd|mp4|webm|mkv|flv|avi|mov|m4v|3gp)[^'"]*)?)['"]""",
                script_text, re.IGNORECASE
            ):
                self.tier2_urls.add(m.group(1))
            # Any direct stream/manifest URL in script
            for m in re.finditer(
                r"""https?://[^\s"'<>;]+\.(m3u8|mpd|m3u)(\?[^\s"'<>;]*)?""",
                script_text, re.IGNORECASE
            ):
                self.tier2_urls.add(m.group(0))
            # Any direct media URL (mp4 etc) in script
            for m in re.finditer(
                r"""https?://[^\s"'<>;]+\.(mp4|webm|avi|mov|mkv|flv|wmv|m4v|3gp|mpeg|mp3|m4a|ogg|aac|flac)(?:\?[^\s"'<>;]*)?""",
                script_text, re.IGNORECASE
            ):
                self.tier2_urls.add(m.group(0))
            # Catch any HTTPS URL in scripts (handles DPlayer config objects,
            # JSON responses, split URLs, API endpoints, etc.)
            for m in re.finditer(
                r"""https?://[a-zA-Z0-9.-]+(?:\:[0-9]+)?/[^\s"'<>;)\]]+""",
                script_text
            ):
                u = m.group(0).rstrip(".,;:!?")
                if u not in self.tier2_urls:
                    self.tier3_urls.append(u)

        # Scan visible text for stream manifests
        raw = " ".join(self._text_chunks)
        for m in re.finditer(
            r'https?://[^\s"\'<>]+\.(m3u8|mpd|m3u)(\?[^\s"\'<>]*)?',
            raw, re.IGNORECASE
        ):
            self.tier2_urls.add(m.group(0))

        # Text scan for blob URLs
        for m in re.finditer(r"blob:https?://[^\s\"\'<>)\]]+", raw, re.IGNORECASE):
            self.tier3_urls.append(m.group(0))
        for m in re.finditer(r"blob\\u003Ahttps?://[^\s\"\'<>)\]]+", raw, re.IGNORECASE):
            self.tier3_urls.append(m.group(0).replace("\\u003A", ":"))

        # Text scan for direct media URLs
        for m in re.finditer(
            r'["\'\(](https?://[^"\'\(\)]+\.(mp4|webm|avi|mov|mkv|flv|wmv|m4v|3gp|mpeg|mp3|m4a|ogg|aac|flac))',
            raw, re.IGNORECASE
        ):
            self.tier3_urls.append(m.group(1))

        ordered = list(self.tier1_urls) + list(self.tier2_urls) + self.tier3_urls
        seen: set[str] = set()
        result: list[str] = []
        for u in ordered:
            if u not in seen:
                seen.add(u)
                result.append(u)
        return result

    def get_tier1_urls(self) -> set[str]:
        return self.tier1_urls


def _extract_json_ld(html: str) -> list[str]:
    """Extract video URLs from JSON-LD structured data (VideoObject)."""
    urls: list[str] = []
    for m in re.finditer(
        r'<script[^>]*type=["\']application/ld\+json["\'][^>]*>(.*?)</script>',
        html, re.IGNORECASE | re.DOTALL
    ):
        blob = m.group(1).strip()
        try:
            data = json.loads(blob)
        except json.JSONDecodeError:
            continue
        items = data if isinstance(data, list) else [data]
        for item in items:
            for candidate in _walk_jsonld_video(item):
                if candidate not in urls:
                    urls.append(candidate)
    return urls


def _walk_jsonld_video(obj: object) -> list[str]:
    """Walk a JSON-LD node and yield video URLs from VideoObject"""
    urls: list[str] = []
    if not isinstance(obj, dict):
        return urls
    obj_type = obj.get("@type", "")
    if isinstance(obj_type, str) and "VideoObject" in obj_type:
        for key in ("contentUrl", "url", "embedUrl", "playerUrl"):
            val = obj.get(key)
            if isinstance(val, str) and val.startswith("http"):
                urls.append(val)
    # Recurse into known containers
    for key in ("@graph", "@reverse", "mainEntity", "video", "about"):
        child = obj.get(key)
        if isinstance(child, dict):
            urls.extend(_walk_jsonld_video(child))
        elif isinstance(child, list):
            for c in child:
                urls.extend(_walk_jsonld_video(c))
    # Recurse into any dict value
    for val in obj.values():
        if isinstance(val, dict):
            urls.extend(_walk_jsonld_video(val))
        elif isinstance(val, list):
            for c in val:
                if isinstance(c, dict):
                    urls.extend(_walk_jsonld_video(c))
    return urls


def _extract_player_aaaa(html_text: str) -> dict[str, object]:
    """Parse the player_aaaa JSON object from MACCMS/ewave pages."""
    idx = html_text.find("player_aaaa=")
    if idx < 0:
        return {}
    start = idx + len("player_aaaa=")
    depth = 0
    end = start
    for i in range(start, min(len(html_text), start + 5000)):
        ch = html_text[i]
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                end = i + 1
                break
    if depth != 0:
        return {}
    raw = html_text[start:end]
    try:
        return json.loads(raw)
    except Exception:
        return {}


def _score_and_sort_video_sources(sources: list[dict]) -> list[dict]:
    """Score video source URLs by reliability, using source_tier as primary factor."""
    def score(src: dict) -> int:
        url = src["url"].lower()
        tier = src.get("source_tier", 3)
        s = 0
        # Primary factor: source tier
        if tier == 1:
            s += 10000
        elif tier == 2:
            s += 5000
        # Secondary: URL heuristics
        if ".m3u8" in url: s += 50
        if ".mpd" in url: s += 45
        if ".mp4" in url: s += 40
        if url.startswith("blob:"): s += 30
        if "video" in url: s += 15
        if "media" in url: s += 10
        if "stream" in url: s += 10
        if "cdn" in url: s += 5
        # Heavy penalty for HTML pages (last resort only)
        if ".html" in url or ".htm" in url:
            s -= 5000
        return s

    return sorted(sources, key=score, reverse=True)


def _ytdlp_result_is_valid(info: dict) -> bool:
    """Check yt-dlp result actually has video content (not ext='html' garbage)."""
    # Playlist with entries
    if info.get("entries"):
        return True
    # Single video: must have video extension and either formats or a direct URL
    ext = info.get("ext") or ""
    if ext == "html":
        return False
    if info.get("formats") or info.get("url"):
        return True
    return False


def _extract_heading_title(page_html: str) -> str | None:
    """Extract first meaningful heading (h1 > h2 > h3 > h4), sanitized for filename."""
    for tag in ("h1", "h2", "h3", "h4"):
        for m in re.finditer(
            rf"<{tag}[^>]*>(.*?)</{tag}>", page_html, re.DOTALL | re.IGNORECASE
        ):
            text = re.sub(r"<[^>]+>", "", m.group(1)).strip()
            text = html.unescape(text)
            if text and len(text) > 1:
                text = re.sub(r'[<>:"/\\|?*]', "_", text)
                text = re.sub(r"\s+", " ", text).strip()[:200]
                if text:
                    return text
    return None


def _decode_js_html(html_text: str) -> str | None:
    """Decode base64 + URI-encoded pages (single-script obfuscation)."""
    m = re.search(r'atob\("([^"]+)"\)', html_text)
    if m:
        b64 = m.group(1)
        try:
            decoded = base64.b64decode(b64).decode("utf-8", errors="replace")
            return unquote(decoded)
        except Exception:
            pass
    return None

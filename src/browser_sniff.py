"""Last resort for pages nothing else understands: play them in a real browser.

Every site-specific trick breaks eventually, but a player still has to ask the
network for its video. This loads the page headless, presses play, and keeps the
requests that carry media (the same idea as the cat-catch / Video DownloadHelper
browser extensions). Desktop only: Playwright is optional and missing on
Android, where catch_media() returns [] without trying.
"""

from __future__ import annotations

import re
import json
import os
import shutil
import subprocess
import time
from pathlib import Path
from urllib.parse import urlparse

try:
    from .direct_download import USER_AGENT, _unique_path, is_preview_url, sanitize_filename
except ImportError:  # running from src/
    from direct_download import USER_AGENT, _unique_path, is_preview_url, sanitize_filename

# Kept between runs, so a login (free or your own premium) on a host sticks.
LEECH_PROFILE = Path(__file__).resolve().parent.parent / "leech_profile"
# Ad scripts on lockers push installers; the file you came for is never one of these.
_AD_DOWNLOAD = re.compile(r"\.(?:exe|msi|scr|bat|cmd|apk|dmg|pkg)$", re.IGNORECASE)

_MEDIA_URL = re.compile(r"\.(?:m3u8|mpd|mp4|m4v|webm|mov|mkv|flv)(?:[?#]|$)", re.IGNORECASE)
_MEDIA_TYPES = ("video/", "audio/", "mpegurl", "dash+xml")
# Pieces of a stream, not the stream: yt-dlp needs the manifest instead.
_SEGMENT = re.compile(r"\.(?:ts|m4s|aac|vtt)(?:[?#]|$)|video/mp2t|/seg(?:ment)?[-_]?\d", re.IGNORECASE)
# Locker free path (XFileSharing hosts: ddownload, katfile, uploady...; 1fichier):
# press "Free/Slow download", then "Create download link" once every captcha on the
# page is answered. The user only solves the captcha; premium buttons are never pressed.
_FREE_STEP_JS = r"""() => {
    const label = e => (e.value || e.innerText || "").trim();
    const usable = e => e.offsetParent !== null && !e.disabled && !/premium|buy|upgrade|fast|turbo/i.test(label(e));
    const answers = document.querySelectorAll(
        "textarea[name=g-recaptcha-response],textarea[name=h-captcha-response],input[name=cf-turnstile-response],input[name=code]");
    const solved = [...answers].every(a => a.value.trim());
    for (const e of document.querySelectorAll("input[type=submit],button,a")) {
        if (!usable(e)) continue;
        const free = e.name === "method_free" || /^(free|slow(?:\s+speed)?|regular) download|^access to download|^descarga lenta/i.test(label(e));
        const last = e.id === "downloadbtn" || /^(create download link|start your download)/i.test(label(e));
        if (free || (solved && last)) { e.click(); return label(e) || e.id; }
    }
    return null;
}"""
_PLAY_JS = "document.querySelectorAll('video,audio').forEach(v => { v.muted = true; v.play().catch(() => {}); })"


def _system_browser() -> str | None:
    """Find an installed browser executable that can run without Playwright control."""
    candidates = (
        Path(os.environ.get("PROGRAMFILES(X86)", "C:/Program Files (x86)")) / "Microsoft/Edge/Application/msedge.exe",
        Path(os.environ.get("PROGRAMFILES", "C:/Program Files")) / "Microsoft/Edge/Application/msedge.exe",
        Path(os.environ.get("PROGRAMFILES", "C:/Program Files")) / "Google/Chrome/Application/chrome.exe",
        Path(os.environ.get("LOCALAPPDATA", "")) / "Google/Chrome/Application/chrome.exe",
    )
    for candidate in candidates:
        if candidate.is_file():
            return str(candidate)
    for name in ("msedge", "google-chrome", "chrome", "chromium"):
        found = shutil.which(name)
        if found:
            return found
    return None


def download_in_system_browser(
    url: str,
    dest_dir: Path,
    *,
    proxy: str | None = None,
    timeout: float = 1800.0,
    status_callback=None,
) -> Path | None:
    """Open a real browser for hosts that reject Playwright, then collect its download."""
    browser = _system_browser()
    if browser is None:
        raise RuntimeError("No installed Edge or Chrome browser is available for this download.")
    dest_dir = Path(dest_dir).resolve()
    dest_dir.mkdir(parents=True, exist_ok=True)
    profile = LEECH_PROFILE.parent / "leech_manual_profile"
    default_profile = profile / "Default"
    default_profile.mkdir(parents=True, exist_ok=True)
    preferences_path = default_profile / "Preferences"
    try:
        preferences = json.loads(preferences_path.read_text(encoding="utf-8")) if preferences_path.exists() else {}
    except (OSError, json.JSONDecodeError):
        preferences = {}
    preferences.setdefault("download", {}).update({
        "default_directory": str(dest_dir),
        "directory_upgrade": True,
        "prompt_for_download": False,
    })
    preferences_path.write_text(json.dumps(preferences), encoding="utf-8")

    before = {path.resolve() for path in dest_dir.iterdir()}
    expected_name = sanitize_filename(Path(urlparse(url).path).name)
    command = [browser, f"--user-data-dir={profile}", "--no-first-run", "--no-default-browser-check"]
    if proxy:
        command.append(f"--proxy-server={proxy}")
    command.append(url)
    subprocess.Popen(command, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if status_callback:
        status_callback(f"Opened the regular browser. Finish the download there; saving to {dest_dir}")

    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        candidates = [
            path for path in dest_dir.iterdir()
            if path.resolve() not in before
            and path.is_file()
            and not path.name.endswith((".crdownload", ".part", ".tmp"))
            and not _AD_DOWNLOAD.search(path.name)
        ]
        expected = next((path for path in candidates if path.name == expected_name), None)
        if expected:
            return expected
        if len(candidates) == 1:
            return candidates[0]
        time.sleep(1)
    return None


def _site(url: str) -> str:
    # ponytail: last two host labels; wrong for co.uk-style suffixes, where it only loses the same-site bonus
    return ".".join(urlparse(url).netloc.split(":")[0].split(".")[-2:])


def _rank(item: tuple[str, str, int], page_url: str = "") -> tuple[int, int, int, int]:
    url, content_type, size = item
    # Hover previews and trailers go last: the site serves them itself, so they
    # would otherwise beat the real file on a CDN. Then the page's own media beats
    # third-party players (ad networks run their own HLS), then manifests (every
    # quality), then the biggest file: ads are short.
    is_manifest = ".m3u8" in url or ".mpd" in url or "mpegurl" in content_type or "dash+xml" in content_type
    return (int(is_preview_url(url)), 0 if page_url and _site(url) == _site(page_url) else 1, 0 if is_manifest else 1, -size)


def catch_media(url: str, *, proxy: str | None = None, wait: float = 20.0) -> list[tuple[str, dict[str, str]]]:
    """[(media_url, headers)] the page's player requested, best first."""
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        return []

    seen: dict[str, tuple[str, str, int]] = {}

    def on_response(response) -> None:
        content_type = (response.headers.get("content-type") or "").lower()
        if response.request.resource_type in ("image", "stylesheet", "font", "script"):
            return
        if not (_MEDIA_URL.search(response.url) or any(t in content_type for t in _MEDIA_TYPES)):
            return
        if _SEGMENT.search(response.url) or _SEGMENT.search(content_type) or response.status >= 400:
            return
        length = response.headers.get("content-range", "").rpartition("/")[2] or response.headers.get("content-length", "0")
        seen.setdefault(response.url, (response.url, content_type, int(length) if length.isdigit() else 0))

    with sync_playwright() as playwright:
        browser = None
        # Bundled Chromium if installed, else the Edge every Windows PC has.
        for channel in (None, "msedge", "chrome"):
            try:
                browser = playwright.chromium.launch(
                    headless=True,
                    channel=channel,
                    proxy={"server": proxy} if proxy else None,
                )
                break
            except Exception:  # noqa: BLE001 - that browser is not installed
                continue
        if browser is None:
            print("[BROWSER] no Chromium/Edge available for Playwright")
            return []
        try:
            context = browser.new_context(user_agent=USER_AGENT)
            page = context.new_page()
            page.on("response", on_response)  # this page and its iframes; ad popups are other pages
            try:
                page.goto(url, wait_until="domcontentloaded", timeout=30_000)
            except Exception as exc:  # noqa: BLE001 - a slow ad script can time out goto; the player may be up
                print(f"[BROWSER] goto: {str(exc).splitlines()[0]}")
            waited = 0.0
            while waited < wait:
                # The first click on these players usually opens an ad popup;
                # keep clicking and poking <video> until real media shows up.
                for other in context.pages:
                    if other is not page:
                        other.close()
                try:
                    size = page.viewport_size or {"width": 1280, "height": 720}
                    page.mouse.click(size["width"] / 2, size["height"] / 2)
                    for frame in page.frames:
                        frame.evaluate(_PLAY_JS)
                except Exception:  # noqa: BLE001 - frames navigate away mid-call
                    pass
                page.wait_for_timeout(2500)
                waited += 2.5
                if any(_rank(item)[2] == 0 or item[2] > 5_000_000 for item in seen.values()):
                    break
            found = []
            for media_url, _, _ in sorted(seen.values(), key=lambda item: _rank(item, url)):
                headers = {"Referer": url, "User-Agent": USER_AGENT}
                # Only the cookies the browser would send to that CDN, e.g. a Cloudflare clearance.
                cookies = "; ".join(f"{c['name']}={c['value']}" for c in context.cookies(media_url))
                if cookies:
                    headers["Cookie"] = cookies
                found.append((media_url, headers))
        finally:
            browser.close()

    print(f"[BROWSER] {len(found)} media request(s) caught on {url}")
    return found


def gofile_salt(wt_js: str) -> str | None:
    """The current X-Website-Token salt, read by running gofile's wt.obf.js in a headless browser.

    The script defines generateWT(token) and _sha256(text) as globals; generateWT hashes
    "UA::lang::token::slot::SALT", so wrapping _sha256 catches the salt in clear text.
    """
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        return None
    with sync_playwright() as playwright:
        for channel in (None, "msedge", "chrome"):
            try:
                browser = playwright.chromium.launch(headless=True, channel=channel)
                break
            except Exception:  # noqa: BLE001 - that browser is not installed
                continue
        else:
            return None
        try:
            page = browser.new_page()
            page.add_script_tag(content=wt_js)  # about:blank: the script reaches no gofile state
            hashed = page.evaluate("""() => {
                let seen = null; const sha = window._sha256;
                window._sha256 = text => { seen = text; return sha(text); };
                generateWT("probe");
                return seen;
            }""")
        except Exception as exc:  # noqa: BLE001 - gofile renamed the globals: report, don't crash the queue
            print(f"[BROWSER] gofile salt probe failed: {exc!a}")
            return None
        finally:
            browser.close()
    return hashed.rsplit("::", 1)[-1] if hashed and hashed.count("::") == 4 else None


def turnstile_token(page_url: str, sitekey: str, timeout: float = 40) -> str | None:
    """A Cloudflare Turnstile ("verify you are human") token for page_url's site, no user needed.

    The site's own page is swapped for a bare widget served on its origin (the
    Turnstile-Solver trick), so no ads or scripts load. Headless always gets the
    checkbox; a real window passes on its own, so it opens off-screen. The token is
    not tied to the solver's IP: the form can be posted through Tor afterwards.
    """
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        return None
    origin = urlparse(page_url)
    blank = f"{origin.scheme}://{origin.netloc}/__turnstile"
    widget = ('<html><body><script src="https://challenges.cloudflare.com/turnstile/v0/api.js" async></script>'
              f'<div class="cf-turnstile" data-sitekey="{sitekey}"></div></body></html>')
    with sync_playwright() as playwright:
        for channel in ("msedge", "chrome", None):
            try:
                browser = playwright.chromium.launch(
                    headless=False, channel=channel,
                    args=["--disable-blink-features=AutomationControlled", "--window-position=-32000,-32000"],
                )
                break
            except Exception:  # noqa: BLE001 - that browser is not installed
                continue
        else:
            return None
        try:
            page = browser.new_page()
            page.route(blank, lambda route: route.fulfill(body=widget, content_type="text/html"))
            page.goto(blank, timeout=30_000)
            deadline = time.monotonic() + timeout
            while time.monotonic() < deadline:
                token = page.evaluate("document.querySelector('[name=cf-turnstile-response]')?.value || ''")
                if token:
                    return token
                page.mouse.click(29, 41)  # the checkbox, when it asks for one
                page.wait_for_timeout(2000)
            print("[BROWSER] Turnstile not solved in time")
            return None
        except Exception as exc:  # noqa: BLE001 - Cloudflare changed the widget: report, don't crash the queue
            print(f"[BROWSER] Turnstile failed: {exc!a}")
            return None
        finally:
            browser.close()


def _launch(playwright, **options):
    """Use an installed browser first; bundled Chromium is the last fallback."""
    for channel in ("msedge", "chrome", None):
        try:
            return playwright.chromium.launch_persistent_context(str(LEECH_PROFILE), channel=channel, **options)
        except Exception:  # noqa: BLE001 - that browser is not installed
            continue
    return None


def leech_in_browser(
    url: str,
    dest_dir: Path,
    *,
    proxy: str | None = None,
    timeout: float = 1800.0,
    headless: bool = False,
) -> Path | None:
    """Open a file locker's own page in a visible browser and save what it hands over.

    The buttons of the host's free path are pressed for the user (_FREE_STEP_JS), so
    they only solve the captcha; or they log into their own account once and the
    profile remembers it. The first file
    the browser is given is saved to dest_dir. None if the window is closed first.
    """
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        return None

    downloads: list = []
    with sync_playwright() as playwright:
        context = _launch(
            playwright,
            headless=headless,
            accept_downloads=True,
            no_viewport=True,
            proxy={"server": proxy} if proxy else None,
        )
        if context is None:
            print("[LEECH] no Chromium/Edge available for Playwright")
            return None
        try:
            # Popups carry the download on some lockers: watch every tab.
            # Playwright tags handlers with an attribute, so a builtin like list.append won't do.
            def collect(download) -> None:
                downloads.append(download)

            context.on("page", lambda tab: tab.on("download", collect))
            page = context.pages[0] if context.pages else context.new_page()
            page.on("download", collect)
            print(f"[LEECH] finish the free download steps in the browser window: {url}")
            try:
                page.goto(url, timeout=60_000)
            except Exception as exc:  # noqa: BLE001 - "Download is starting" when the URL is the file itself
                print(f"[LEECH] goto: {str(exc).splitlines()[0]}")
            deadline = time.monotonic() + timeout
            pressed = 0.0
            while True:
                for download in downloads:
                    if _AD_DOWNLOAD.search(download.suggested_filename):
                        print(f"[LEECH] ignored ad download {download.suggested_filename!a}")
                        download.cancel()
                        continue
                    target = _unique_path(Path(dest_dir) / sanitize_filename(download.suggested_filename))
                    target.parent.mkdir(parents=True, exist_ok=True)
                    # ponytail: the browser owns the transfer, so no progress or resume;
                    # handing its URL to direct_download would add both but burns one-shot links.
                    download.save_as(target)
                    if download.failure():
                        print(f"[LEECH] download failed: {download.failure()}")
                        return None
                    return target
                downloads.clear()
                if context.pages and time.monotonic() - pressed > 3:  # one press per page load, not a click storm
                    try:
                        step = context.pages[0].evaluate(_FREE_STEP_JS)
                    except Exception:  # noqa: BLE001 - the page is navigating
                        step = None
                    if step:
                        print(f"[LEECH] pressed {step!a}")
                        pressed = time.monotonic()
                if not context.pages:
                    print("[LEECH] browser closed before a file was downloaded")
                    return None
                if time.monotonic() > deadline:
                    print("[LEECH] gave up waiting for the download")
                    return None
                try:
                    context.pages[0].wait_for_timeout(500)
                except Exception:  # noqa: BLE001 - that tab closed mid-wait
                    pass
        finally:
            try:
                context.close()
            except Exception:  # noqa: BLE001 - the user already closed the browser
                pass

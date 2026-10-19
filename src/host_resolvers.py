"""Page or share link -> real file URL, for hosts yt-dlp has no extractor for.

Two kinds of resolver:

* page decoders recognise a player by its code, not its domain. Streamtape,
  VOE and Mixdrop rotate mirror domains every few weeks (VOE has 150+), but
  their player JavaScript changes rarely, so a brand-new mirror works on day one;
* link resolvers turn a share link into an API call (Pixeldrain, Gofile), or hand
  it to the user's debrid service (Real-Debrid, AllDebrid, Premiumize,
  Debrid-Link): the "leecher" path, it unlocks ddownload, tezfiles, rapidgator...
  at premium speed.

Techniques follow ResolveURL (github.com/Gujal00/ResolveURL), gallery-dl and the
hosts' public APIs; the code is our own and stdlib-only so Android can run it.
Each resolver returns [(url, extra_headers)], best first; [] means "not mine".
"""

from __future__ import annotations

import base64
import codecs
import hashlib
import html as html_lib
import json
import os
import re
import time
from pathlib import Path
from typing import Callable
from urllib.error import HTTPError, URLError
from urllib.parse import unquote, urlencode, urljoin, urlparse
from urllib.request import HTTPCookieProcessor, ProxyHandler, Request, build_opener

try:
    from .direct_download import USER_AGENT, sanitize_filename
except ImportError:  # running from src/
    from direct_download import USER_AGENT, sanitize_filename

Resolved = list[tuple[str, dict[str, str]]]
CONFIG_FILE = Path(__file__).resolve().parent.parent / "config.json"


def _b64(text: str) -> str:
    return base64.b64decode(text + "=" * (-len(text) % 4)).decode("utf-8", "replace")


def unobfuscate(html: str) -> str:
    """Page plus whatever its atob("...") blobs decode to.

    Some pages ship as one base64 (and URI-encoded) script that document.write()s
    the real markup, so the player is invisible until it is decoded.
    """
    decoded = []
    for blob in re.findall(r"atob\(\s*[\"']([A-Za-z0-9+/=]{16,})[\"']\s*\)", html):
        try:
            decoded.append(unquote(_b64(blob)))
        except ValueError:  # not base64 after all
            pass
    return "\n".join([html, *decoded])


# --- page decoders: (html, page_url, fetch) -> Resolved -----------------------

def _streamtape(html: str, page_url: str, fetch: Callable[[str], str]) -> Resolved:
    # innerHTML = '//streamtape.com/get_video?id=..&token=' + ('xcdTOKEN').substring(1).substring(2);
    exprs = re.findall(r"ById\(['\"][^'\"]+['\"]\)\.innerHTML\s*=\s*([\"']//[^;<]+)", html)
    if not exprs:
        return []
    url = ""
    for part in exprs[-1].split("+"):  # the last assignment is the real one, earlier ones are decoys
        literal = re.search(r"[\"']([^\"']*)", part)
        if literal:
            url += literal.group(1)[sum(int(n) for n in re.findall(r"substring\((\d+)", part)):]
    return [("https:" + url + "&stream=1", {"Referer": page_url})]


def _voe_decode(payload: str, junk: list[str]) -> dict:
    text = codecs.encode(payload, "rot13")
    for token in junk:
        text = text.replace(token, "")
    text = "".join(chr(ord(char) - 3) for char in _b64(text))
    return json.loads(_b64(text[::-1]))


def _voe(html: str, page_url: str, fetch: Callable[[str], str]) -> Resolved:
    # The page holds an encoded JSON blob; the junk tokens to strip from it live
    # in the script loaded right after it.
    match = re.search(r"json\">\s*\[\"([^\"]+)\"\]\s*</script>\s*<script[^>]+src=\"([^\"]+)", html)
    if not match:
        return []
    table = re.search(r"\[(?:'\W{2}'[,\]]){1,9}", fetch(urljoin(page_url, match.group(2))))
    if not table:
        return []
    data = _voe_decode(match.group(1), re.findall(r"'(\W{2})'", table.group(0)))
    # direct_access_url is the whole MP4; source is HLS.
    return [(data[key], {"Referer": page_url}) for key in ("direct_access_url", "source", "file") if data.get(key)]


def _mixdrop(html: str, page_url: str, fetch: Callable[[str], str]) -> Resolved:
    if "MDCore" not in html:
        return []
    match = re.search(r"MDCore\.\w*(?:vsr|wurl|surl)\w*\s*=\s*\"([^\"]+)", html)
    return [(urljoin("https:", match.group(1)), {"Referer": page_url})] if match else []


def _mediafire(html: str, page_url: str, fetch: Callable[[str], str]) -> Resolved:
    found = []
    for tag in re.findall(r"<a\b[^>]*(?:id=\"downloadButton\"|aria-label=\"Download file\")[^>]*>", html):
        scrambled = re.search(r"data-scrambled-url=\"([^\"]+)\"", tag)
        if scrambled:
            try:
                found.append(_b64(scrambled.group(1)))
            except ValueError:
                pass
        found += re.findall(r"href=\"([^\"]+)\"", tag)
    found += re.findall(r"https?://download\d*\.mediafire\.com/[^\s\"'<>]+", html)
    # The button href is a placeholder on the scrambled layout: only the CDN counts.
    return [(u, {"Referer": page_url}) for u in dict.fromkeys(found) if re.match(r"https?://download\d*\.mediafire\.com/", u)]


def _maccms(html: str, page_url: str, fetch: Callable[[str], str]) -> Resolved:
    """MACCMS/ewave video CMS: var player_aaaa={"url": ..., "encrypt": 0|1|2, "from": ...}."""
    start = html.find("player_aaaa")
    brace = html.find("{", start)
    if start < 0 or brace < 0:
        return []
    try:
        config, _ = json.JSONDecoder().raw_decode(html, brace)
    except ValueError:
        return []
    url = str(config.get("url") or "")
    encrypt = str(config.get("encrypt", 0))
    try:
        if encrypt == "1":
            url = unquote(url)
        elif encrypt == "2":
            url = unquote(_b64(url))
    except ValueError:
        return []
    headers = {"Referer": page_url}
    if url.startswith(("http", "/")):
        return [(urljoin(page_url, url), headers)]
    if config.get("from") == "ppvodm3u8":
        # The player page is built at runtime from the ids: rebuild its URL.
        site = str(config.get("site_url") or "").replace("\\/", "/") or urljoin(page_url, "/").rstrip("/")
        return [(f"{site}/index.php/m3u8play/play/id/{config.get('id', '')}/nid/{config.get('nid', 1)}/sid/{config.get('sid', 1)}", headers)]
    return []


PAGE_DECODERS = (_streamtape, _voe, _mixdrop, _mediafire, _maccms)


def decode_page(html: str, page_url: str, fetch: Callable[[str], str]) -> Resolved:
    """Media URLs from every player this page is recognised as."""
    found: Resolved = []
    for decoder in PAGE_DECODERS:
        try:
            found += decoder(html, page_url, fetch)
        except Exception as exc:  # noqa: BLE001 - one host's markup change must not stop the rest
            print(f"[RESOLVE] {decoder.__name__} failed: {exc!a}")
    return found


# --- link resolvers: (url, opener) -> Resolved ----------------------------------

def _json(opener, request: Request) -> dict:
    request.add_header("User-Agent", USER_AGENT)
    with opener.open(request, timeout=25) as response:
        return json.loads(response.read().decode("utf-8"))


def _pixeldrain(url: str, opener) -> Resolved:
    match = re.match(r"https?://(?:www\.)?pixeldrain\.(?:com|net)/(?:u|api/file)/(\w+)", url)
    return [(f"https://pixeldrain.com/api/file/{match.group(1)}?download", {})] if match else []


def _onefichier(url: str, opener) -> Resolved:
    """1fichier's free download, no captcha: post the page's form, take "Start your download".

    Free users get one file at a time and a wait between files; that wait is
    reported, not dodged, and [] hands the link on to the browser. Flow as in
    pyload's OneFichierCom plugin.
    """
    if not re.match(r"https?://(?:[\w-]+\.)?1fichier\.com/\?\w+", url):
        return []
    headers = {"User-Agent": USER_AGENT, "Referer": url}

    def read(request: Request) -> str:
        with opener.open(request, timeout=25) as response:
            return response.read().decode("utf-8", "replace")

    page = read(Request(url, headers=headers))
    form = re.search(r'<form[^>]+action="(https://1fichier\.com/\?[\w^_]+)"(.*?)</form>', page, re.S)
    if not form:
        print("[1FICHIER] no free download form (file gone, or premium only)")
        return []
    fields = dict(re.findall(r'<input[^>]+type="hidden"[^>]+name="(\w+)"[^>]+value="([^"]*)"', form.group(2)))
    if re.search(r'name="pass"', form.group(2)):
        print("[1FICHIER] the file is password protected")
        return []
    fields["dl_no_ssl"] = "on"
    answer = read(Request(form.group(1), data=urlencode(fields).encode(), headers=headers))
    link = re.search(r'<a href="(https?://[^"]+)"[^>]*>\s*(?:Start your download|Click here to download)', answer)
    if link:
        return [(link.group(1), {"Referer": url})]
    wait = re.search(r"You must wait (\d+) minutes|Free download in \D*(\d+)", answer)
    print(f"[1FICHIER] free slot busy, wait {next(filter(None, wait.groups()))} min" if wait else "[1FICHIER] no download link in the answer")
    return []


# A one-shot link bound to one proxy (katfile ties it to the exit IP that solved the
# form, and serves it once): _download_resolved pops this "header", uses it as the
# proxy, and fetches the file in a single request, no probe.
PROXY_KEY = "X-Resolved-Proxy"


class KatfileAccessError(RuntimeError):
    """Katfile did not provide a free download through the configured connection."""

    def __init__(self, message: str, *, retry_after: int | None = None):
        super().__init__(message)
        self.retry_after = retry_after


def _katfile_wait_seconds(value: str) -> int:
    """Parse Katfile's human wait text (for example, '1 hour, 21 minutes')."""
    units = {"day": 86400, "hour": 3600, "minute": 60, "second": 1}
    total = 0
    for amount, unit in re.findall(r"(\d+)\s*(days?|hours?|minutes?|seconds?)", value, re.I):
        total += int(amount) * units[unit.lower().rstrip("s")]
    return total


def is_katfile_url(url: str) -> bool:
    host = urlparse(url).netloc.lower().split(":")[0]
    return host == "katfile.com" or host.endswith(".katfile.com") or host in {"katfile.biz", "katfile.online"} or host.endswith((".katfile.biz", ".katfile.online"))


def _katfile(url: str, opener, proxy: str | None = None, status_callback: Callable[[str], None] | None = None) -> Resolved:
    """Submit Katfile's public free form and return its one-shot file URL."""
    if not is_katfile_url(url):
        return []
    if not re.match(r"https?://(?:www\.)?katfile\.\w+/\w{12}", url):
        raise KatfileAccessError("Katfile URL format is not supported.")
    headers = {"User-Agent": USER_AGENT, "Referer": url}

    def read(request: Request) -> str:
        with opener.open(request, timeout=60) as response:
            return response.read().decode("utf-8", "replace")

    def fields(form: str) -> dict[str, str]:  # name and value come in either order
        found = {}
        for tag in re.findall(r"<input[^>]+>", form):
            name, value = re.search(r'name="([\w-]+)"', tag), re.search(r'value="([^"]*)"', tag)
            if name:
                found[name.group(1)] = value.group(1) if value else ""
        return found

    def one_try() -> str:
        """The file link, or why this exit got none."""
        # katfile.online 301s to katfile.biz, and urllib turns a redirected POST into
        # a GET (method_free lost, same page back): post to where the GET landed.
        with opener.open(Request(url, headers=headers), timeout=60) as response:
            page_url, page = response.geturl(), response.read().decode("utf-8", "replace")
        wait = re.search(r"to wait ([^<]+?) till next download", page)  # "You to wait", "You have to wait"
        if wait:
            return f"must wait {wait.group(1)}"
        form = re.search(r'id="btn_download">(.*?)</form>', page, re.S | re.I)
        if not form:
            return "no free download form (file gone, premium only, or a blocked exit)"
        if status_callback:
            status_callback("Submitting Katfile free-download form")
        page = read(Request(page_url, data=urlencode({**fields(form.group(1)), "method_free": "1"}).encode(), headers=headers))
        form = re.search(r'<form[^>]*id="_mform"[^>]*>(.*?)</form>', page, re.S | re.I)
        sitekey = re.search(r'data-sitekey="([^"]+)"', page)
        if not form:
            error = re.search(r'class="err"[^>]*>\s*([^<]+)', page)
            return f"no download2 form: {error.group(1).strip() if error else 'unknown page'}"
        answer = fields(form.group(1))
        if sitekey:
            # Turnstile solves itself in an off-screen headed browser (desktop only).
            # ponytail: vendor/nopecha is kept but unused: it solves on NopeCHA's cloud and needs a paid key.
            try:
                from .browser_sniff import turnstile_token
            except ImportError:
                try:
                    from browser_sniff import turnstile_token
                except ImportError:
                    return "Turnstile CAPTCHA required (no browser on this device)"
            if status_callback:
                status_callback("Solving Katfile Turnstile")
            token = turnstile_token(page_url, sitekey.group(1))
            if not token:
                return "Turnstile not solved"
            answer["cf-turnstile-response"] = token
        if status_callback:
            status_callback("Completing Katfile free-download request")
        page = read(Request(page_url, data=urlencode(answer).encode(), headers=headers))
        link = re.search(r'href="(https?://[^"/]+/d/\w+/[^"]+)"', page)
        if not link:
            error = re.search(r'class="err"[^>]*>\s*([^<]+)', page)
            return f"no file link: {error.group(1).strip() if error else 'captcha refused?'}"
        return html_lib.unescape(link.group(1))

    if status_callback:
        status_callback("Checking Katfile free-download page")
    opener = build_opener(*([ProxyHandler({"http": proxy, "https": proxy})] if proxy else []), HTTPCookieProcessor())
    try:
        found = one_try()
    except (HTTPError, URLError, OSError) as exc:
        raise KatfileAccessError(f"Katfile request failed: {exc}") from exc
    if found.startswith(("https://", "http://")):
        if status_callback:
            status_callback("Katfile link ready; downloading file")
        return [(found, {"Referer": url, **({PROXY_KEY: proxy} if proxy else {})})]
    if status_callback:
        status_callback(f"Katfile blocked: {found}")
    if found.startswith("must wait"):
        wait_text = found.removeprefix("must wait ")
        retry_after = _katfile_wait_seconds(wait_text)
        raise KatfileAccessError(
            f"Katfile free-download wait: {wait_text}",
            retry_after=retry_after or None,
        )
    raise KatfileAccessError(f"Katfile free download unavailable: {found}")


def _gofile_account(opener) -> str:
    """A guest token. /accounts throttles bursts (HTTP 429), so retry with backoff."""
    last: HTTPError | None = None
    for delay in (0, 3, 8):
        if delay:
            time.sleep(delay)
        try:
            return _json(opener, Request("https://api.gofile.io/accounts", data=b"", method="POST"))["data"]["token"]
        except HTTPError as exc:
            if exc.code not in (429, 503):
                raise
            last = exc
            print(f"[RESOLVE] gofile account busy (HTTP {exc.code}), retrying in {delay or 3}s")
    assert last is not None
    raise last


# The site signs API calls with sha256(UA::lang::token::4h-slot::salt), see gofile.io/js/wt.obf.js.
# The salt rotates (5d4f7g8sd45fsd, then 9844d94d963d30, died in 2026): GOFILE_WT_SALT overrides it without a release.
_gofile_salt = os.environ.get("GOFILE_WT_SALT", "12af056dacea0b")


def _gofile_fresh_salt(opener) -> str | None:
    """Desktop only: run the live wt.obf.js in Playwright to read the rotated salt."""
    try:
        try:
            from .browser_sniff import gofile_salt
        except ImportError:
            from browser_sniff import gofile_salt
    except ImportError:  # Android: no Playwright
        return None
    request = Request("https://gofile.io/js/wt.obf.js", headers={"User-Agent": USER_AGENT})
    with opener.open(request, timeout=25) as response:
        return gofile_salt(response.read().decode("utf-8", "replace"))


def _gofile_tree(url: str, opener) -> list[dict]:
    """Every file under a gofile folder, subfolders included, as
    {"link", "headers", "path" (relative, subfolders kept), "size", "md5"}."""
    global _gofile_salt
    match = re.match(r"https?://(?:www\.)?gofile\.io/d/([\w-]+)", url)
    if not match:
        return []
    token = _gofile_account(opener)
    try:
        return _gofile_walk(match.group(1), token, _gofile_salt, opener)
    except HTTPError as exc:
        # A stale salt answers 401 error-notPremium: fetch the new one once and retry.
        # If that fails too, download_from_page falls through to the browser.
        if exc.code != 401:
            raise
        fresh = _gofile_fresh_salt(opener)
        if not fresh or fresh == _gofile_salt:
            raise
        print(f"[RESOLVE] gofile salt rotated: {_gofile_salt} -> {fresh} (set GOFILE_WT_SALT to pin it)")
        _gofile_salt = fresh
        return _gofile_walk(match.group(1), token, fresh, opener)


def _gofile_walk(root: str, token: str, salt: str, opener) -> list[dict]:
    slot = int(time.time() / 14400)
    website_token = hashlib.sha256(f"{USER_AGENT}::en-US::{token}::{slot}::{salt}".encode()).hexdigest()
    cookie = {"Cookie": f"accountToken={token}"}  # the CDN checks the guest account too
    files: list[dict] = []
    seen: set[str] = set()

    def walk(code: str, prefix: str) -> None:
        if code in seen:  # a folder shortcut pointing back up must not loop forever
            return
        seen.add(code)
        children: list[dict] = []
        for page in range(1, 1000):  # 1000 items a page: a big folder spans several
            batch = list(_json(opener, Request(
                f"https://api.gofile.io/contents/{code}?page={page}&pageSize=1000",
                headers={
                    "Authorization": f"Bearer {token}",
                    "X-Website-Token": website_token,
                    "X-BL": "en-US",
                    "Origin": "https://gofile.io",
                    "Referer": "https://gofile.io/",
                },
            ))["data"].get("children", {}).values())
            children += batch
            if len(batch) < 1000:
                break
        used: set[str] = set()  # lower-cased: Windows sees a.mp4 and A.MP4 as one file
        for item in children:
            name = sanitize_filename(item.get("name") or "")
            if item.get("type") == "file" and item.get("link"):
                path = prefix + (name or Path(urlparse(item["link"]).path).name)
                if path.lower() in used:  # two different files, one name: keep both
                    stem, dot, ext = path.rpartition(".") if "." in Path(path).name else (path, "", "")
                    path = f"{stem} ({(item.get('id') or item.get('code') or '')[:8]}){dot}{ext}"
                used.add(path.lower())
                files.append({
                    "link": item["link"],
                    "headers": cookie,
                    "path": path,
                    "size": item.get("size"),
                    "md5": item.get("md5"),
                })
            elif item.get("type") == "folder" and (item.get("code") or item.get("id")):
                walk(item.get("code") or item["id"], f"{prefix}{name or item.get('code') or item['id']}/")

    walk(root, "")
    return files


def _gofile(url: str, opener) -> Resolved:
    return [(item["link"], item["headers"]) for item in _gofile_tree(url, opener)]


def gofile_files(url: str, *, proxy: str | None = None) -> list[dict]:
    """_gofile_tree with its own opener: [] when not a gofile link or the API refuses."""
    opener = build_opener(ProxyHandler({"http": proxy, "https": proxy})) if proxy else build_opener()
    try:
        return _gofile_tree(url, opener)
    except (HTTPError, URLError, OSError, ValueError, KeyError) as exc:
        print(f"[RESOLVE] gofile failed: {exc!a}")
        return []


# --- X (Twitter): reading a tweet yt-dlp cannot ---------------------------------
# yt-dlp reads a tweet through Twitter's guest GraphQL, which answers a tombstone
# for age-restricted ("sensitive") posts: it then reports "No video could be
# found in this tweet" even when the tweet holds a video. The public FixTweet
# mirrors serve the same media without auth, so a status link resolves there.
_TWITTER_HOSTS = ("x.com", "twitter.com")
_FIXTWEET_MIRRORS = ("api.fxtwitter.com", "api.fixupx.com", "api.twittpr.com")


def _tweet_id(url: str) -> str | None:
    match = re.search(r"/status(?:es)?/(\d+)", url)
    return match.group(1) if match else None


def is_twitter_status(url: str) -> bool:
    """True for an x.com/twitter.com post link (a tweet, not a profile)."""
    host = urlparse(url).netloc.lower().split(":")[0]
    if not any(host == domain or host.endswith("." + domain) for domain in _TWITTER_HOSTS):
        return False
    return _tweet_id(url) is not None


def _best_mp4(video: dict) -> str:
    formats = [f for f in video.get("formats", []) if f.get("url") and (f.get("container") or "").lower() == "mp4"]
    if formats:  # the mirror lists 480p -> 720p: keep the largest
        return max(formats, key=lambda f: f.get("bitrate") or 0)["url"]
    return video.get("url") or ""


def _tweet_title(tweet: dict, tweet_id: str) -> str:
    text = " ".join(re.sub(r"https?://\S+", "", tweet.get("text") or "").split()).strip(" #|")
    author = (tweet.get("author") or {}).get("screen_name") or ""
    if text and author:
        return f"{author} - {text}"
    return text or author or f"twitter_{tweet_id}"


def twitter_media(url: str, *, proxy: str | None = None) -> tuple[str, Resolved]:
    """(title, [(video url, headers)]) for a status with media; ("", []) otherwise.

    Mirrors are tried in turn: one only needs to answer. A media-less answer (a
    text or photo tweet) falls through to the next mirror instead of stopping.
    """
    if not is_twitter_status(url):
        return "", []
    tweet_id = _tweet_id(url)
    opener = build_opener(ProxyHandler({"http": proxy, "https": proxy})) if proxy else build_opener()
    tweet = None
    for host in _FIXTWEET_MIRRORS:
        try:
            data = _json(opener, Request(f"https://{host}/i/status/{tweet_id}"))
        except (HTTPError, URLError, OSError, ValueError, KeyError) as exc:
            print(f"[TWITTER] {host} failed: {exc!a}")
            continue
        candidate = data.get("tweet") or data  # fxtwitter nests under "tweet", fixupx does not
        if (candidate.get("media") or {}).get("videos"):
            tweet = candidate
            break
    if not tweet:
        return "", []
    media = [(u, {"Referer": "https://x.com/"}) for u in (_best_mp4(v) for v in tweet["media"]["videos"]) if u]
    if not media:
        return "", []
    return _tweet_title(tweet, tweet_id), media


# File lockers: the file sits behind a wait, a captcha and a speed cap for free
# users, so nothing on the page is sniffable. Debrid, or the user in a browser.
FILE_LOCKER_DOMAINS = (
    "ddownload.com", "ddl.to", "daofile.com", "tezfiles.com", "k2s.cc", "keep2share.cc",
    "fboom.me", "publish2.me", "rapidgator.net", "rg.to", "nitroflare.com", "katfile.com", "katfile.biz", "katfile.online",
    "1fichier.com", "turbobit.net", "hitfile.net", "filefactory.com", "uploady.io",
    "mexa.sh", "fikper.com", "filespace.com", "alfafile.net", "wayupload.com",
)


def is_file_locker(url: str) -> bool:
    host = urlparse(url).netloc.lower().split(":")[0]
    return any(host == domain or host.endswith("." + domain) for domain in FILE_LOCKER_DOMAINS)


# Debrid ("leecher") services: one paid account unlocks every locker at premium
# speed. Tried in this order, each only when the user configured a token.
DEBRID_ENV = {
    "real_debrid": "REAL_DEBRID_TOKEN",
    "alldebrid": "ALLDEBRID_TOKEN",
    "premiumize": "PREMIUMIZE_TOKEN",
    "debrid_link": "DEBRID_LINK_TOKEN",
}


def debrid_tokens() -> dict[str, str]:
    """{service: token} from env vars, else config.json {"debrid": {"alldebrid": "..."}}."""
    section = {}
    if CONFIG_FILE.exists():
        try:
            section = json.loads(CONFIG_FILE.read_text(encoding="utf-8")).get("debrid") or {}
        except (OSError, ValueError, AttributeError):
            pass
    tokens = {}
    for name, env in DEBRID_ENV.items():
        token = str(os.environ.get(env) or (section.get(name) if isinstance(section, dict) else "") or "").strip()
        if token:
            tokens[name] = token
    return tokens


def _real_debrid(url: str, token: str, opener) -> list[str]:
    data = _json(opener, Request(
        "https://api.real-debrid.com/rest/1.0/unrestrict/link",
        data=urlencode({"link": url}).encode(),
        headers={"Authorization": f"Bearer {token}"},
    ))
    return [data["download"]] if data.get("download") else []


def _alldebrid(url: str, token: str, opener) -> list[str]:
    auth = {"Authorization": f"Bearer {token}"}
    answer = _json(opener, Request("https://api.alldebrid.com/v4/link/unlock", data=urlencode({"link": url}).encode(), headers=auth))
    if answer.get("status") != "success":
        print(f"[DEBRID] alldebrid: {(answer.get('error') or {}).get('code', answer)}")
        return []
    data = answer.get("data") or {}
    if data.get("link"):
        return [data["link"]]
    # Some hosts need AllDebrid to fetch the file first: poll, as the docs ask, every 5 s.
    for _ in range(60):  # ponytail: 5 minute cap; big files may need longer, raise it if they do
        if not data.get("delayed"):
            break
        time.sleep(5)
        state = _json(opener, Request("https://api.alldebrid.com/v4/link/delayed", data=urlencode({"id": data["delayed"]}).encode(), headers=auth)).get("data") or {}
        if state.get("status") == 2 and state.get("link"):
            return [state["link"]]
        if state.get("status") == 3:
            break
    return []


def _premiumize(url: str, token: str, opener) -> list[str]:
    answer = _json(opener, Request(
        "https://www.premiumize.me/api/transfer/directdl?" + urlencode({"apikey": token}),
        data=urlencode({"src": url}).encode(),
    ))
    if answer.get("status") != "success":
        print(f"[DEBRID] premiumize: {answer.get('message', answer)}")
        return []
    return [item["link"] for item in answer.get("content") or [] if item.get("link")]


def _debrid_link(url: str, token: str, opener) -> list[str]:
    answer = _json(opener, Request(
        "https://debrid-link.com/api/v2/downloader/add",
        data=json.dumps({"url": url}).encode(),
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
    ))
    value = answer.get("value") or {}
    return [value["downloadUrl"]] if answer.get("success") and value.get("downloadUrl") else []


DEBRID_SERVICES = {"real_debrid": _real_debrid, "alldebrid": _alldebrid, "premiumize": _premiumize, "debrid_link": _debrid_link}


def _debrid(url: str, opener) -> Resolved:
    for name, token in debrid_tokens().items():
        try:
            links = DEBRID_SERVICES[name](url, token, opener)
        except HTTPError as exc:  # host not supported / no premium left: try the next service
            print(f"[DEBRID] {name} refused {url[:80]}: HTTP {exc.code}")
            continue
        except (URLError, OSError, ValueError, KeyError) as exc:
            print(f"[DEBRID] {name} failed: {exc!a}")
            continue
        if links:
            print(f"[DEBRID] unlocked through {name}")
            return [(link, {}) for link in links]
    return []


def resolve_link(
    url: str,
    *,
    proxy: str | None = None,
    debrid: bool = True,
    status_callback: Callable[[str], None] | None = None,
) -> Resolved:
    """File URLs for a share link, without touching the page. [] when no resolver knows it."""
    opener = build_opener(ProxyHandler({"http": proxy, "https": proxy})) if proxy else build_opener()
    # Debrid first: premium speed when the user pays for it, 1fichier's free path otherwise.
    resolvers = (_pixeldrain, _gofile, _debrid, _onefichier, _katfile) if debrid else (_pixeldrain, _gofile)
    for resolver in resolvers:
        try:
            found = resolver(url, opener, proxy, status_callback) if resolver is _katfile else resolver(url, opener)
        except KatfileAccessError:
            raise
        except (HTTPError, URLError, OSError, ValueError, KeyError) as exc:
            print(f"[RESOLVE] {resolver.__name__} failed: {exc!a}")
            continue
        if found:
            return found
    return []


# --- mirror listers: one upload copied to many hosts -----------------------------

# Hosts this module downloads from with no account at all: tried before the rest.
_NO_ACCOUNT_HOSTS = ("pixeldrain.com", "gofile.io", "1fichier.com")


def multiup_mirrors(url: str, *, proxy: str | None = None) -> list[str]:
    """Every live host link of a MultiUp upload, no-account hosts first. [] when not MultiUp.

    The /mirror/ page lists each copy as <a nameHost=.. link=.. validity=..>; "UseNet"
    is MultiUp's own paid fast lane, and copies its checker marked invalid are gone.
    Same parsing as plowshare's multiup_org module.
    """
    match = re.match(r"https?://(?:www\.)?multiup\.(?:io|org|eu)/(?:\w+/)?(?:download/|mirror/)?([0-9a-f]{32})(/[^?#]*)?", url or "")
    if not match:
        return []
    opener = build_opener(ProxyHandler({"http": proxy, "https": proxy})) if proxy else build_opener()
    request = Request(f"https://multiup.io/en/mirror/{match.group(1)}{match.group(2) or ''}", headers={"User-Agent": USER_AGENT})
    try:
        with opener.open(request, timeout=25) as response:
            page = response.read().decode("utf-8", "replace")
    except (HTTPError, URLError, OSError) as exc:
        print(f"[MIRROR] {url[:80]} failed: {exc!a}")
        return []
    links = []
    for tag in re.findall(r"<a\s[^>]*\bnameHost=[^>]*>", page):
        link = re.search(r'\blink="(https?://[^"]+)"', tag)
        if link and 'validity="invalid"' not in tag and "multiup." not in link.group(1):
            links.append(html_lib.unescape(link.group(1)))
    links.sort(key=lambda link: not any(host in link for host in _NO_ACCOUNT_HOSTS))  # stable: MultiUp's order otherwise
    print(f"[MIRROR] {len(links)} live mirror(s) for {url[:80]}")
    return links


# --- folder listers: share link -> every video in its folder ---------------------

def list_landing_folder(url: str, *, proxy: str | None = None) -> list[tuple[str, str, str]]:
    """[(m3u8 url, title, download folder)] for every video in a "Video Landing" share folder (twimgs.cc...).

    The page is an empty shell whose app script talks to a JSON API; the API host is
    baked into that script, so mirror domains work too. "Cargar más" only asks the
    API for the next page, so paging it here gets the whole folder. [] when not one.
    """
    opener = build_opener(ProxyHandler({"http": proxy, "https": proxy})) if proxy else build_opener()
    page = urlparse(url)
    code = page.path.strip("/").rsplit("/", 1)[-1]

    def get(target: str) -> str:
        request = Request(target, headers={"User-Agent": USER_AGENT, "Referer": f"{page.scheme}://{page.netloc}/"})
        with opener.open(request, timeout=25) as response:
            return response.read().decode("utf-8", "replace")

    try:
        script = re.search(r'src="(/assets/app-[\w-]+\.js)"', get(url))
        if not code or not script:
            return []
        source = get(urljoin(url, script.group(1)))
        api = re.search(r'String\("(https://[^"]+)"\)', source)
        if not api or "/app-api/flow/land-page/" not in source:
            return []
        base = api.group(1).rstrip("/") + "/app-api/flow/land-page/"
        info = json.loads(get(base + "getInfo?" + urlencode({"externalLinks": code, "domain": page.netloc})))["data"]["info"]
        extra = info.get("extraInfo") or {}
        # One folder per list: "<link code>_<list name>", or just the code when the list has no name.
        label = str(extra.get("channelName") or info.get("folderName") or "").strip(" .")
        folder = sanitize_filename("_".join(filter(None, (code, label))))
        # A video's extraInfo names the folder it sits in; a folder's own extraInfo names
        # the whole channel above it, so a folder link lists itself.
        listing = code if (info.get("netDiskInfo") or {}).get("isFolder") else extra.get("externalLinks") or code
        found: dict[str, str] = {}  # keyed by URL: a file listed twice is fetched once
        for page_no in range(1, 101):  # ponytail: 100 pages x 100 videos, a cap against an API that never says done
            data = json.loads(get(base + "list_by_links_page?" + urlencode({
                "externalLinks": listing,
                "pageNo": page_no,
                "pageSize": 100,
                "sortOrder": extra.get("sortOrder") or 2,
                "domain": page.netloc,
            })))["data"]
            items = data.get("list") or []
            for item in items:  # ponytail: subfolders skipped, open their own link to get them
                if not item.get("isFolder") and item.get("m3u8Url"):
                    found.setdefault(item["m3u8Url"], Path(item.get("name") or "video").stem)
            if not items or page_no * 100 >= int(data.get("total") or 0):
                break
    except (HTTPError, URLError, OSError, ValueError, KeyError, TypeError) as exc:
        print(f"[FOLDER] {url[:80]} failed: {exc!a}")
        return []
    print(f"[FOLDER] {len(found)} video(s) in {url}")
    return [(media_url, title, folder) for media_url, title in found.items()]


def list_dood_folder(url: str, *, proxy: str | None = None) -> list[tuple[str, str, str]]:
    """[(player url, title, download folder)] for a DoodStream folder (playmogo.com/f/<code>, dood mirrors).

    Each /e/ player link then downloads like a pasted one (pass_md5 in download_from_page).
    Cloudflare answers urllib with 403, so this needs curl_cffi: desktop only, [] in the APK.
    """
    match = re.match(r"https?://[^/]+/f/(\w+)", url)
    if not match:
        return []
    try:
        from curl_cffi import requests as cffi
    except ImportError:
        return []
    try:
        page = cffi.get(url, impersonate="chrome", timeout=30, proxies={"http": proxy, "https": proxy} if proxy else None).text
    except Exception as exc:  # noqa: BLE001 - curl_cffi raises its own error types
        print(f"[FOLDER] {url[:80]} failed: {exc!a}")
        return []
    if "DoodStream" not in page:  # a /f/ path on some other site
        return []
    found: dict[str, str] = {}  # every row is titled after the uploader: the code tells them apart
    for title, link in re.findall(r"<h4>(.*?)</h4>.*?href=\"(https?://[^\"]+/e/\w+)\"", page, re.S):
        found.setdefault(link, f"{html_lib.unescape(title).strip()} {link.rsplit('/', 1)[-1]}")
    print(f"[FOLDER] {len(found)} video(s) in {url}")  # ponytail: one page; page through it if a folder ever shows a pager
    return [(link, title, match.group(1)) for link, title in found.items()]

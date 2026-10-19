import base64
import codecs
import hashlib
import io
import json
import time
import importlib.util
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.parse import quote
from urllib.response import addinfourl

from yt_dlp.cookies import YoutubeDLCookieJar

from src.browser_sniff import _FREE_STEP_JS, _rank
from src.download_core import sniff_media
from src.host_resolvers import (
    KatfileAccessError,
    PROXY_KEY,
    USER_AGENT,
    decode_page,
    gofile_files,
    is_file_locker,
    is_katfile_url,
    is_twitter_status,
    list_dood_folder,
    list_landing_folder,
    multiup_mirrors,
    resolve_link,
    twitter_media,
    unobfuscate,
)

from src.direct_download import sanitize_filename

NO_CONFIG = Path("no-such-dir/config.json")


def b64(text: str) -> str:
    return base64.b64encode(text.encode()).decode()


def no_fetch(url):
    raise AssertionError(f"unexpected fetch {url}")


class FakeOpener:
    """Answers API calls from a {url prefix: json or exception} table and records requests."""

    def __init__(self, answers):
        self.answers = answers
        self.requests = []

    def open(self, request, timeout=None):
        self.requests.append(request)
        for prefix, answer in self.answers.items():
            if request.full_url.startswith(prefix):
                if isinstance(answer, Exception):
                    raise answer
                return io.BytesIO((answer if isinstance(answer, str) else json.dumps(answer)).encode())
        raise AssertionError(f"unexpected request {request.full_url}")


class PageDecoderTests(unittest.TestCase):
    def test_streamtape_rebuilds_link_from_the_last_substring_chain(self) -> None:
        page = (
            "document.getElementById('ideoolink').innerHTML = '//streamtape.com/get_video?id=AB&token=' + ('decoy');"
            "document.getElementById('robotlink').innerHTML = '//streamtape.com/get_video?id=AB&expires=1&token=' "
            "+ ('xcdTOK').substring(1).substring(2);"
        )
        self.assertEqual(
            decode_page(page, "https://streamtape.com/e/AB", no_fetch),
            [("https://streamtape.com/get_video?id=AB&expires=1&token=TOK&stream=1", {"Referer": "https://streamtape.com/e/AB"})],
        )

    def test_voe_decodes_payload_on_any_mirror_domain(self) -> None:
        data = {"direct_access_url": "https://cdn.voe/v.mp4", "source": "https://cdn.voe/master.m3u8"}
        # Invert the player's decoding: b64 -> reverse -> shift +3 -> b64 -> junk -> rot13.
        shifted = "".join(chr(ord(c) + 3) for c in b64(json.dumps(data))[::-1])
        encoded = b64(shifted)
        encoded = encoded[:5] + "@$" + encoded[5:10] + "^^" + encoded[10:]
        payload = codecs.encode(encoded, "rot13")
        page = f'<script type="application/json">["{payload}"]</script><script src="/js/loader.js"></script>'
        scripts = {"https://brucevotewithin.com/js/loader.js": "var t=['@$','^^','~~'];"}
        found = decode_page(page, "https://brucevotewithin.com/e/x1", scripts.__getitem__)
        self.assertEqual([u for u, _ in found], ["https://cdn.voe/v.mp4", "https://cdn.voe/master.m3u8"])

    def test_mixdrop_reads_unpacked_wurl(self) -> None:
        page = 'MDCore.ref="x";MDCore.wurl="//a-delivery.mxcontent.net/v/abc.mp4?s=1&e=2";'
        self.assertEqual(
            [u for u, _ in decode_page(page, "https://mixdrop.ag/e/abc", no_fetch)],
            ["https://a-delivery.mxcontent.net/v/abc.mp4?s=1&e=2"],
        )

    def test_mediafire_prefers_scrambled_cdn_url_over_placeholder_href(self) -> None:
        cdn = "https://download1234.mediafire.com/key/abc/file.zip"
        page = f'<a class="input" aria-label="Download file" href="https://www.mediafire.com/x" data-scrambled-url="{b64(cdn)}">'
        self.assertEqual([u for u, _ in decode_page(page, "https://www.mediafire.com/file/abc", no_fetch)], [cdn])

    def test_maccms_player_config_in_all_encodings(self) -> None:
        video = "https://cdn.x/index.m3u8"
        for encrypt, value in ((0, video), (1, quote(video, safe="")), (2, b64(quote(video, safe="")))):
            page = f'<script>var player_aaaa={json.dumps({"url": value, "encrypt": encrypt, "from": "dplayer"})}</script>'
            self.assertEqual([u for u, _ in decode_page(page, "https://tv.x/play/1", no_fetch)], [video], encrypt)
        page = '<script>var player_aaaa={"url":"","from":"ppvodm3u8","id":"9","sid":"2","nid":"3"}</script>'
        self.assertEqual(
            [u for u, _ in decode_page(page, "https://tv.x/play/9", no_fetch)],
            ["https://tv.x/index.php/m3u8play/play/id/9/nid/3/sid/2"],
        )

    def test_unrecognised_page_decodes_to_nothing(self) -> None:
        self.assertEqual(decode_page("<html><video></video></html>", "https://x.test/", no_fetch), [])

    def test_atob_pages_are_decoded_before_sniffing(self) -> None:
        hidden = quote('<video src="https://cdn.x/hidden.mp4"></video>')
        page = f'<script>document.write(decodeURIComponent(atob("{b64(hidden)}")))</script>'
        self.assertIn("https://cdn.x/hidden.mp4", unobfuscate(page))
        self.assertEqual(sniff_media(page)[1], ["https://cdn.x/hidden.mp4"])

    def test_sniff_resolves_relative_player_sources(self) -> None:
        page = "jwplayer('p').setup({sources: [{file: '/hls/abc/master.m3u8?t=1'}]});"
        self.assertEqual(sniff_media(page, "https://embed.x/e/abc")[1], ["https://embed.x/hls/abc/master.m3u8?t=1"])


class LinkResolverTests(unittest.TestCase):
    def test_multiup_lists_live_mirrors_no_account_hosts_first(self) -> None:
        # Markup as served by multiup.io/en/mirror/<id>/<name> (2026-10).
        page = """
            <a href="/download-fast/762c/a.7z" nameHost="UseNet" link="/download-fast/762c/a.7z" validity="valid" id="0">
            <a href="https://mixdrop.ag/f/l79" target="_blank" nameHost="mixdrop.ag" link="https://mixdrop.ag/f/l79" validity="valid">
            <a href="https://gofile.io/d/SL7" target="_blank" nameHost="gofile.io" link="https://gofile.io/d/SL7" validity="invalid">
            <a href="https://1fichier.com/?63h&amp;af=1" target="_blank" nameHost="1fichier.com"
               link="https://1fichier.com/?63h&amp;af=1" validity="valid">"""
        opener = FakeOpener({"https://multiup.io/en/mirror/762ce61a5ae8f962d2035adb0cf2c694/a.7z": page})
        with patch("src.host_resolvers.build_opener", return_value=opener):
            found = multiup_mirrors("https://multiup.io/download/762ce61a5ae8f962d2035adb0cf2c694/a.7z")
        self.assertEqual(found, ["https://1fichier.com/?63h&af=1", "https://mixdrop.ag/f/l79"])
        self.assertEqual(multiup_mirrors("https://example.com/download/x"), [])

    def _onefichier(self, answer: str):
        """1fichier answers the page on GET and the free-download result on the form POST."""
        page = ('<form method="post" action="https://1fichier.com/?abc123">'
                '<input type="hidden" name="adz" value="7.1">'
                '<input type="submit" value="Access to download"></form>')
        posted = []

        class Opener:
            def open(self, request, timeout=None):
                if request.data:
                    posted.append(dict(p.split("=") for p in request.data.decode().split("&")))
                return io.BytesIO((answer if request.data else page).encode())

        with patch("src.host_resolvers.build_opener", return_value=Opener()), patch("src.host_resolvers.debrid_tokens", return_value={}):
            return resolve_link("https://1fichier.com/?abc123"), posted

    def test_onefichier_free_form_gives_the_one_shot_link(self) -> None:
        found, posted = self._onefichier('<a href="https://a-7.1fichier.com/c123" class="ok btn-general">Start your download</a>')
        self.assertEqual(found, [("https://a-7.1fichier.com/c123", {"Referer": "https://1fichier.com/?abc123"})])
        self.assertEqual(posted, [{"adz": "7.1", "dl_no_ssl": "on"}])

    def test_onefichier_wait_between_free_files_is_reported_not_dodged(self) -> None:
        found, _ = self._onefichier("<div>You must wait 42 minutes between each free download</div>")
        self.assertEqual(found, [])

    def test_katfile_wait_limit_is_reported_without_rotating_proxy(self) -> None:
        url = "https://katfile.online/uez0dn87whvy/a.mp4"
        landed = "https://katfile.biz/uez0dn87whvy/a.mp4"
        statuses = []

        class Opener:
            def open(self, request, timeout=None):
                return addinfourl(io.BytesIO(b'<div id="delay-box">You to wait 1 hour, 21 minutes till next download</div>'), {}, landed)

        with patch("src.host_resolvers.build_opener", return_value=Opener()), \
                patch("src.host_resolvers.debrid_tokens", return_value={}):
            with self.assertRaisesRegex(KatfileAccessError, "wait: 1 hour, 21 minutes") as caught:
                resolve_link(url, status_callback=statuses.append)
        self.assertEqual(caught.exception.retry_after, 4860)
        self.assertEqual(statuses, ["Checking Katfile free-download page", "Katfile blocked: must wait 1 hour, 21 minutes"])

    def test_katfile_wait_parser_supports_mixed_units(self) -> None:
        from src.host_resolvers import _katfile_wait_seconds

        self.assertEqual(_katfile_wait_seconds("1 hour, 29 minutes, 25 seconds"), 5365)
        self.assertEqual(_katfile_wait_seconds("2 days, 3 hours"), 183600)

    def _katfile_turnstile(self, token):
        url = "https://katfile.biz/uez0dn87whvy/a.mp4"
        pages = [
            '<form id="btn_download"><input name="op" value="download1"></form>',
            '<form id="_mform"><input name="op" value="download2"></form>'
            '<div class="cf-turnstile" data-sitekey="0xKEY"></div>',
            '<a href="https://s1.katfile.biz:183/d/abc123/a.mp4">Download</a>',
        ]
        posted = []

        class Opener:
            def open(self, request, timeout=None):
                if request.data:
                    posted.append(dict(pair.split("=") for pair in request.data.decode().split("&")))
                return addinfourl(io.BytesIO(pages.pop(0).encode()), {}, url)

        with patch("src.host_resolvers.build_opener", return_value=Opener()), \
                patch("src.host_resolvers.debrid_tokens", return_value={}), \
                patch("src.browser_sniff.turnstile_token", return_value=token) as solve:
            try:
                return resolve_link(url), posted
            finally:
                solve.assert_called_once_with(url, "0xKEY")

    def test_katfile_turnstile_is_solved_and_sent_with_download2(self) -> None:
        found, posted = self._katfile_turnstile("TOK")
        self.assertEqual(found, [("https://s1.katfile.biz:183/d/abc123/a.mp4", {"Referer": "https://katfile.biz/uez0dn87whvy/a.mp4"})])
        self.assertEqual(posted[-1], {"op": "download2", "cf-turnstile-response": "TOK"})

    def test_katfile_unsolved_turnstile_raises(self) -> None:
        with self.assertRaisesRegex(KatfileAccessError, "Turnstile not solved"):
            self._katfile_turnstile(None)

    def test_katfile_public_form_download_needs_no_captcha_solver(self) -> None:
        url = "https://katfile.biz/uez0dn87whvy/a.mp4"
        pages = [
            '<form id="btn_download"><input name="op" value="download1"></form>',
            '<form id="_mform"><input name="op" value="download2"><input name="rand" value="r1"></form>',
            '<a href="https://s1.katfile.biz:183/d/abc123/a.mp4">Download</a>',
        ]
        posted = []

        class Opener:
            def open(self, request, timeout=None):
                if request.data:
                    posted.append(dict(pair.split("=") for pair in request.data.decode().split("&")))
                return addinfourl(io.BytesIO(pages.pop(0).encode()), {}, url)

        with patch("src.host_resolvers.build_opener", return_value=Opener()), \
                patch("src.host_resolvers.debrid_tokens", return_value={}):
            found = resolve_link(url, proxy="http://proxy.test:8080")
        self.assertEqual(found, [
            ("https://s1.katfile.biz:183/d/abc123/a.mp4", {
                "Referer": url,
                PROXY_KEY: "http://proxy.test:8080",
            }),
        ])
        self.assertEqual(posted, [{"op": "download1", "method_free": "1"}, {"op": "download2", "rand": "r1"}])

    def test_katfile_url_classifier_matches_supported_domains(self) -> None:
        self.assertTrue(is_katfile_url("https://katfile.online/uez0dn87whvy/a.mp4"))
        self.assertTrue(is_katfile_url("https://www.katfile.biz/uez0dn87whvy/a.mp4"))
        self.assertFalse(is_katfile_url("https://notkatfile.online/uez0dn87whvy/a.mp4"))

    def test_pixeldrain_share_link_becomes_api_download(self) -> None:
        self.assertEqual(
            resolve_link("https://pixeldrain.com/u/aBc123", debrid=False),
            [("https://pixeldrain.com/api/file/aBc123?download", {})],
        )

    def test_gofile_signs_api_call_and_passes_guest_cookie(self) -> None:
        opener = FakeOpener({
            "https://api.gofile.io/accounts": {"status": "ok", "data": {"token": "GUEST"}},
            "https://api.gofile.io/contents/Ab12": {"status": "ok", "data": {"children": {
                "1": {"type": "file", "link": "https://store1.gofile.io/download/web/1/a.mp4"},
                "2": {"type": "folder"},
            }}},
        })
        with patch("src.host_resolvers.build_opener", return_value=opener):
            found = resolve_link("https://gofile.io/d/Ab12", debrid=False)
        self.assertEqual(found, [("https://store1.gofile.io/download/web/1/a.mp4", {"Cookie": "accountToken=GUEST"})])
        contents = opener.requests[1]
        wt = hashlib.sha256(f"{USER_AGENT}::en-US::GUEST::{int(time.time() / 14400)}::12af056dacea0b".encode()).hexdigest()
        self.assertEqual(contents.get_header("X-website-token"), wt)
        self.assertEqual(contents.get_header("Authorization"), "Bearer GUEST")

    def test_gofile_stale_salt_401_recovers_new_salt_and_retries(self) -> None:
        new_wt = hashlib.sha256(f"{USER_AGENT}::en-US::GUEST::{int(time.time() / 14400)}::NEWSALT".encode()).hexdigest()

        class RotatedOpener(FakeOpener):
            def open(self, request, timeout=None):  # gofile only accepts calls signed with the new salt
                if "/contents/" in request.full_url and request.get_header("X-website-token") != new_wt:
                    raise HTTPError(request.full_url, 401, "error-notPremium", {}, None)
                return super().open(request, timeout)

        opener = RotatedOpener({
            "https://api.gofile.io/accounts": {"data": {"token": "GUEST"}},
            "https://gofile.io/js/wt.obf.js": "function generateWT(t){}",
            "https://api.gofile.io/contents/Ab12": {"data": {"children": {"1": {"type": "file", "name": "a.mp4", "link": "https://s/a.mp4"}}}},
        })
        with patch("src.host_resolvers.build_opener", return_value=opener), \
                patch("src.host_resolvers._gofile_salt", "OLDSALT"), \
                patch("src.browser_sniff.gofile_salt", return_value="NEWSALT") as probe:
            files = gofile_files("https://gofile.io/d/Ab12")
            import src.host_resolvers as hr
            self.assertEqual(hr._gofile_salt, "NEWSALT")  # later folders skip the probe
        self.assertEqual([f["path"] for f in files], ["a.mp4"])
        probe.assert_called_once_with("function generateWT(t){}")

    def test_gofile_tree_walks_subfolders_with_size_and_md5(self) -> None:
        opener = FakeOpener({
            "https://api.gofile.io/accounts": {"data": {"token": "GUEST"}},
            "https://api.gofile.io/contents/Root": {"data": {"children": {
                "1": {"type": "file", "name": "a.mp4", "size": 3, "md5": "m1", "link": "https://s/1/a.mp4"},
                "2": {"type": "folder", "name": "Mate: media", "code": "Sub"},
            }}},
            "https://api.gofile.io/contents/Sub": {"data": {"children": {
                "3": {"type": "file", "name": "algebra.pdf", "size": 9, "md5": "m3", "link": "https://s/3/algebra.pdf"},
                "4": {"type": "folder", "name": "loop", "code": "Root"},  # points back up: not walked twice
            }}},
        })
        with patch("src.host_resolvers.build_opener", return_value=opener):
            files = gofile_files("https://gofile.io/d/Root")
        self.assertEqual([(f["path"], f["size"], f["md5"]) for f in files],
                         [("a.mp4", 3, "m1"), (f"{sanitize_filename('Mate: media')}/algebra.pdf", 9, "m3")])

    def test_gofile_tree_pages_big_folders_and_keeps_same_named_files_apart(self) -> None:
        class PagedOpener:
            def open(self, request, timeout=None):
                if request.full_url.endswith("/accounts"):
                    return io.BytesIO(json.dumps({"data": {"token": "GUEST"}}).encode())
                if "page=1&" in request.full_url:  # a full page: 1000 files, then more on page 2
                    children = {str(i): {"type": "file", "id": f"id{i}", "name": f"f{i}.jpg", "link": f"https://s/{i}"} for i in range(1000)}
                else:
                    children = {
                        "a": {"type": "file", "id": "abcdefgh1", "name": "Song.mp3", "link": "https://s/a"},
                        "b": {"type": "file", "id": "zyxwvuts2", "name": "song.MP3", "link": "https://s/b"},
                    }
                return io.BytesIO(json.dumps({"data": {"children": children}}).encode())

        with patch("src.host_resolvers.build_opener", return_value=PagedOpener()):
            files = gofile_files("https://gofile.io/d/Big")
        self.assertEqual(len(files), 1002)
        self.assertEqual([f["path"] for f in files[-2:]], ["Song.mp3", "song (zyxwvuts).MP3"])

    def test_gofile_retries_the_throttled_account_endpoint(self) -> None:
        class ThrottledOpener:
            def __init__(self):
                self.attempts = 0

            def open(self, request, timeout=None):
                if request.full_url.endswith("/accounts"):
                    self.attempts += 1
                    if self.attempts <= 2:  # 429 on the first bursts, then it answers
                        raise HTTPError(request.full_url, 429, "Too Many Requests", None, None)
                    return io.BytesIO(json.dumps({"data": {"token": "GUEST"}}).encode())
                return io.BytesIO(json.dumps({"data": {"children": {
                    "1": {"type": "file", "link": "https://store1.gofile.io/download/web/1/a.mp4"},
                }}}).encode())

        opener = ThrottledOpener()
        with patch("src.host_resolvers.build_opener", return_value=opener), \
                patch("src.host_resolvers.time.sleep") as sleep:
            found = resolve_link("https://gofile.io/d/Ab12", debrid=False)

        self.assertEqual(found, [("https://store1.gofile.io/download/web/1/a.mp4", {"Cookie": "accountToken=GUEST"})])
        self.assertEqual(sleep.call_count, 2)
        self.assertEqual(opener.attempts, 3)

    def test_landing_folder_lists_every_page_of_videos_once(self) -> None:
        api = "https://abc.cdn.test/app-api/flow/land-page/"
        video = "https://vid.test/{}/playlist.m3u8".format
        opener = FakeOpener({
            "https://mirror.test/2EELyy": '<div id="app"></div><script src="/assets/app-ecf8.js" defer></script>',
            "https://mirror.test/assets/app-ecf8.js": 'new URL(String("https://abc.cdn.test").trim());He("/app-api/flow/land-page/list_by_links_page")',
            f"{api}getInfo?externalLinks=2EELyy&domain=mirror.test": {"code": 0, "data": {"info": {"extraInfo": {"externalLinks": "y0LXQE", "sortOrder": "2", "channelName": "new/10.3"}}}},
            f"{api}list_by_links_page?externalLinks=y0LXQE&pageNo=1&": {"code": 0, "data": {"total": 101, "list": [
                {"name": "まとめ (3).mp4", "isFolder": False, "m3u8Url": video("a")},
                {"name": "sub", "isFolder": True, "m3u8Url": None},
            ] + [{"name": f"v{n}.mp4", "isFolder": False, "m3u8Url": video(n)} for n in range(98)]}},
            f"{api}list_by_links_page?externalLinks=y0LXQE&pageNo=2&": {"code": 0, "data": {"total": 101, "list": [
                {"name": "dup.mp4", "isFolder": False, "m3u8Url": video("a")},  # same file listed twice
            ]}},
        })
        with patch("src.host_resolvers.build_opener", return_value=opener):
            found = list_landing_folder("https://mirror.test/2EELyy")
        # One download folder per list: link code + list name, never a path.
        self.assertEqual(found[0], (video("a"), "まとめ (3)", "2EELyy_new_10.3"))
        self.assertEqual(len(found), 99)
        self.assertEqual(len(opener.requests), 5)  # page, script, info, two list pages: no third page

    def test_folder_link_lists_that_folder_not_the_whole_channel(self) -> None:
        # On a folder's own link extraInfo.externalLinks is the channel (634 videos), not the folder.
        api = "https://api.test/app-api/flow/land-page/"
        opener = FakeOpener({
            "https://m.test/y0LXQE": '<script src="/assets/app-1.js"></script>',
            "https://m.test/assets/app-1.js": 'new URL(String("https://api.test"));"/app-api/flow/land-page/"',
            f"{api}getInfo": {"data": {"info": {
                "netDiskInfo": {"isFolder": True, "landingPage": "y0LXQE"},
                "extraInfo": {"externalLinks": "1JL3Ep", "channelName": "new 10.3"},
            }}},
            f"{api}list_by_links_page?externalLinks=y0LXQE&": {"data": {"total": 1, "list": [{"name": "a.mp4", "m3u8Url": "https://v.test/a.m3u8"}]}},
        })
        with patch("src.host_resolvers.build_opener", return_value=opener):
            self.assertEqual(list_landing_folder("https://m.test/y0LXQE"), [("https://v.test/a.m3u8", "a", "y0LXQE_new 10.3")])

    def test_other_pages_are_not_landing_folders(self) -> None:
        opener = FakeOpener({
            "https://site.test/v/1": '<script src="/assets/app-1.js"></script>',
            "https://site.test/assets/app-1.js": 'new URL(String("https://api.site.test"))',
        })
        with patch("src.host_resolvers.build_opener", return_value=opener):
            self.assertEqual(list_landing_folder("https://site.test/v/1"), [])
        unnamed = FakeOpener({
            "https://m.test/Ab1": '<script src="/assets/app-1.js"></script>',
            "https://m.test/assets/app-1.js": 'new URL(String("https://api.test"));"/app-api/flow/land-page/"',
            "https://api.test/app-api/flow/land-page/getInfo": {"data": {"info": {"extraInfo": {"channelName": ".."}}}},
            "https://api.test/app-api/flow/land-page/list_by_links_page": {"data": {"total": 1, "list": [{"name": "x.mp4", "m3u8Url": "https://v.test/x.m3u8"}]}},
        })
        with patch("src.host_resolvers.build_opener", return_value=unnamed):
            self.assertEqual(list_landing_folder("https://m.test/Ab1"), [("https://v.test/x.m3u8", "x", "Ab1")])
        with patch("src.host_resolvers.build_opener", return_value=FakeOpener({"https://down.test/": HTTPError("https://down.test/x", 404, "gone", None, None)})):
            self.assertEqual(list_landing_folder("https://down.test/x"), [])

    def test_dood_folder_lists_every_player_link(self) -> None:
        page = ("<title>1313 - DoodStream</title>"
                '<li><h4>@AM1</h4><a href="https://playmogo.com/e/0rpypkqih6xz">View</a></li>'
                '<li><h4>@AM1</h4><a href="https://playmogo.com/e/41r2e1xmfu13">View</a></li>')
        from types import SimpleNamespace
        with patch("curl_cffi.requests.get", return_value=SimpleNamespace(text=page)) as get:
            found = list_dood_folder("https://playmogo.com/f/s0e7p36glf")
            self.assertEqual(found, [
                ("https://playmogo.com/e/0rpypkqih6xz", "@AM1 0rpypkqih6xz", "s0e7p36glf"),
                ("https://playmogo.com/e/41r2e1xmfu13", "@AM1 41r2e1xmfu13", "s0e7p36glf"),
            ])
            self.assertEqual(list_dood_folder("https://playmogo.com/e/0rpypkqih6xz"), [])  # a video, not a folder
        get.assert_called_once()

    def test_real_debrid_unlocks_with_token_and_shrugs_off_refusals(self) -> None:
        link = "https://1fichier.com/?abc"
        ok = FakeOpener({"https://api.real-debrid.com/": {"download": "https://x.download.real-debrid.com/d/1/f.mkv"}})
        # Refused by debrid: 1fichier's own free path is tried next (here the file is gone).
        refused = FakeOpener({"https://api.real-debrid.com/": HTTPError(link, 503, "hoster_unsupported", {}, None),
                              link: HTTPError(link, 404, "Not Found", {}, None)})
        with patch.dict("os.environ", {"REAL_DEBRID_TOKEN": "T"}, clear=True), patch("src.host_resolvers.CONFIG_FILE", NO_CONFIG):
            with patch("src.host_resolvers.build_opener", return_value=ok):
                self.assertEqual(resolve_link(link), [("https://x.download.real-debrid.com/d/1/f.mkv", {})])
            self.assertEqual(ok.requests[0].get_header("Authorization"), "Bearer T")
            with patch("src.host_resolvers.build_opener", return_value=refused):
                self.assertEqual(resolve_link(link), [])
            # Nested hops (ad iframes) never spend debrid calls.
            with patch("src.host_resolvers.build_opener", return_value=ok):
                self.assertEqual(resolve_link(link, debrid=False), [])

    def test_next_debrid_service_is_tried_and_alldebrid_delayed_links_are_polled(self) -> None:
        link = "https://ddownload.com/abc123/book.pdf"
        opener = FakeOpener({
            "https://api.real-debrid.com/": HTTPError(link, 503, "hoster_unsupported", {}, None),
            "https://api.alldebrid.com/v4/link/unlock": {"status": "success", "data": {"delayed": 77}},
            "https://api.alldebrid.com/v4/link/delayed": {"status": "success", "data": {"status": 2, "link": "https://ad.cdn/book.pdf"}},
        })
        with TemporaryDirectory() as tmp:
            config = Path(tmp) / "config.json"
            config.write_text(json.dumps({"debrid": {"real_debrid": "R", "alldebrid": "A", "premiumize": "P"}}), encoding="utf-8")
            with patch.dict("os.environ", {}, clear=True), patch("src.host_resolvers.CONFIG_FILE", config),                     patch("src.host_resolvers.build_opener", return_value=opener), patch("src.host_resolvers.time.sleep"):
                self.assertEqual(resolve_link(link), [("https://ad.cdn/book.pdf", {})])
        self.assertEqual([r.full_url.split("?")[0] for r in opener.requests], [
            "https://api.real-debrid.com/rest/1.0/unrestrict/link",
            "https://api.alldebrid.com/v4/link/unlock",
            "https://api.alldebrid.com/v4/link/delayed",
        ])  # premiumize never asked: alldebrid already unlocked it
        self.assertEqual(opener.requests[1].get_header("Authorization"), "Bearer A")

    def test_premiumize_and_debrid_link_answers(self) -> None:
        link = "https://tezfiles.com/file/abc"
        premiumize = FakeOpener({"https://www.premiumize.me/": {"status": "success", "content": [{"path": "a.mkv", "link": "https://pm.cdn/a.mkv"}]}})
        debrid_link = FakeOpener({"https://debrid-link.com/": {"success": True, "value": {"downloadUrl": "https://dl.cdn/a.mkv"}}})
        for env, opener, expected in (("PREMIUMIZE_TOKEN", premiumize, "https://pm.cdn/a.mkv"), ("DEBRID_LINK_TOKEN", debrid_link, "https://dl.cdn/a.mkv")):
            with patch.dict("os.environ", {env: "K"}, clear=True), patch("src.host_resolvers.CONFIG_FILE", NO_CONFIG),                     patch("src.host_resolvers.build_opener", return_value=opener):
                self.assertEqual(resolve_link(link), [(expected, {})], env)
        self.assertIn("apikey=K", premiumize.requests[0].full_url)
        self.assertEqual(json.loads(debrid_link.requests[0].data), {"url": link})

    def test_file_lockers_are_recognised_by_domain(self) -> None:
        for url in ("https://ddownload.com/x", "https://www.daofile.com/x", "https://tezfiles.com/file/x", "https://k2s.cc/file/x"):
            self.assertTrue(is_file_locker(url), url)
        for url in ("https://notddownload.com/x", "https://youtube.com/watch?v=1", "https://pixeldrain.com/u/x"):
            self.assertFalse(is_file_locker(url), url)

    def test_browser_ranks_manifests_then_biggest_file(self) -> None:
        caught = [("https://ads.x/pre.mp4", "video/mp4", 400_000), ("https://cdn.x/movie.mp4", "video/mp4", 900_000_000),
                  ("https://cdn.x/master.m3u8", "application/vnd.apple.mpegurl", 0)]
        self.assertEqual([u for u, _, _ in sorted(caught, key=_rank)],
                         ["https://cdn.x/master.m3u8", "https://cdn.x/movie.mp4", "https://ads.x/pre.mp4"])
        # An ad network's HLS must not beat the page's own file (w3schools serves a viously ad beside its mp4).
        caught = [("https://www.viously.com/hls/index.m3u8", "application/x-mpegurl", 0),
                  ("https://www.w3schools.com/html/mov_bbb.mp4", "video/mp4", 788_493)]
        page = "https://www.w3schools.com/html/html5_video.asp"
        self.assertEqual(sorted(caught, key=lambda item: _rank(item, page))[0][0], "https://www.w3schools.com/html/mov_bbb.mp4")
        # The site's own hover preview must not beat the real file on its CDN.
        caught = [("https://tube.test/previews/123.mp4", "video/mp4", 2_000_000),
                  ("https://cdn.other.test/v/123_720p.mp4", "video/mp4", 0)]
        self.assertEqual(sorted(caught, key=lambda item: _rank(item, "https://tube.test/v/123"))[0][0],
                         "https://cdn.other.test/v/123_720p.mp4")


class LeechFreeStepTests(unittest.TestCase):
    """The leech browser presses the free path's buttons; the captcha stays the user's."""

    def test_free_buttons_pressed_premium_never_and_last_step_waits_for_the_captcha(self) -> None:
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            self.skipTest("playwright not installed")
        cases = {
            '<input type="submit" name="method_premium" value="Premium Download">'
            '<input type="submit" name="method_free" value="Free Download">': "Free Download",
            '<button>Fast download</button><a href="#">Slow download</a>': "Slow download",
            '<button id="fbtn1">SLOW SPEED DOWNLOAD</button>': "SLOW SPEED DOWNLOAD",
            '<button>Descarga lenta</button>': "Descarga lenta",
            '<textarea name="g-recaptcha-response"></textarea><button id="downloadbtn">Create Download Link</button>': None,
            '<textarea name="g-recaptcha-response">ok</textarea><button id="downloadbtn">Create Download Link</button>': "Create Download Link",
            '<button id="downloadbtn" disabled>Create Download Link</button>': None,  # countdown still running
            '<a href="#">Download our app</a><a href="#">Upgrade to premium</a>': None,
        }
        with sync_playwright() as playwright:
            browser = None
            for channel in (None, "msedge", "chrome"):
                try:
                    browser = playwright.chromium.launch(headless=True, channel=channel)
                    break
                except Exception:  # noqa: BLE001 - that browser is not installed
                    continue
            if browser is None:
                self.skipTest("no Chromium/Edge for playwright")
            page = browser.new_page()
            for html, pressed in cases.items():
                page.set_content(f"<form onsubmit='return false'>{html}</form>")
                self.assertEqual(page.evaluate(_FREE_STEP_JS), pressed, html)
            browser.close()


class TwitterResolverTests(unittest.TestCase):
    """yt-dlp tombstones age-restricted tweets, so a mirror supplies the media."""

    def test_status_with_video_resolves_to_best_mp4_and_a_title(self) -> None:
        opener = FakeOpener({
            "https://api.fxtwitter.com/i/status/123": {"tweet": {
                "text": "watch this https://t.co/abc",
                "author": {"screen_name": "someone"},
                "media": {"videos": [{
                    "url": "https://video.twimg.com/x/720.mp4",
                    "formats": [
                        {"container": "m3u8", "url": "https://video.twimg.com/x/p.m3u8"},
                        {"container": "mp4", "bitrate": 288000, "url": "https://video.twimg.com/x/480.mp4"},
                        {"container": "mp4", "bitrate": 2176000, "url": "https://video.twimg.com/x/720.mp4"},
                    ],
                }]},
            }},
        })
        with patch("src.host_resolvers.build_opener", return_value=opener):
            title, media = twitter_media("https://x.com/someone/status/123")
        self.assertEqual(title, "someone - watch this")  # the t.co media link is not part of the name
        self.assertEqual(media, [("https://video.twimg.com/x/720.mp4", {"Referer": "https://x.com/"})])

    def test_photo_only_tweet_has_no_media(self) -> None:
        photo = {"tweet": {"text": "hi", "media": {"photos": [{"url": "p.jpg"}]}}}
        # Every mirror answers without videos, so all are consulted and none qualifies.
        opener = FakeOpener({f"https://{host}/i/status/123": photo
                             for host in ("api.fxtwitter.com", "api.fixupx.com", "api.twittpr.com")})
        with patch("src.host_resolvers.build_opener", return_value=opener):
            self.assertEqual(twitter_media("https://x.com/a/status/123"), ("", []))

    def test_a_mirror_without_video_falls_through_to_the_next(self) -> None:
        opener = FakeOpener({
            "https://api.fxtwitter.com/i/status/123": {"tweet": {"text": "photo", "media": {"photos": [{}]}}},
            "https://api.fixupx.com/i/status/123": {"text": "vid", "author": {"screen_name": "a"},
                                                    "media": {"videos": [{"url": "https://v/x.mp4"}]}},
        })
        with patch("src.host_resolvers.build_opener", return_value=opener):
            self.assertEqual(twitter_media("https://twitter.com/a/status/123")[1],
                             [("https://v/x.mp4", {"Referer": "https://x.com/"})])

    def test_only_status_links_on_x_or_twitter_count(self) -> None:
        for url in ("https://x.com/a/status/123", "https://mobile.twitter.com/a/statuses/123"):
            self.assertTrue(is_twitter_status(url), url)
        for url in ("https://x.com/a", "https://twitter.com/", "https://netflix.com/status/123"):
            self.assertFalse(is_twitter_status(url), url)


class LeecherModeTests(unittest.TestCase):
    def test_locker_goes_to_debrid_then_the_user_never_to_sniffing(self) -> None:
        from src.download_core import download_from_page

        class FakeYdl:
            def __init__(self, _options):
                self.cookiejar = YoutubeDLCookieJar()
                self.params = {"outtmpl": {"default": "out/%(title)s.%(ext)s"}, "http_headers": {}}

            def __enter__(self):
                return self

            def __exit__(self, *_exc):
                return False

        with TemporaryDirectory() as tmp:
            saved = Path(tmp) / "book.pdf"
            saved.write_bytes(b"%PDF")
            with patch("yt_dlp.YoutubeDL", FakeYdl), patch("src.download_core.resolve_link", return_value=[]) as debrid,                     patch("src.download_core._fetch_page", side_effect=AssertionError("sniffed a locker")),                     patch("src.download_core.leech_in_browser", return_value=saved) as browser:
                info = download_from_page("https://ddownload.com/abc/book.pdf", {"outtmpl": "out/%(title)s.%(ext)s"})
        debrid.assert_called_once_with("https://ddownload.com/abc/book.pdf", proxy=None, debrid=True)
        browser.assert_called_once_with("https://ddownload.com/abc/book.pdf", Path("out"), proxy=None)
        self.assertEqual((info["title"], info["ext"], info["filesize"]), ("book", "pdf", 4))

    @unittest.skipUnless(importlib.util.find_spec("playwright"), "playwright not installed")
    def test_browser_saves_the_file_the_page_hands_over_and_skips_ad_installers(self) -> None:
        from src import browser_sniff

        files = {"/setup.exe": b"MZ adware", "/book.pdf": b"%PDF-1.7 the real file"}

        class Locker(BaseHTTPRequestHandler):
            def do_GET(self):
                if self.path in files:
                    body = files[self.path]
                    self.send_response(200)
                    self.send_header("Content-Type", "application/octet-stream")
                    self.send_header("Content-Disposition", f"attachment; filename={self.path[1:]}")
                else:  # the "free download" page: an ad pushes an installer, then the real file arrives
                    body = (b"<a id=ad href=/setup.exe download>ad</a><a id=f href=/book.pdf download>go</a>"
                            b"<script>ad.click(); setTimeout(() => f.click(), 800)</script>")
                    self.send_response(200)
                    self.send_header("Content-Type", "text/html")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *_args):
                pass

        server = ThreadingHTTPServer(("127.0.0.1", 0), Locker)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            with TemporaryDirectory() as tmp, patch.object(browser_sniff, "LEECH_PROFILE", Path(tmp) / "profile"):
                path = browser_sniff.leech_in_browser(f"http://127.0.0.1:{server.server_port}/file/abc", Path(tmp) / "dl", headless=True, timeout=30)
                self.assertEqual(path.name, "book.pdf")
                self.assertEqual(path.read_bytes(), files["/book.pdf"])
                self.assertEqual([f.name for f in (Path(tmp) / "dl").iterdir()], ["book.pdf"])
        finally:
            server.shutdown()


if __name__ == "__main__":
    unittest.main()

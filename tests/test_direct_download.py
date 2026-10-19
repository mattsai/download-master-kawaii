import threading
import unittest
from io import BytesIO
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from urllib.request import Request

from src.direct_download import (
    CappedMediaError,
    DirectMediaError,
    MediaProbe,
    derive_media_filename,
    describe_limit,
    download_direct_media,
    looks_like_media_url,
    probe_media,
    sanitize_filename,
)

PAYLOAD = bytes(range(256)) * 400  # 102400 bytes


class _Handler(BaseHTTPRequestHandler):
    """Media server with the two server behaviours that break naive clients.

    ``cap`` mirrors a signed response limit: bytes past it are never served and
    a range that starts past it comes back empty. ``per_request`` mirrors a
    server that only sends so much per request but will serve any offset.
    """

    protocol_version = "HTTP/1.1"

    def log_message(self, *args) -> None:  # keep the test output clean
        pass

    def _payload(self) -> bytes:
        return self.server.payload  # type: ignore[attr-defined]

    def _serve(self, body_wanted: bool) -> None:
        server = self.server
        payload = self._payload()
        per_request = server.per_request  # type: ignore[attr-defined]
        cap = server.cap  # type: ignore[attr-defined]
        drop_first = server.drop_first  # type: ignore[attr-defined]
        refuse_with = server.refuse_with  # type: ignore[attr-defined]

        if refuse_with:
            self.send_response(refuse_with)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return

        header = self.headers.get("Range", "")
        if header.startswith("bytes="):
            raw = header[6:].split("-")
            start = int(raw[0]) if raw[0] else 0
            end = int(raw[1]) if len(raw) > 1 and raw[1] else len(payload) - 1
        else:
            start, end = 0, len(payload) - 1

        if drop_first and not header:
            drop_first = False
            server.drop_first = False  # type: ignore[attr-defined]
            self.send_response(200)
            self.send_header("Content-Length", str(len(payload)))
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Type", self.server.content_type)  # type: ignore[attr-defined]
            self.end_headers()
            if body_wanted:
                # Hang up mid-body: a network failure, not a server limit.
                self.wfile.write(payload[: len(payload) // 3])
                self.wfile.flush()
                self.close_connection = True
            return

        limit = min(end, len(payload) - 1)
        if cap is not None:
            limit = min(limit, cap - 1)
        if per_request:
            limit = min(limit, start + per_request - 1)
        if limit < start:
            # Served nothing: the server is at its limit for this offset.
            self.send_response(206)
            self.send_header("Content-Range", f"bytes {start}-{min(end, len(payload) - 1)}/{len(payload)}")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return

        chunk = payload[start : limit + 1]
        self.send_response(206)
        self.send_header("Content-Type", self.server.content_type)  # type: ignore[attr-defined]
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Range", f"bytes {start}-{limit}/{len(payload)}")
        self.send_header("Content-Length", str(len(chunk)))
        self.end_headers()
        if body_wanted:
            self.wfile.write(chunk)

    def do_HEAD(self) -> None:
        self._serve(body_wanted=False)

    def do_GET(self) -> None:
        self._serve(body_wanted=True)


class _MediaServer:
    def __init__(
        self,
        *,
        cap: int | None = None,
        per_request: int | None = None,
        drop_first: bool = False,
        refuse_with: int | None = None,
        content_type: str = "video/mp4",
    ) -> None:
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        self.server.payload = PAYLOAD  # type: ignore[attr-defined]
        self.server.cap = cap  # type: ignore[attr-defined]
        self.server.per_request = per_request  # type: ignore[attr-defined]
        self.server.drop_first = drop_first  # type: ignore[attr-defined]
        self.server.refuse_with = refuse_with  # type: ignore[attr-defined]
        self.server.content_type = content_type  # type: ignore[attr-defined]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def url(self, name: str = "clip.mp4") -> str:
        host, port = self.server.server_address[:2]
        return f"http://{host}:{port}/{name}"

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()


class UrlShapeTests(unittest.TestCase):
    def test_media_extension_is_recognised(self) -> None:
        self.assertTrue(looks_like_media_url("https://cdn.example.com/a/b/clip.mp4?sig=1"))
        self.assertTrue(looks_like_media_url("https://cdn.example.com/a/clip.MP4"))
        self.assertTrue(looks_like_media_url("https://cdn.example.com/audio/name.m4a?x=1"))

    def test_manifests_and_pages_are_left_to_ytdlp(self) -> None:
        self.assertFalse(looks_like_media_url("https://cdn.example.com/index.m3u8"))
        self.assertFalse(looks_like_media_url("https://www.youtube.com/watch?v=abc"))
        self.assertFalse(looks_like_media_url("https://str-10.filestore.app/72ea/40b/stream"))
        self.assertFalse(looks_like_media_url("not a url"))

    def test_filename_prefers_the_explicit_name_parameter(self) -> None:
        url = "https://str-10.filestore.app/x/resolution_360p.mp4?filename=mi80-2805.mp4&temp_url_sig=abc"
        self.assertEqual(derive_media_filename(url), "mi80-2805.mp4")

    def test_filename_falls_back_to_path_then_host_and_hash(self) -> None:
        self.assertEqual(derive_media_filename("https://cdn.example.com/dir/holiday_clip.mp4"), "holiday_clip.mp4")
        self.assertEqual(derive_media_filename("https://cdn.example.com/stream?id=9"), "stream")
        self.assertEqual(derive_media_filename("https://cdn.example.com/?file=holiday.mp4"), "holiday.mp4")
        fallback = derive_media_filename("https://cdn.example.com/?id=9")
        self.assertTrue(fallback.startswith("cdn.example.com_"), fallback)
        self.assertEqual(len(fallback.split("_")[-1]), 10)

    def test_filename_is_sanitised_and_byte_capped(self) -> None:
        name = derive_media_filename("https://cdn.example.com/a/%3Cbad%3Ename%3A%22x%22.mp4")
        self.assertNotIn("<", name)
        self.assertNotIn(":", name)
        self.assertTrue(len(sanitize_filename("a" * 400 + ".mp4").encode("utf-8")) <= 150)
        long_name = derive_media_filename("https://cdn.example.com/" + "z" * 400 + ".mp4")
        self.assertLessEqual(len(long_name.encode("utf-8")), 150)


class DownloadTests(unittest.TestCase):
    def _run(self, server: _MediaServer, dest: Path, **kwargs):
        return download_direct_media(server.url(), dest, **kwargs)

    def test_full_download_writes_the_whole_file(self) -> None:
        server = _MediaServer()
        self.addCleanup(server.close)
        with TemporaryDirectory() as tmp:
            result = self._run(server, Path(tmp))
            self.assertEqual(result.downloaded, len(PAYLOAD))
            self.assertFalse(result.truncated)
            self.assertEqual(result.total_size, len(PAYLOAD))
            self.assertEqual(result.path.read_bytes(), PAYLOAD)
            self.assertEqual(result.path.suffix, ".mp4")
            self.assertFalse(list(Path(tmp).glob("*.part")))

    def test_per_request_cap_is_chunked_until_the_file_is_complete(self) -> None:
        server = _MediaServer(per_request=9000)
        self.addCleanup(server.close)
        seen: list[tuple[int, int | None]] = []
        with TemporaryDirectory() as tmp:
            result = self._run(server, Path(tmp), progress_hook=lambda d, t: seen.append((d, t)))
            self.assertFalse(result.truncated)
            self.assertEqual(result.path.read_bytes(), PAYLOAD)
        self.assertGreater(len(seen), 5, "a capped server must be fetched in several ranges")
        self.assertEqual(seen[-1][0], len(PAYLOAD))

    def test_signed_link_limit_keeps_the_prefix_and_reports_it(self) -> None:
        cap = 40_000
        server = _MediaServer(cap=cap)
        self.addCleanup(server.close)
        with TemporaryDirectory() as tmp:
            result = self._run(server, Path(tmp))
            self.assertTrue(result.truncated)
            self.assertEqual(result.downloaded, cap)
            self.assertEqual(result.cap_offset, cap)
            self.assertEqual(result.total_size, len(PAYLOAD))
            self.assertEqual(result.path.read_bytes(), PAYLOAD[:cap])
            self.assertTrue(result.path.exists())
            self.assertFalse(list(Path(tmp).glob("*.part")))
        message = describe_limit(result)
        self.assertIn("limited link", message)
        self.assertIn(result.path.name, message)

    def test_one_shot_link_cut_stays_part_and_a_new_link_resumes_it(self) -> None:
        # katfile: a cut one-shot link is spent. No "limited link" file: the .part stays,
        # and the next link (blind start, no probe) resumes it from where it stopped.
        cut = _MediaServer(cap=40_000)
        self.addCleanup(cut.close)
        fresh = _MediaServer()
        self.addCleanup(fresh.close)
        with TemporaryDirectory() as tmp:
            dest = Path(tmp)
            blind = MediaProbe(cut.url(), None, False, "", "clip.mp4")
            with self.assertRaises(DirectMediaError):
                download_direct_media(cut.url(), dest, probe=blind, keep_partial=False)
            self.assertEqual((dest / "clip.mp4.part").stat().st_size, 40_000)
            self.assertFalse((dest / "clip.mp4").exists())
            result = download_direct_media(fresh.url(), dest, probe=MediaProbe(fresh.url(), None, False, "", "clip.mp4"), keep_partial=False)
            self.assertEqual(result.resumed_from, 40_000)
            self.assertEqual(result.path.read_bytes(), PAYLOAD)

    def test_link_that_serves_nothing_raises_a_capped_error(self) -> None:
        server = _MediaServer(cap=0)
        self.addCleanup(server.close)
        with TemporaryDirectory() as tmp:
            with self.assertRaises(CappedMediaError) as caught:
                self._run(server, Path(tmp))
        message = str(caught.exception)
        self.assertIn("caps the response at zero", message)
        self.assertIn("copy a fresh link", message)

    def test_connection_cut_mid_body_resumes_instead_of_failing(self) -> None:
        server = _MediaServer(drop_first=True)
        self.addCleanup(server.close)
        with TemporaryDirectory() as tmp:
            result = self._run(server, Path(tmp))
            self.assertFalse(result.truncated)
            self.assertEqual(result.path.read_bytes(), PAYLOAD)
            self.assertEqual(result.resumed_from, 0)

    def test_existing_part_file_is_resumed(self) -> None:
        server = _MediaServer()
        self.addCleanup(server.close)
        with TemporaryDirectory() as tmp:
            dest = Path(tmp)
            probe = probe_media(server.url())
            part = dest / f"{probe.suggested_name}.part"
            part.write_bytes(PAYLOAD[:5000])
            result = self._run(server, dest)
            self.assertEqual(result.resumed_from, 5000)
            self.assertEqual(result.path.read_bytes(), PAYLOAD)

    def test_existing_file_does_not_get_overwritten(self) -> None:
        server = _MediaServer()
        self.addCleanup(server.close)
        with TemporaryDirectory() as tmp:
            first = self._run(server, Path(tmp))
            first.path.write_bytes(b"mine")
            second = self._run(server, Path(tmp))
            self.assertNotEqual(first.path, second.path)
            self.assertEqual(first.path.read_bytes(), b"mine")
            self.assertEqual(second.path.read_bytes(), PAYLOAD)

    def test_name_is_taken_from_content_disposition(self) -> None:
        server = _MediaServer()
        self.addCleanup(server.close)
        with TemporaryDirectory() as tmp:
            result = self._run(server, Path(tmp), filename="named clip.mp4")
            self.assertEqual(result.path.name, "named clip.mp4")

    def test_probe_reports_size_and_range_support(self) -> None:
        server = _MediaServer()
        self.addCleanup(server.close)
        probe = probe_media(server.url("x.mp4"))
        self.assertEqual(probe.total_size, len(PAYLOAD))
        self.assertTrue(probe.accepts_ranges)
        self.assertEqual(probe.content_type, "video/mp4")
        self.assertEqual(probe.suggested_name, "x.mp4")

    def test_unreachable_host_raises_direct_media_error(self) -> None:
        # Reserved TEST-NET-1 address: never routable, so the probe must fail.
        with TemporaryDirectory() as tmp:
            with self.assertRaises(DirectMediaError):
                download_direct_media("http://192.0.2.1/clip.mp4", Path(tmp), timeout=1.0)

    def test_expired_link_reports_why_instead_of_a_bare_status_code(self) -> None:
        server = _MediaServer(refuse_with=401)
        self.addCleanup(server.close)
        with TemporaryDirectory() as tmp:
            with self.assertRaises(DirectMediaError) as caught:
                self._run(server, Path(tmp))
        message = str(caught.exception)
        self.assertIn("401", message)
        self.assertIn("expire", message)
        self.assertIn("cookies from browser", message)

    def test_html_page_instead_of_the_file_is_a_failure_not_a_saved_mp4(self) -> None:
        # Hotlink/error pages come back 200: saving them as .mp4 would stop the
        # sniffer trying its next candidate.
        server = _MediaServer(content_type="text/html; charset=utf-8")
        self.addCleanup(server.close)
        with TemporaryDirectory() as tmp:
            with self.assertRaises(DirectMediaError):
                self._run(server, Path(tmp))
            self.assertEqual(list(Path(tmp).iterdir()), [])


class SocksProxyTests(unittest.TestCase):
    def test_socks_proxy_uses_remote_dns_for_onion_hosts(self) -> None:
        from src.direct_download import _build_opener

        class Response:
            status_code = 200
            reason = "OK"
            headers = {"Content-Type": "video/mp4"}
            raw = BytesIO(b"media")

            def close(self):
                pass

        class Session:
            trust_env = True

            def __init__(self):
                self.options = None

            def request(self, *args, **kwargs):
                self.options = (args, kwargs)
                return Response()

            def close(self):
                pass

        session = Session()
        with patch("requests.Session", return_value=session):
            with _build_opener("socks5h://127.0.0.1:9050").open(
                Request("http://example.onion/file.mp4"), timeout=5
            ) as response:
                self.assertEqual(response.read(), b"media")
        self.assertEqual(session.options[1]["proxies"]["http"], "socks5h://127.0.0.1:9050")
        self.assertFalse(session.trust_env)


if __name__ == "__main__":
    unittest.main()

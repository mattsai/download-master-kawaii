import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from yt_dlp.cookies import YoutubeDLCookieJar

from src.host_resolvers import KatfileAccessError, PROXY_KEY
from src.download_core import (
    _rank_candidates,
    MAX_HISTORY,
    build_download_attempts,
    build_yt_dlp_options,
    download_from_page,
    download_twitter_status,
    extract_url,
    extract_urls,
    get_available_formats,
    get_visible_formats,
    guess_platform,
    is_valid_url,
    is_unextractable,
    load_history,
    normalize_url,
    publish_result_succeeded,
    resolve_format_selector,
    should_try_next_attempt,
    sniff_media,
    vault_item_succeeded,
)


class DownloadCoreTests(unittest.TestCase):
    def test_available_formats_without_ffmpeg_keeps_direct_audio_but_excludes_mp3(self) -> None:
        self.assertEqual(
            get_available_formats(ffmpeg_available=False),
            ("Best", "Video <= 480p", "Video <= 360p", "Audio only", "Video <= 720p"),
        )

    def test_visible_formats_without_ffmpeg_hide_internal_720p_and_mp3(self) -> None:
        self.assertEqual(get_visible_formats(ffmpeg_available=False), ("Best", "Video <= 480p", "Video <= 360p"))

    def test_visible_formats_with_ffmpeg_hide_internal_720p_but_keep_mp3(self) -> None:
        self.assertEqual(get_visible_formats(ffmpeg_available=True), ("Best", "Video <= 480p", "Video <= 360p"))

    def test_best_selector_without_ffmpeg_uses_direct_download(self) -> None:
        selector = resolve_format_selector("Best", ffmpeg_available=False)
        self.assertEqual(selector, "b[ext=mp4]/best[ext=mp4]/b/best")
        self.assertNotIn("+ba", selector)

    def test_best_selector_with_ffmpeg_uses_mergeable_streams(self) -> None:
        selector = resolve_format_selector("Best", ffmpeg_available=True)
        self.assertIn("+ba", selector)

    def test_tiktok_best_selector_avoids_watermarked_download_formats(self) -> None:
        selector = resolve_format_selector("Best", ffmpeg_available=True, platform="TikTok")
        self.assertIn("[format_id!^=download]", selector)

    def test_tiktok_direct_selector_avoids_watermarked_download_formats(self) -> None:
        selector = resolve_format_selector("Best", ffmpeg_available=False, platform="TikTok")
        self.assertIn("[format_id!^=download]", selector)

    def test_mp3_requires_ffmpeg(self) -> None:
        with TemporaryDirectory() as temp_dir:
            with self.assertRaisesRegex(RuntimeError, "FFmpeg is required"):
                build_yt_dlp_options(
                    download_dir=Path(temp_dir),
                    selected_format="Audio only (.mp3)",
                    ffmpeg_location=None,
                )

    def test_audio_only_without_ffmpeg_uses_direct_audio_download(self) -> None:
        with TemporaryDirectory() as temp_dir:
            options = build_yt_dlp_options(
                download_dir=Path(temp_dir),
                selected_format="Audio only",
                ffmpeg_location=None,
            )
        self.assertEqual(options["format"], "bestaudio[ext=m4a]/bestaudio[acodec^=mp4a]/bestaudio/best")
        self.assertNotIn("postprocessors", options)
        self.assertNotIn("merge_output_format", options)

    def test_best_without_ffmpeg_does_not_request_merge_output_format(self) -> None:
        with TemporaryDirectory() as temp_dir:
            options = build_yt_dlp_options(
                download_dir=Path(temp_dir),
                selected_format="Best",
                ffmpeg_location=None,
            )
        self.assertEqual(options["format"], "b[ext=mp4]/best[ext=mp4]/b/best")
        self.assertNotIn("merge_output_format", options)

    def test_publish_result_requires_success_signal(self) -> None:
        self.assertTrue(publish_result_succeeded({"ok": True, "uri": ""}))
        self.assertFalse(publish_result_succeeded({"ok": False, "uri": "content://media/item"}))
        self.assertFalse(publish_result_succeeded({"path": "/tmp/file.mp4", "uri": ""}))

    def test_vault_item_requires_real_file(self) -> None:
        with TemporaryDirectory() as temp_dir:
            stored_path = Path(temp_dir) / "item.dvlt"
            stored_path.write_bytes(b"blob")
            self.assertTrue(vault_item_succeeded({"path": str(stored_path)}))
            self.assertFalse(vault_item_succeeded({"path": str(stored_path.parent / 'missing.dvlt')}))

    def test_best_with_ffmpeg_requests_merge_output_format(self) -> None:
        with TemporaryDirectory() as temp_dir:
            options = build_yt_dlp_options(
                download_dir=Path(temp_dir),
                selected_format="Best",
                platform="TikTok",
                ffmpeg_location=Path("/tmp"),
            )
        self.assertEqual(options["merge_output_format"], "mp4")
        self.assertIn("[format_id!^=download]", options["format"])

    def test_best_with_ffmpeg_can_skip_mp4_merge_for_progressive_fallback(self) -> None:
        with TemporaryDirectory() as temp_dir:
            options = build_yt_dlp_options(
                download_dir=Path(temp_dir),
                selected_format="Best",
                format_selector_override="b[ext=mp4]/best[ext=mp4]/b/best",
                ffmpeg_location=Path("/tmp"),
                prefer_mp4_merge=False,
            )
        self.assertEqual(options["format"], "b[ext=mp4]/best[ext=mp4]/b/best")
        self.assertNotIn("merge_output_format", options)

    def test_best_attempts_with_ffmpeg_include_progressive_and_720p_fallbacks(self) -> None:
        attempts = build_download_attempts("Best", ffmpeg_available=True, platform="YouTube")
        self.assertEqual(len(attempts), 5)
        self.assertFalse(attempts[0]["is_fallback"])
        self.assertTrue(attempts[0]["prefer_mp4_merge"])
        self.assertEqual(attempts[1]["format_selector_override"], "b[ext=mp4]/best[ext=mp4]/b/best")
        self.assertFalse(attempts[1]["prefer_mp4_merge"])
        self.assertEqual(
            attempts[2]["format_selector_override"],
            "b[height<=720][ext=mp4]/best[height<=720][ext=mp4]/b[height<=720]/best[height<=720]/b/best",
        )
        self.assertEqual(attempts[2]["selected_format"], "Video <= 720p")
        self.assertEqual(attempts[3]["selected_format"], "Video <= 480p")
        self.assertEqual(attempts[4]["selected_format"], "Video <= 360p")

    def test_best_attempts_without_ffmpeg_fall_back_to_720p(self) -> None:
        attempts = build_download_attempts("Best", ffmpeg_available=False)
        self.assertEqual(len(attempts), 4)
        self.assertEqual(attempts[0]["format_selector_override"], "b[ext=mp4]/best[ext=mp4]/b/best")
        self.assertEqual(
            attempts[1]["format_selector_override"],
            "b[height<=720][ext=mp4]/best[height<=720][ext=mp4]/b[height<=720]/best[height<=720]/b/best",
        )
        self.assertTrue(attempts[1]["is_fallback"])
        self.assertEqual(attempts[2]["selected_format"], "Video <= 480p")
        self.assertEqual(attempts[3]["selected_format"], "Video <= 360p")

    def test_480_attempts_fall_back_to_360(self) -> None:
        attempts = build_download_attempts("Video <= 480p", ffmpeg_available=True)
        self.assertEqual(len(attempts), 3)
        self.assertEqual(attempts[0]["selected_format"], "Video <= 480p")
        self.assertEqual(attempts[1]["selected_format"], "Video <= 480p")
        self.assertEqual(attempts[2]["selected_format"], "Video <= 360p")
        self.assertTrue(attempts[2]["is_fallback"])

    def test_mp3_attempts_fall_back_to_plain_audio(self) -> None:
        attempts = build_download_attempts("Audio only (.mp3)", ffmpeg_available=True)
        self.assertEqual(len(attempts), 2)
        self.assertEqual(attempts[0]["selected_format"], "Audio only (.mp3)")
        self.assertEqual(attempts[1]["selected_format"], "Audio only")
        self.assertTrue(attempts[1]["is_fallback"])
        self.assertFalse(attempts[1]["prefer_mp4_merge"])

    def test_normalize_url_rejects_non_video_tiktok_urls(self) -> None:
        with self.assertRaisesRegex(ValueError, "TikTok link must be the video link"):
            normalize_url("https://www.tiktok.com/@user")

    def test_normalize_url_accepts_every_tiktok_video_shape(self) -> None:
        for url in (
            "https://www.tiktok.com/@scout2015/video/6718335390845095173",
            "https://www.tiktok.com/@user/photo/7300000000000000000",
            "https://m.tiktok.com/v/6718335390845095173.html",
            "https://www.tiktok.com/embed/v2/6718335390845095173",
        ):
            self.assertEqual(normalize_url(url), url)
        for url in ("https://www.tiktok.com/", "https://www.tiktok.com/@user/"):
            with self.assertRaises(ValueError):
                normalize_url(url)

    def test_extract_url_pulls_link_out_of_share_text(self) -> None:
        self.assertEqual(
            extract_url("Mira este video https://vm.tiktok.com/ZMabc/. #fyp"),
            "https://vm.tiktok.com/ZMabc/",
        )
        self.assertEqual(extract_url("(https://www.instagram.com/reel/Chunk8-jurw/?igsh=x)"), "https://www.instagram.com/reel/Chunk8-jurw/?igsh=x")
        self.assertEqual(extract_url("no link here"), "")

    def test_extract_urls_splits_batch_on_one_to_three_spaces(self) -> None:
        a, b, c = "https://x.com/a/status/1", "https://youtu.be/b", "https://tiktok.com/@u/video/3"
        self.assertEqual(extract_urls(f"{a} {b}  {c}"), [a, b, c])
        self.assertEqual(extract_urls(f"{a}   {b}\n{c}"), [a, b, c])
        self.assertEqual(extract_urls(f"  {a}  "), [a])

    def test_extract_urls_splits_glued_and_comma_joined_links_but_not_inside_one(self) -> None:
        a, b = "https://gofile.io/d/wU6QycmL", "https://gofile.io/d/3uwPPk05"
        for joined in (f"{a}{b}", f"{a},{b}", f"{a}；{b}", f"{a}, {b}", f"{a}|{b}"):
            self.assertEqual(extract_urls(joined), [a, b], joined)
        for whole in ("https://cdn.test/w_100,h_100/x.jpg", "https://r.test/go?url=https://b.test/v"):
            self.assertEqual(extract_urls(whole), [whole])

    def test_extract_urls_strips_share_text_and_trailing_punctuation(self) -> None:
        a = "https://vm.tiktok.com/x/"
        self.assertEqual(extract_urls(f"Mira esto {a} #fyp"), [a])
        self.assertEqual(extract_urls("(https://a.test/v), https://b.test/w."), ["https://a.test/v", "https://b.test/w"])
        self.assertEqual(extract_urls("no link here"), [])

    def test_sniff_media_ranks_full_mp4_over_og_video(self) -> None:
        page = (
            '<meta property="og:title" content="Clip &quot;uno&quot;">'
            '<meta property="og:video" content="https://cdn.x/dash_video_only.mp4">'
            r'"video_versions":[{"type":101,"url":"https:\/\/cdn.x\/full.mp4?a=1\u0026b=2"}]'
            '<video src="/local.webm"></video><img src="https://cdn.x/thumb.jpg">'
        )
        title, urls = sniff_media(page, "https://site.test/p/1")
        self.assertEqual(title, 'Clip "uno"')
        self.assertEqual(urls, ["https://cdn.x/full.mp4?a=1&b=2", "https://cdn.x/dash_video_only.mp4", "https://site.test/local.webm"])
        self.assertEqual(sniff_media("<html>nothing</html>"), ("", []))

    def test_sniff_media_skips_widget_iframes_that_are_never_the_player(self) -> None:
        page = (
            '<iframe src="https://www.google.com/recaptcha/api2/anchor?k=1"></iframe>'
            '<iframe src="https://site.disqus.com/embed/comments/"></iframe>'
            '<iframe src="https://www.facebook.com/plugins/like.php?href=x"></iframe>'
            '<iframe src="https://challenge.magnific.com/security/magnific/challenge.html"></iframe>'
            '<iframe src="https://luluvdo.com/e/abc"></iframe>'
        )
        self.assertEqual(sniff_media(page, "https://site.test/p/1")[1], ["https://luluvdo.com/e/abc"])

    def test_sniff_media_unpacks_packed_jwplayer_sources(self) -> None:
        # luluvdo/filelions-style embed: the m3u8 only exists inside p,a,c,k,e,d.
        page = (
            "<script>eval(function(p,a,c,k,e,d){while(c--)if(k[c])p=p.replace(new RegExp('\\\\b'+c.toString(a)+'\\\\b','g'),k[c]);return p}"
            "('2(\"3\").4({5:[{0:\"1\"}]});',36,6,'file|https://cdn.x/hls/master.m3u8?t=9|jwplayer|vplayer|setup|sources'.split('|')))</script>"
        )
        self.assertEqual(sniff_media(page)[1], ["https://cdn.x/hls/master.m3u8?t=9"])

    def test_sniff_media_rebuilds_packed_url_split_across_dictionary_entries(self) -> None:
        # The real luluvdo payload is not readable as text: no "http" and no
        # ".m3u8" appear until p,a,c,k,e,d is decoded. The dict also ends in an
        # empty slot, so a naive "empty means remove" decoder eats "?t=".
        page = (
            "<script>eval(function(p,a,c,k,e,d){while(c--)if(k[c])p=p.replace(new RegExp('\\\\b'+c.toString(a)+'\\\\b','g'),k[c]);return p}"
            "('0.1({2:\"3://4.5/6/7.8?9=a\",b:\"c\"})',36,14,"
            "'Hls|push|src|https|cdn|x|hls|master|m3u8|t|TOK|label|720p|'.split('|'))</script>"
        )
        self.assertNotIn("http://", page)
        self.assertNotIn(".m3u8", page)
        self.assertEqual(sniff_media(page)[1], ["https://cdn.x/hls/master.m3u8?t=TOK"])

    def test_normalize_url_accepts_tiktok_short_share_link(self) -> None:
        self.assertEqual(
            normalize_url("https://vm.tiktok.com/ZMabcd123/"),
            "https://vm.tiktok.com/ZMabcd123/",
        )

    def test_normalize_url_accepts_tiktok_t_share_path(self) -> None:
        self.assertEqual(
            normalize_url("https://www.tiktok.com/t/ZMabcd123/"),
            "https://www.tiktok.com/t/ZMabcd123/",
        )

    def test_normalize_url_accepts_instagram_post(self) -> None:
        self.assertEqual(
            normalize_url("https://www.instagram.com/p/BQ0eAlwhDrw/"),
            "https://www.instagram.com/p/BQ0eAlwhDrw/",
        )

    def test_normalize_url_accepts_instagram_reel(self) -> None:
        self.assertEqual(
            normalize_url("https://www.instagram.com/reel/Chunk8-jurw/"),
            "https://www.instagram.com/reel/Chunk8-jurw/",
        )

    def test_normalize_url_accepts_instagram_reels_path(self) -> None:
        self.assertEqual(
            normalize_url("https://www.instagram.com/reels/Cop84x6u7CP/"),
            "https://www.instagram.com/reels/Cop84x6u7CP/",
        )

    def test_normalize_url_accepts_instagram_story(self) -> None:
        self.assertEqual(
            normalize_url("https://www.instagram.com/stories/fruits_zipper/3570766765028588805/"),
            "https://www.instagram.com/stories/fruits_zipper/3570766765028588805/",
        )

    def test_normalize_url_accepts_facebook_reel(self) -> None:
        self.assertEqual(
            normalize_url("https://www.facebook.com/reel/1195289147628387"),
            "https://www.facebook.com/reel/1195289147628387",
        )

    def test_normalize_url_accepts_facebook_story(self) -> None:
        self.assertEqual(
            normalize_url("https://m.facebook.com/story.php?story_fbid=1035862816472149&id=116132035111903"),
            "https://m.facebook.com/story.php?story_fbid=1035862816472149&id=116132035111903",
        )

    def test_normalize_url_accepts_facebook_post_with_video(self) -> None:
        self.assertEqual(
            normalize_url("https://www.facebook.com/maxlayn/posts/10153807558977570"),
            "https://www.facebook.com/maxlayn/posts/10153807558977570",
        )

    def test_normalize_url_accepts_fb_watch_short_link(self) -> None:
        self.assertEqual(
            normalize_url("https://fb.watch/abc123XYZ/"),
            "https://fb.watch/abc123XYZ/",
        )

    def test_outtmpl_caps_title_bytes_for_android_filename_limit(self) -> None:
        options = build_yt_dlp_options(download_dir=Path("."), selected_format="Best")
        self.assertIn("%(title).150B [%(id).40B].%(ext)s", options["outtmpl"])

    def test_outtmpl_caps_id_so_direct_media_urls_stay_under_path_limits(self) -> None:
        # For a direct file URL yt-dlp's id is the whole signed query string,
        # which pushed the download path past the 260-char Windows limit.
        options = build_yt_dlp_options(download_dir=Path("."), selected_format="Best")
        template = options["outtmpl"]
        self.assertIn("%(id).40B", template)
        self.assertNotIn("%(id)s", template)

    def test_known_title_names_the_file_when_yt_dlp_has_none(self) -> None:
        # Every bare HLS manifest is "playlist [playlist]" to yt-dlp, so a folder's
        # videos would skip each other as already downloaded.
        options = build_yt_dlp_options(download_dir=Path("dl"), selected_format="Best", title="まとめ\n(3) 100%")
        self.assertEqual(options["outtmpl"], str(Path("dl") / "まとめ (3) 100%% [%(id).40B].%(ext)s"))

    def test_cookies_from_browser_passed_as_tuple(self) -> None:
        plain = build_yt_dlp_options(download_dir=Path("."), selected_format="Best")
        self.assertNotIn("cookiesfrombrowser", plain)
        opts = build_yt_dlp_options(
            download_dir=Path("."), selected_format="Best", cookies_from_browser="chrome"
        )
        self.assertEqual(opts["cookiesfrombrowser"], ("chrome",))
        profiled = build_yt_dlp_options(
            download_dir=Path("."), selected_format="Best", cookies_from_browser="chrome:Profile 1"
        )
        self.assertEqual(profiled["cookiesfrombrowser"], ("chrome", "Profile 1"))

    def test_load_history_keeps_newest_entries(self) -> None:
        with TemporaryDirectory() as tmp:
            history_file = Path(tmp) / "history.json"
            history_file.write_text(json.dumps([{"title": str(i)} for i in range(MAX_HISTORY + 20)]), encoding="utf-8")
            loaded = load_history(history_file)
            self.assertEqual(len(loaded), MAX_HISTORY)
            self.assertEqual(loaded[-1]["title"], str(MAX_HISTORY + 19))
            history_file.write_text("{}", encoding="utf-8")
            self.assertEqual(load_history(history_file), [])

    def test_fallback_attempts_stop_on_errors_a_new_format_cannot_fix(self) -> None:
        final = (
            "ERROR: Unsupported URL: https://www.tiktok.com/?_r=1",
            "ERROR: [Instagram] x: Requested content is not available, rate-limit reached or login required.",
            "ERROR: [facebook] 1: Cannot parse data; please report this issue",
            "ERROR: This video is private",
        )
        for message in final:
            self.assertFalse(should_try_next_attempt(Exception(message)), message)
        retry = (
            "ERROR: [TikTok] 1: Requested format is not available. Use --list-formats",
            "ERROR: unable to download video data: HTTP Error 403: Forbidden",
            "ERROR: Postprocessing: Conversion failed!",
        )
        for message in retry:
            self.assertTrue(should_try_next_attempt(Exception(message)), message)

    def test_unextractable_urls_are_queued_but_real_failures_still_raise(self) -> None:
        # jav-noni.live and luluvdo have no extractor: queueing them is what lets
        # the download stage reach download_from_page at all.
        for message in (
            "ERROR: Unsupported URL: https://luluvdo.com/e/yc6f41smmtxf",
            "ERROR: [generic] Unsupported URL, unable to extract",
            # playmogo (DoodStream): Cloudflare blocks yt-dlp, _fetch_page impersonates past it.
            'ERROR: [generic] Got HTTP Error 403 caused by Cloudflare anti-bot challenge; try again with  --extractor-args "generic:impersonate"',
        ):
            self.assertTrue(is_unextractable(Exception(message)), message)
        # A 404 is a genuinely dead link and must not be silently queued.
        dead = "ERROR: [generic] jc-vol-910: Unable to download webpage: HTTP Error 404: Not Found"
        self.assertFalse(is_unextractable(Exception(dead)))
        self.assertFalse(is_unextractable(Exception("ERROR: This video is private")))

    def test_download_from_page_follows_embed_indirection(self) -> None:
        # jav-noni.live publishes no media, only a link to the real player page,
        # and luluvid adds one more hop. Both hops must be resolved.
        pages = {
            "https://site.test/post/1": (
                '<meta property="og:video" content="https://luluvid.com/e/abc">'
                '<iframe src="https://luluvid.com/e/abc" scrolling="no"></iframe>'
            ),
            "https://luluvid.com/e/abc": '<iframe src="https://luluvdo.com/e/abc"></iframe>',
            "https://luluvdo.com/e/abc": '<script>var s = {"file":"https://cdn.x/hls/master.m3u8"};</script>',
        }
        visited: list[str] = []

        def fake_fetch(_ydl, url):
            visited.append(url)
            return pages[url]

        class FakeYdl:
            def __init__(self, _options):
                self.cookiejar = YoutubeDLCookieJar()
                self.params = {"outtmpl": {"default": "out.%(ext)s"}}

            def __enter__(self):
                return self

            def __exit__(self, *_exc):
                return False

            def extract_info(self, url, download=False):
                if url.endswith(".m3u8"):  # m3u8 is not a bare file: stays on yt-dlp
                    return {"title": "clip", "filepath": "clip.mp4"}
                raise RuntimeError(f"ERROR: Unsupported URL: {url}")

        with patch("src.download_core._fetch_page", fake_fetch), patch("yt_dlp.YoutubeDL", FakeYdl):
            info = download_from_page("https://site.test/post/1", {"outtmpl": "out.%(ext)s"})

        self.assertEqual(info["filepath"], "clip.mp4")
        self.assertEqual(
            visited,
            ["https://site.test/post/1", "https://luluvid.com/e/abc", "https://luluvdo.com/e/abc"],
        )

    def test_download_from_page_takes_every_file_a_share_folder_resolved(self) -> None:
        # A debrid folder vouches for several files: all of
        # them are downloaded, not only the first one in the listing.
        saved: list[str] = []
        folders: list[Path] = []

        def fake_direct(media_url, proxy_value=None, headers=None, dest_dir=None, probe=None):
            saved.append(media_url)
            folders.append(dest_dir)
            return {"title": Path(media_url).stem, "ext": "mp4", "filepath": f"/dl/{Path(media_url).name}", "filesize": 10}

        class FakeYdl:
            def __init__(self, _options):
                self.cookiejar = YoutubeDLCookieJar()
                self.params = {"outtmpl": {"default": "out.%(ext)s"}}

            def __enter__(self):
                return self

            def __exit__(self, *_exc):
                return False

            def extract_info(self, url, download=False):
                raise RuntimeError(f"ERROR: Unsupported URL: {url}")

        resolved = [
            ("https://store1.gofile.io/download/web/1/a.mp4", {"Cookie": "accountToken=G"}),
            ("https://store1.gofile.io/download/web/2/b.mp4", {"Cookie": "accountToken=G"}),
        ]
        with patch("src.download_core.resolve_link", return_value=resolved), \
                patch("src.download_core._download_media_url_direct", side_effect=fake_direct), \
                patch("yt_dlp.YoutubeDL", FakeYdl):
            info = download_from_page("https://debrid.test/folder/Ab12", {"outtmpl": "out.%(ext)s"})

        self.assertEqual(saved, [media_url for media_url, _ in resolved])
        self.assertEqual(folders, [Path("Ab12"), Path("Ab12")])  # the folder gets its own subfolder
        self.assertEqual(info["filesize"], 20)
        self.assertEqual([d["filepath"] for d in info["requested_downloads"]], ["/dl/a.mp4", "/dl/b.mp4"])

    def test_katfile_failed_one_shot_link_stops_without_retrying_or_browser(self) -> None:
        tried: list[tuple[str, str | None]] = []

        def fake_direct(media_url, proxy_value=None, headers=None, dest_dir=None, probe=None):
            tried.append((media_url, proxy_value))
            return None

        class FakeYdl:
            def __init__(self, _options):
                self.cookiejar = YoutubeDLCookieJar()
                self.params = {"outtmpl": {"default": "out.%(ext)s"}}

            def __enter__(self):
                return self

            def __exit__(self, *_exc):
                return False

        with patch("src.download_core.resolve_link", return_value=[
                ("https://s1.katfile.biz:183/d/one/a.zip", {"Referer": "k", PROXY_KEY: "http://e1:x@127.0.0.1:9080"}),
        ]) as resolve, \
                patch("src.download_core._download_media_url_direct", side_effect=fake_direct), \
                patch("src.download_core._download_with_user") as browser, \
                patch("yt_dlp.YoutubeDL", FakeYdl):
            info = download_from_page("https://katfile.biz/abc123def456/a.zip", {"outtmpl": "out.%(ext)s"})

        self.assertIsNone(info)
        self.assertEqual(tried, [("https://s1.katfile.biz:183/d/one/a.zip", "http://e1:x@127.0.0.1:9080")])
        resolve.assert_called_once()
        browser.assert_not_called()

    def test_blank_proxy_goes_direct_for_normal_sites(self) -> None:
        # gofile timed out when every blank-proxy link was forced through one Tor circuit.
        from types import SimpleNamespace
        from src.app import DownloadApp

        app = object.__new__(DownloadApp)
        app.proxy_var = SimpleNamespace(get=lambda: "")
        with patch("src.app.ensure_tor") as tor:
            self.assertIsNone(app._proxy_for_url("https://gofile.io/d/yPfA0nap"))
        tor.assert_not_called()

    def test_katfile_rotates_exit_after_turnstile_failure(self) -> None:
        from types import SimpleNamespace
        from unittest.mock import Mock
        from src.app import DownloadApp

        app = object.__new__(DownloadApp)
        app.proxy_var = SimpleNamespace(get=lambda: "")
        app._build_yt_dlp_options = Mock(side_effect=lambda _entry: {})
        app._schedule_queue_update = Mock()
        downloaded = {"filepath": "completed.mp4"}
        with patch("src.app.ensure_tor"), patch("src.app.fresh_exit", return_value="http://e:x@127.0.0.1:9080"), \
                patch("src.app.download_from_page", side_effect=(KatfileAccessError("Turnstile not solved"), None, downloaded)) as download:
            self.assertEqual(app._download_katfile({"url": "https://katfile.biz/abc123def456/a.zip"}, "i"), downloaded)
        self.assertEqual(download.call_count, 3)

    def test_all_sample_katfile_links_are_recognized_without_network(self) -> None:
        from src.host_resolvers import is_katfile_url

        urls = [
            "https://katfile.biz/azchvy6rispc/[1gy5ib1u]15295223.mp4.html",
            "https://katfile.biz/q7htf2z8e7d8/[iv60h5i1]15268677.mp4.html",
            "https://katfile.online/orvlt16k156l/[yrfunt9s]lunch012_1080p.mp4",
            "https://katfile.online/6lruljso7t0l/[znejsm56]small_daoshe.zip",
            "https://katfile.online/sv5r6mo40tb0/[xiceikjs]15246844.mp4",
            "https://katfile.online/rda5tap40575/[js4lo4g0]2022-07-02_Untitled.mp4",
            "https://katfile.online/uez0dn87whvy/[pcjs2h2q]15265247.mp4",
            "https://katfile.online/0vz725ahtgn8/[d3e9c8jb]15240382.mp4",
            "https://katfile.online/3fvsj983mfrd/[2z1js5we]kir340.part1.zip",
            "https://katfile.online/x8aecv2ttzxo/[pjs3fk3o]dgg686.zip",
            "https://katfile.biz/34cehzhrmx1p/[htjsi9ep]ozo856.zip",
            "https://katfile.online/qawerurbkzjv/[olcudjsz]Digi-tents_s_2174.zip",
            "https://katfile.online/tyhdlupikcox/[i1eupkcn]jss.zip",
            "https://katfile.online/3c1l934td6cv/[55kpzi8l]luolijiancha.mp4",
            "https://katfile.online/7i7e7aewvbgi/[4pajovn5]JS_SP03.zip",
            "https://katfile.biz/ss9qeya2tr38/[6k6kue3i]js_river_1.mp4",
            "https://katfile.online/xn9xjszoz4yg/[9ekerzd8]15317606.mp4",
            "https://katfile.online/2ib3g4jsy2f9/[dsz116uz]15205610.mov",
            "https://katfile.online/oewvj79ttjsy/[3lacp72z]15298235.mp4",
            "https://katfile.online/5pdth2tbe3wy/[qrsm3ggw]JS_oshare3nin.mp4",
            "https://katfile.biz/jsx4m7qb3jjj/[v548bxav]15016881.zip",
            "https://katfile.biz/v9sxswkhhjs3/[aq7nlal2]hih445.zip",
            "https://katfile.biz/7hvxwijs3elt/[qmg2ndvr]cho638.zip",
            "https://katfile.online/c9sewjsa1kn0/[kzjqysk2]TO-3249.zip",
            "https://katfile.biz/9cm3ykv5ya1o/[rxeqjll6]TO-3255.zip",
            "https://katfile.biz/p6cufrj9fchb/[4p88wcu7]TO-10306.zip",
            "https://katfile.biz/m44gwjs2rjq6/[lp2m1tam]Digi-tents_s_16126.zip",
        ]
        for url in urls:
            with self.subTest(url=url):
                self.assertTrue(is_katfile_url(url))
                self.assertTrue(is_valid_url(url))
        self.assertEqual(extract_urls("\n".join(urls)), urls)

    def test_onion_media_is_downloaded_through_tor_automatically(self) -> None:
        from types import SimpleNamespace
        from src.app import DownloadApp

        app = object.__new__(DownloadApp)
        app.proxy_var = SimpleNamespace(get=lambda: "")
        onion_urls = [
            f"http://ws6akcwxskpaopmguj4cxaf4csjvo4nd577ptrn3qpppu3d37skmwzqd.onion/file/{digest}.mp4"
            for digest in (
                "d4884388a7e4ff79cb6e316d9f4067f21c85a48a5a76f7c0f9260f7cd3e628bb",
                "8dc45dfca724abb33f7e5615b54092d22e73cf4f6b87a935664a6f3792179d7b",
                "07a65698070a73f5e483b98394dce3a193781f7761accf8b277ab152db4b7dae",
                "16910ea8cc0377004f4d4cf6d65015a3e8e46e4041454460058712c502bfae7b",
            )
        ]
        with patch("src.app.ensure_tor_socks", return_value="socks5h://127.0.0.1:9050") as tor:
            for url in onion_urls:
                self.assertEqual(app._proxy_for_url(url), "socks5h://127.0.0.1:9050")
        self.assertEqual(tor.call_count, len(onion_urls))

    def test_katfile_wait_retries_on_fresh_tor_identity_before_scheduling_wait(self) -> None:
        from types import SimpleNamespace
        from unittest.mock import Mock
        from src.app import DownloadApp

        url = "https://katfile.biz/azchvy6rispc/[1gy5ib1u]15295223.mp4.html"
        app = object.__new__(DownloadApp)
        app.proxy_var = SimpleNamespace(get=lambda: "")
        app._build_yt_dlp_options = Mock(side_effect=lambda _entry: {"proxy": "http://127.0.0.1:9080"})
        app._schedule_queue_update = Mock()
        entry = {"url": url}
        downloaded = {"filepath": "completed.mp4"}
        wait = KatfileAccessError("Katfile free-download wait: 1 hour", retry_after=3600)

        with patch("src.app.ensure_tor") as tor, \
                patch("src.app.fresh_exit", side_effect=("http://one:x@127.0.0.1:9080", "http://two:x@127.0.0.1:9080")), \
                patch("src.app.download_from_page", side_effect=(wait, downloaded)) as download:
            result = app._download_katfile(entry, "item_1")

        self.assertEqual(result, downloaded)
        self.assertEqual(download.call_count, 2)
        self.assertEqual(download.call_args_list[0].args[1]["proxy"], "http://one:x@127.0.0.1:9080")
        self.assertEqual(download.call_args_list[1].args[1]["proxy"], "http://two:x@127.0.0.1:9080")
        tor.assert_called_once()

    def test_katfile_link_skips_expected_ytdlp_unsupported_probe(self) -> None:
        from unittest.mock import Mock, patch
        from src.app import DownloadApp

        url = "https://katfile.biz/q7htf2z8e7d8/[iv60h5i1]15268677.mp4.html"
        app = object.__new__(DownloadApp)
        app.after = lambda _delay, callback: callback()
        app._finalize_single_entry = Mock()

        with patch("src.app.yt_dlp.YoutubeDL", side_effect=AssertionError("Katfile metadata probe should be skipped")):
            DownloadApp._resolve_and_enqueue(app, url)

        app._finalize_single_entry.assert_called_once_with(url, None, "Katfile")

    def test_onion_media_is_queued_without_a_metadata_probe(self) -> None:
        from types import SimpleNamespace
        from unittest.mock import Mock, patch
        from src.app import DownloadApp

        url = "http://ws6akcwxskpaopmguj4cxaf4csjvo4nd577ptrn3qpppu3d37skmwzqd.onion/file/video.mp4"
        app = object.__new__(DownloadApp)
        app.after = lambda _delay, callback: callback()
        app._finalize_single_entry = Mock()
        app.proxy_var = SimpleNamespace(get=lambda: "")
        app._proxy_for_url = Mock(return_value="socks5h://127.0.0.1:9050")

        with patch("src.app.yt_dlp.YoutubeDL", side_effect=AssertionError("metadata probe should be skipped")):
            DownloadApp._resolve_and_enqueue(app, url)

        app._finalize_single_entry.assert_called_once_with(url, None, "Direct file")

    def test_listed_file_is_skipped_when_intact_and_fetched_again_when_broken(self) -> None:
        import hashlib
        import tempfile

        from src.download_core import download_listed_file

        body = b"a whole song"
        entry = {"link": "https://store1.gofile.io/x/song.mp3", "headers": {}, "path": "album/cd1/song.mp3",
                 "size": len(body), "md5": hashlib.md5(body).hexdigest()}
        fetched: list[Path] = []

        def fake_direct(media_url, proxy_value=None, headers=None, dest_dir=None, filename=None):
            target = Path(dest_dir) / filename
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(body)
            fetched.append(target)
            return {"filepath": str(target)}

        with tempfile.TemporaryDirectory() as tmp,                 patch("src.download_core._download_media_url_direct", side_effect=fake_direct):
            root = Path(tmp)
            target = root / "album" / "cd1" / "song.mp3"
            self.assertIsNotNone(download_listed_file(entry, root, None))  # missing: downloaded, subfolders kept
            self.assertEqual(fetched, [target])
            self.assertTrue(download_listed_file(entry, root, None)["skipped"])  # intact: skipped
            self.assertEqual(len(fetched), 1)
            target.write_bytes(b"a whole so")  # cut off halfway
            download_listed_file(entry, root, None)
            self.assertEqual(len(fetched), 2)
            target.write_bytes(b"a whole sonG")  # same size, corrupted content
            download_listed_file(entry, root, None)
            self.assertEqual(len(fetched), 3)
            self.assertEqual(target.read_bytes(), body)
            self.assertEqual(list(root.rglob("*.mp3")), [target])  # replaced, no "song (1).mp3"

    def test_download_from_page_saves_a_gofile_tree_under_its_code(self) -> None:
        class FakeYdl:
            def __init__(self, _options):
                self.cookiejar = YoutubeDLCookieJar()
                self.params = {"outtmpl": {"default": "dl/out.%(ext)s"}}

            def __enter__(self):
                return self

            def __exit__(self, *_exc):
                return False

        listed = [{"link": "https://s.gofile.io/a.mp4", "path": "a.mp4"}, {"link": "https://s.gofile.io/b.pdf", "path": "sub/b.pdf"}]
        roots: list[Path] = []

        def fake_listed(entry, root, proxy_value):
            roots.append(root)
            return {"filepath": str(root / entry["path"]), "filesize": 1}

        with patch("src.download_core.gofile_files", return_value=listed),                 patch("src.download_core.resolve_link") as resolve,                 patch("src.download_core.download_listed_file", side_effect=fake_listed),                 patch("yt_dlp.YoutubeDL", FakeYdl):
            info = download_from_page("https://gofile.io/d/Ab12", {"outtmpl": "dl/out.%(ext)s"})

        resolve.assert_not_called()
        self.assertEqual(roots, [Path("dl/Ab12"), Path("dl/Ab12")])
        self.assertEqual([d["filepath"] for d in info["requested_downloads"]], [str(Path("dl/Ab12/a.mp4")), str(Path("dl/Ab12/sub/b.pdf"))])

    def test_download_from_page_keeps_a_single_resolved_file_unwrapped(self) -> None:
        single = {"title": "a", "filepath": "/dl/a.mp4", "filesize": 7}

        class FakeYdl:
            def __init__(self, _options):
                self.cookiejar = YoutubeDLCookieJar()
                self.params = {"outtmpl": {"default": "out.%(ext)s"}}

            def __enter__(self):
                return self

            def __exit__(self, *_exc):
                return False

            def extract_info(self, url, download=False):
                raise RuntimeError(f"ERROR: Unsupported URL: {url}")

        with patch("src.download_core.resolve_link", return_value=[("https://host/d/a.mp4", {})]), \
                patch("src.download_core._download_resolved", return_value=single), \
                patch("yt_dlp.YoutubeDL", FakeYdl):
            result = download_from_page("https://host/d/x", {"outtmpl": "out.%(ext)s"})

        self.assertIs(result, single)
        self.assertNotIn("requested_downloads", result)

    def test_download_from_page_stops_following_embeds_that_recurse_forever(self) -> None:
        loop = {"a": '<iframe src="https://loop.test/b"></iframe>', "b": '<iframe src="https://loop.test/a"></iframe>'}

        def fake_fetch(_ydl, url):
            return loop["a" if url.endswith("/a") else "b"]

        class FakeYdl:
            def __init__(self, _options):
                self.cookiejar = YoutubeDLCookieJar()
                self.params = {"outtmpl": {"default": "out.%(ext)s"}}

            def __enter__(self):
                return self

            def __exit__(self, *_exc):
                return False

            def extract_info(self, url, download=False):
                raise RuntimeError(f"ERROR: Unsupported URL: {url}")

        with patch("src.download_core._fetch_page", fake_fetch), patch("yt_dlp.YoutubeDL", FakeYdl), \
                patch("src.download_core.catch_media", return_value=[]) as browser:
            self.assertIsNone(download_from_page("https://loop.test/a", {"outtmpl": "out.%(ext)s"}))
        # The browser is the pasted link's last resort, not every hop's.
        browser.assert_called_once_with("https://loop.test/a", proxy=None)

    def test_guess_platform_names_x_and_twitter(self) -> None:
        self.assertEqual(guess_platform("https://x.com/a/status/1"), "X (Twitter)")
        self.assertEqual(guess_platform("https://mobile.twitter.com/a/status/1"), "X (Twitter)")
        self.assertEqual(guess_platform("https://youtube.com/watch?v=1"), "YouTube")

    def test_download_from_page_resolves_a_twitter_status_without_yt_dlp(self) -> None:
        info = {"title": "someone - hi", "filepath": "someone - hi.mp4"}
        with patch("src.download_core.is_twitter_status", return_value=True), \
                patch("src.download_core.download_twitter_status", return_value=info) as resolver, \
                patch("yt_dlp.YoutubeDL") as ydl:
            result = download_from_page("https://x.com/someone/status/1", {"outtmpl": "out.%(ext)s"})
        self.assertEqual(result, info)
        resolver.assert_called_once_with("https://x.com/someone/status/1", {"outtmpl": "out.%(ext)s"})
        ydl.assert_not_called()

    def test_download_twitter_status_names_the_file_and_tries_each_variant(self) -> None:
        media = [("https://v/1.mp4", {"Referer": "https://x.com/"}), ("https://v/2.mp4", {"Referer": "https://x.com/"})]
        seen = []

        def fake_direct(media_url, **kwargs):
            seen.append((media_url, kwargs["filename"]))
            return {"filepath": "clip.mp4"} if media_url.endswith("2.mp4") else None

        with patch("src.download_core.twitter_media", return_value=("someone - hi", media)), \
                patch("src.download_core._download_media_url_direct", side_effect=fake_direct):
            info = download_twitter_status("https://x.com/someone/status/1", {"outtmpl": {"default": "out.%(ext)s"}})

        self.assertEqual(info, {"filepath": "clip.mp4"})
        self.assertEqual(seen, [("https://v/1.mp4", "someone - hi.mp4"), ("https://v/2.mp4", "someone - hi.mp4")])

    def test_download_twitter_status_gives_up_when_no_mirror_has_media(self) -> None:
        with patch("src.download_core.twitter_media", return_value=("", [])):
            self.assertIsNone(download_twitter_status("https://x.com/someone/status/1", {"outtmpl": "out.%(ext)s"}))


class _SizedFiles(BaseHTTPRequestHandler):
    """Answers each path with a Content-Length only: all a size probe needs."""

    SIZES = {"/hover.mp4": 3_000_000, "/small.mp4": 1_500_000, "/full.mp4": 700_000_000}

    def log_message(self, *args) -> None:
        pass

    def do_GET(self) -> None:
        if self.path not in self.SIZES:
            self.send_error(404)
            return
        self.send_response(200)
        self.send_header("Content-Type", "video/mp4")
        self.send_header("Content-Length", str(self.SIZES[self.path]))
        self.end_headers()


class RankCandidatesTests(unittest.TestCase):
    def test_full_video_beats_previews_and_small_files_and_dead_links_sink(self) -> None:
        server = ThreadingHTTPServer(("127.0.0.1", 0), _SizedFiles)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        base = "http://127.0.0.1:%d" % server.server_address[1]
        found = [f"{base}/small.mp4", "https://player.test/e/abc", f"{base}/gone.mp4",
                 f"{base}/full.mp4", "https://cdn.test/thumbs/preview_1.mp4"]
        self.assertEqual(_rank_candidates(found, {}, None), [
            f"{base}/full.mp4", "https://player.test/e/abc", f"{base}/small.mp4", f"{base}/gone.mp4",
            "https://cdn.test/thumbs/preview_1.mp4",
        ])
        # One bare file: nothing to compare, no probe.
        self.assertEqual(_rank_candidates(["https://x.test/a.mp4", "https://x.test/p.m3u8"], {}, None),
                         ["https://x.test/a.mp4", "https://x.test/p.m3u8"])


if __name__ == "__main__":
    unittest.main()

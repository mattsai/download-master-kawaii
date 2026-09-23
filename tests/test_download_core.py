from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from src.download_core import (
    build_download_attempts,
    build_yt_dlp_options,
    get_available_formats,
    get_visible_formats,
    normalize_url,
    publish_result_succeeded,
    resolve_format_selector,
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
        self.assertEqual(selector, "b/best")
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
        self.assertEqual(options["format"], "bestaudio/best")
        self.assertNotIn("postprocessors", options)
        self.assertNotIn("merge_output_format", options)

    def test_best_without_ffmpeg_does_not_request_merge_output_format(self) -> None:
        with TemporaryDirectory() as temp_dir:
            options = build_yt_dlp_options(
                download_dir=Path(temp_dir),
                selected_format="Best",
                ffmpeg_location=None,
            )
        self.assertEqual(options["format"], "b/best")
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


if __name__ == "__main__":
    unittest.main()

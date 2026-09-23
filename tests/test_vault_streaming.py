import unittest

from src.vault_streaming import parse_http_byte_range, should_prepare_full_vault_video, should_stream_vault_video


class VaultStreamingTests(unittest.TestCase):
    def test_no_range_serves_full_file(self) -> None:
        self.assertEqual(parse_http_byte_range(None, 1000), (0, 999, False))

    def test_open_ended_range(self) -> None:
        self.assertEqual(parse_http_byte_range("bytes=100-", 1000), (100, 999, True))

    def test_closed_range(self) -> None:
        self.assertEqual(parse_http_byte_range("bytes=100-199", 1000), (100, 199, True))

    def test_suffix_range(self) -> None:
        self.assertEqual(parse_http_byte_range("bytes=-250", 1000), (750, 999, True))

    def test_clamps_end(self) -> None:
        self.assertEqual(parse_http_byte_range("bytes=900-2000", 1000), (900, 999, True))

    def test_rejects_invalid_range(self) -> None:
        self.assertEqual(parse_http_byte_range("items=1-2", 1000), (-1, -1, False))
        self.assertEqual(parse_http_byte_range("bytes=1000-", 1000), (-1, -1, False))
        self.assertEqual(parse_http_byte_range("bytes=-0", 1000), (-1, -1, False))

    def test_large_vault_videos_prepare_full_player_file(self) -> None:
        threshold = 512 * 1024 * 1024
        self.assertFalse(should_prepare_full_vault_video(threshold - 1, threshold))
        self.assertTrue(should_prepare_full_vault_video(threshold, threshold))
        self.assertTrue(should_prepare_full_vault_video(800 * 1024 * 1024, threshold))

    def test_streaming_decision_requires_streamable_small_video(self) -> None:
        threshold = 512 * 1024 * 1024
        self.assertTrue(should_stream_vault_video(True, 300 * 1024 * 1024, threshold))
        self.assertFalse(should_stream_vault_video(True, 800 * 1024 * 1024, threshold))
        self.assertFalse(should_stream_vault_video(False, 300 * 1024 * 1024, threshold))


if __name__ == "__main__":
    unittest.main()

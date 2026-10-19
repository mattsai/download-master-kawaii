from pathlib import Path
from tempfile import TemporaryDirectory
import sys
import unittest
import zipfile

from src.ytdlp_updater import activate, pick_wheel, version_key


def _write_wheel(folder: Path, version: str, *, valid: bool = True) -> Path:
    path = folder / f"yt_dlp-{version}-py3-none-any.whl"
    if valid:
        with zipfile.ZipFile(path, "w") as wheel:
            wheel.writestr("yt_dlp/__init__.py", "")
    else:
        path.write_bytes(b"not a zip")
    return path


class YtDlpUpdaterTests(unittest.TestCase):
    def setUp(self) -> None:
        self._saved_path = list(sys.path)

    def tearDown(self) -> None:
        sys.path[:] = self._saved_path

    def test_version_key_ignores_zero_padding(self) -> None:
        self.assertEqual(version_key("2026.08.19"), version_key("2026.8.19"))
        self.assertLess(version_key("2026.3.17"), version_key("2026.8.19"))

    def test_activate_prefers_newest_wheel_over_bundled(self) -> None:
        with TemporaryDirectory() as temp_dir:
            folder = Path(temp_dir)
            _write_wheel(folder, "2026.5.1")
            newest = _write_wheel(folder, "2026.8.19")
            self.assertEqual(activate(folder, bundled_version="2026.03.17"), "2026.8.19")
            self.assertEqual(sys.path[0], str(newest))

    def test_activate_drops_wheels_not_newer_than_bundled(self) -> None:
        with TemporaryDirectory() as temp_dir:
            folder = Path(temp_dir)
            stale = _write_wheel(folder, "2026.3.17")
            self.assertIsNone(activate(folder, bundled_version="2026.08.19"))
            self.assertFalse(stale.exists())
            self.assertEqual(sys.path, self._saved_path)

    def test_activate_deletes_corrupt_wheel_and_falls_back(self) -> None:
        with TemporaryDirectory() as temp_dir:
            folder = Path(temp_dir)
            good = _write_wheel(folder, "2026.5.1")
            bad = _write_wheel(folder, "2026.8.19", valid=False)
            self.assertEqual(activate(folder, bundled_version="2026.3.17"), "2026.5.1")
            self.assertFalse(bad.exists())
            self.assertEqual(sys.path[0], str(good))

    def test_pick_wheel_requires_pure_python_wheel_with_digest(self) -> None:
        release = {"urls": [
            {"filename": "yt_dlp-2026.8.19.tar.gz", "digests": {"sha256": "a"}},
            {"filename": "yt_dlp-2026.8.19-py3-none-any.whl", "digests": {}},
            {"filename": "yt_dlp-2026.8.19-py3-none-any.whl", "digests": {"sha256": "b"}, "url": "u"},
        ]}
        self.assertEqual(pick_wheel(release)["digests"]["sha256"], "b")


if __name__ == "__main__":
    unittest.main()

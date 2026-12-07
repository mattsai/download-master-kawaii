import importlib.util
import sys
import tempfile
import unittest
from pathlib import Path

spec = importlib.util.spec_from_file_location("dedupe", Path(__file__).resolve().parent.parent / "tools" / "dedupe.py")
dedupe = importlib.util.module_from_spec(spec)
spec.loader.exec_module(dedupe)


class DedupeTests(unittest.TestCase):
    def test_moves_same_content_keeps_shortest_name_ignores_same_name_different_content(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "a").mkdir()
            (root / "b").mkdir()
            (root / "x.mp4").write_bytes(b"same")
            (root / "x (2).mp4").write_bytes(b"same")
            (root / "a" / "copy.mp4").write_bytes(b"same")
            (root / "a" / "video.mp4").write_bytes(b"one")  # same name, different video: both stay
            (root / "b" / "video.mp4").write_bytes(b"two")
            (root / "c.mp4.part").write_bytes(b"same")  # unfinished: never touched

            self.assertEqual(dedupe.move_duplicates(root), 2)
            self.assertTrue((root / "x.mp4").exists())
            # a plain mv into one subfolder per originals' folder: x (2).mp4 sat at the top, copy.mp4 in a/
            counted = " (1)" if sys.platform == "win32" else ""  # the count follows the .lnk
            same = root / "duplicated" / f"raiz{counted}"
            other = root / "duplicated" / "a" / f"raiz{counted}"
            self.assertTrue((same / "x (2)  [OG = x.mp4].mp4").exists())
            self.assertTrue((other / "copy  [OG = x.mp4].mp4").exists())
            self.assertTrue((root / "a" / "video.mp4").exists() and (root / "b" / "video.mp4").exists())
            self.assertTrue((root / "c.mp4.part").exists())
            if sys.platform == "win32":  # double-click opens the originals' folder
                self.assertTrue((other / "00 ORIGINALES - raiz.lnk").exists())
            self.assertEqual(dedupe.move_duplicates(root), 0)  # second run: duplicated/ is not rescanned

    @unittest.skipUnless(sys.platform == "win32", "shortcuts are Windows-only")
    def test_one_subfolder_and_shortcut_per_originals_folder(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for d in ("og1", "og2", "copies"):
                (root / d).mkdir()
            (root / "og1" / "a.mp4").write_bytes(b"aaa")
            (root / "og1" / "b.mp4").write_bytes(b"bb")
            (root / "og2" / "c.mp4").write_bytes(b"c")
            for name, data in (("a_copy.mp4", b"aaa"), ("b_copy.mp4", b"bb"), ("c_copy.mp4", b"c")):
                (root / "copies" / name).write_bytes(data)

            self.assertEqual(dedupe.move_duplicates(root), 3)
            dup = root / "duplicated" / "copies"
            self.assertEqual(sorted(p.name for p in dup.iterdir()), ["og1 (2)", "og2 (1)"])
            self.assertTrue((dup / "og1 (2)" / "00 ORIGINALES - og1.lnk").exists())
            self.assertTrue((dup / "og2 (1)" / "c_copy  [OG = c.mp4].mp4").exists())

            (root / "copies" / "c_again.mp4").write_bytes(b"c")  # next run reuses og2's subfolder
            self.assertEqual(dedupe.move_duplicates(root), 1)
            self.assertEqual(sorted(p.name for p in dup.iterdir()), ["og1 (2)", "og2 (2)"])

    @unittest.skipUnless(sys.platform == "win32", "shortcuts are Windows-only")
    def test_fix_layout_sorts_an_old_flat_folder(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for d in ("og1", "og2", "duplicated/copies"):
                (root / d).mkdir(parents=True)
            (root / "og1" / "a.mp4").write_bytes(b"a")
            (root / "og2" / "same.mp4").write_bytes(b"s")
            flat = root / "duplicated" / "copies"
            (flat / "x  [OG = a.mp4].mp4").write_bytes(b"a")
            (flat / "same.mp4").write_bytes(b"s")
            (flat / "lost.mp4").write_bytes(b"?")  # no original anywhere: stays put
            dedupe._make_shortcuts({flat / "00 ORIGINALES - og1.lnk": root / "og1",
                                    flat / "00 ORIGINALES - og2.lnk": root / "og2"})

            self.assertEqual(dedupe.fix_layout(root), 2)
            self.assertTrue((flat / "og1 (1)" / "x  [OG = a.mp4].mp4").exists())
            self.assertTrue((flat / "og2 (1)" / "00 ORIGINALES - og2.lnk").exists())
            self.assertTrue((flat / "lost.mp4").exists())
            self.assertTrue((flat / "00 ORIGINALES - og1.lnk").exists())  # kept while a copy is left

    def test_fake_downloads_go_to_junk_not_duplicated(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "s").mkdir()
            (root / "s" / "a.unknown_video").write_bytes(b"x" * 5000)
            (root / "s" / "b.mp4").write_bytes(b"error: 403")  # 12-byte CDN refusal
            (root / "s" / "c.mp4").write_bytes(b"error: 403")
            (root / "s" / "real.mp4").write_bytes(b"v" * 4096)
            (root / "dedupe.py").write_bytes(b"launcher")  # the script itself is never touched
            (root / "s" / "cookies.json").write_bytes(b"{}")  # tiny but not media: stays

            self.assertEqual(dedupe.move_junk(root), 3)
            self.assertEqual(dedupe.move_duplicates(root), 0)  # the fakes are not "duplicates" of each other anymore
            self.assertTrue((root / "junk" / "s" / "b.mp4").exists() and (root / "s" / "real.mp4").exists())
            self.assertTrue((root / "dedupe.py").exists())
            self.assertEqual(dedupe.move_junk(root), 0)  # junk/ is not rescanned


if __name__ == "__main__":
    unittest.main()

import unittest
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory

from src.vault_crypto import encrypt_stream_to_vault_file_v2, encrypt_stream_to_vault_file_v3
from src.vault_index import repair_vault_item_storage_reference


class VaultIndexTests(unittest.TestCase):
    def test_repairs_stale_v2_path_when_v3_successor_exists(self) -> None:
        plaintext = b"optimized-video" * 4096
        secret = "314159265!"
        with TemporaryDirectory() as temp_dir:
            items_dir = Path(temp_dir)
            stale_path = items_dir / "sample.mp4.dvlt2"
            optimized_path = items_dir / "sample.mp4.dvlt3"
            encrypt_stream_to_vault_file_v3(BytesIO(plaintext), optimized_path, secret, chunk_size=4096)
            item = {
                "path": str(stale_path),
                "stored_name": stale_path.name,
                "vault_format": "v2",
                "selected_format": "imported",
            }

            changed = repair_vault_item_storage_reference(item)

        self.assertTrue(changed)
        self.assertEqual(item["path"], str(optimized_path))
        self.assertEqual(item["stored_name"], optimized_path.name)
        self.assertEqual(item["vault_format"], "v3")
        self.assertEqual(item["filesize_bytes"], len(plaintext))

    def test_updates_existing_path_format_and_size_metadata(self) -> None:
        plaintext = b"video" * 2048
        secret = "314159265!"
        with TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "sample.mp4.dvlt2"
            encrypt_stream_to_vault_file_v2(BytesIO(plaintext), path, secret, chunk_size=4096)
            item = {
                "path": str(path),
                "stored_name": "old-name.dvlt2",
                "vault_format": "",
                "selected_format": "imported",
            }

            changed = repair_vault_item_storage_reference(item)

        self.assertTrue(changed)
        self.assertEqual(item["stored_name"], path.name)
        self.assertEqual(item["vault_format"], "v2")
        self.assertEqual(item["filesize_bytes"], len(plaintext))

    def test_leaves_missing_unoptimized_item_unchanged(self) -> None:
        with TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "missing.mp4.dvlt2"
            item = {
                "path": str(path),
                "stored_name": path.name,
                "vault_format": "v2",
            }

            changed = repair_vault_item_storage_reference(item)

        self.assertFalse(changed)
        self.assertEqual(item["path"], str(path))
        self.assertEqual(item["stored_name"], path.name)
        self.assertEqual(item["vault_format"], "v2")


if __name__ == "__main__":
    unittest.main()

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from src.build_variant import DEFAULT_APP_VARIANT, load_build_variant, normalize_app_variant


class BuildVariantTests(unittest.TestCase):
    def test_normalize_app_variant_defaults_unknown_values(self) -> None:
        self.assertEqual(normalize_app_variant("PUBLIC"), "public")
        self.assertEqual(normalize_app_variant("weird"), DEFAULT_APP_VARIANT)

    def test_load_build_variant_prefers_env_override(self) -> None:
        with TemporaryDirectory() as temp_dir:
            config_path = Path(temp_dir) / "build_variant.json"
            config_path.write_text('{"app_variant":"public"}', encoding="utf-8")
            variant = load_build_variant(config_path=config_path, env={"APP_VARIANT": "private"})
        self.assertEqual(variant.app_variant, "private")
        self.assertTrue(variant.vault_enabled)

    def test_load_build_variant_reads_generated_file(self) -> None:
        with TemporaryDirectory() as temp_dir:
            config_path = Path(temp_dir) / "build_variant.json"
            config_path.write_text('{"app_variant":"public"}', encoding="utf-8")
            variant = load_build_variant(config_path=config_path, env={})
        self.assertEqual(variant.app_variant, "public")
        self.assertFalse(variant.vault_enabled)


if __name__ == "__main__":
    unittest.main()

import unittest
from unittest import mock

from src.i18n import Localizer, detect_language


class I18NTests(unittest.TestCase):
    def test_spanish_localizer_uses_spanish_strings(self) -> None:
        tr = Localizer("es")
        self.assertEqual(tr.t("download"), "Descargar")
        self.assertEqual(tr.t("selected_suffix"), " [Elegido]")
        self.assertEqual(tr.t("format_best"), "Mejor calidad :3")
        self.assertEqual(tr.t("format_480p"), "480p ligero")
        self.assertEqual(tr.t("format_360p"), "360p")
        self.assertEqual(tr.t("hint_best"), "Busca la mejor resolucion :3")
        self.assertEqual(tr.t("format_audio_mp3"), "Audio MP3 ^_^")

    def test_language_settings_choices_stay_clean(self) -> None:
        tr = Localizer("es")
        self.assertEqual(tr.t("language_choice_auto"), "Auto")
        self.assertEqual(tr.t("language_choice_es"), "Español")
        self.assertEqual(tr.t("language_choice_en"), "English")
        self.assertEqual(tr.t("settings_about_title"), "About me")
        self.assertEqual(tr.t("settings_about_instagram", handle="narmer__kun"), "Instagram: narmer__kun")
        self.assertEqual(tr.t("settings_about_github", handle="mattsai"), "GitHub: mattsai")
        self.assertEqual(tr.t("settings_about_paypal", handle="@kenpachii"), "PayPal: @kenpachii")
        self.assertEqual(tr.t("link_opened", label="GitHub"), "Abriendo GitHub.")
        self.assertEqual(tr.t("invalid_url_message"), "Eso todavia no parece una URL publica valida. Pega la URL completa.")
        self.assertEqual(tr.t("vault_title"), "Vault")
        self.assertEqual(tr.t("vault_import_button"), "Importar")
        self.assertEqual(
            tr.t("vault_import_original_retained", title="foto"),
            "foto ya esta en el vault, pero el original se quedo en la galeria.",
        )
        self.assertEqual(tr.t("vault_export_button"), "Exportar")
        self.assertEqual(tr.t("vault_empty"), "Vacio")
        self.assertEqual(tr.t("vault_optimize_previews_button"), "Optimizar previews")
        self.assertNotIn("detectado", tr.t("language_choice_auto").lower())
        self.assertNotIn("detectado", tr.t("language_choice_es").lower())

    def test_vault_selection_keys_exist_in_all_languages(self) -> None:
        from src.i18n import TRANSLATIONS

        new_keys = [
            "vault_add_menu_button",
            "vault_select_button",
            "vault_selection_export_button",
            "vault_selection_delete_button",
            "vault_selection_cancel_button",
            "vault_selection_empty",
            "vault_batch_export_confirm",
            "vault_batch_delete_confirm",
            "vault_batch_delete_progress",
            "vault_batch_delete_done",
            "vault_confirm_button",
            "vault_session_previewing",
        ]
        for language in ("en", "es"):
            for key in new_keys:
                self.assertIn(key, TRANSLATIONS[language], f"{key} missing in {language}")

    def test_vault_selection_count_formatting(self) -> None:
        tr = Localizer("en")
        self.assertEqual(tr.t("vault_selection_export_button", count=3), "Export (3)")
        self.assertEqual(tr.t("vault_selection_delete_button", count=0), "Delete (0)")
        self.assertEqual(tr.t("vault_batch_delete_done", count=2, failed=1), "2 item(s) deleted. Failed: 1.")

    def test_unknown_language_falls_back_to_english(self) -> None:
        tr = Localizer("fr")
        self.assertEqual(tr.t("download"), "Download")

    def test_detect_language_uses_android_property_locale(self) -> None:
        with mock.patch("src.i18n.subprocess.run") as run_mock:
            run_mock.return_value.stdout = "es-MX\n"
            self.assertEqual(detect_language(), "es")


if __name__ == "__main__":
    unittest.main()

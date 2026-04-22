import unittest
from unittest import mock

from src.i18n import Localizer, detect_language


class I18NTests(unittest.TestCase):
    def test_spanish_localizer_uses_spanish_strings(self) -> None:
        tr = Localizer("es")
        self.assertEqual(tr.t("download"), "Descargar")
        self.assertEqual(tr.t("selected_suffix"), " [Elegido]")
        self.assertEqual(tr.t("format_best"), "Calidad HD 4k :3")
        self.assertEqual(tr.t("format_audio_mp3"), "Audio MP3 ^_^")

    def test_language_settings_choices_stay_clean(self) -> None:
        tr = Localizer("es")
        self.assertEqual(tr.t("language_choice_auto"), "Auto")
        self.assertEqual(tr.t("language_choice_es"), "Español")
        self.assertEqual(tr.t("language_choice_en"), "English")
        self.assertEqual(tr.t("settings_about_title"), "About me")
        self.assertEqual(tr.t("settings_about_hint"), "Toca cualquier icono o usuario para abrirlo.")
        self.assertEqual(tr.t("settings_about_instagram", handle="narmer__kun"), "Instagram: narmer__kun")
        self.assertEqual(tr.t("settings_about_github", handle="mattsai"), "GitHub: mattsai")
        self.assertEqual(tr.t("settings_about_paypal", handle="@kenpachii"), "PayPal: @kenpachii")
        self.assertEqual(tr.t("link_opened", label="GitHub"), "Abriendo GitHub.")
        self.assertNotIn("detectado", tr.t("language_choice_auto").lower())
        self.assertNotIn("detectado", tr.t("language_choice_es").lower())

    def test_unknown_language_falls_back_to_english(self) -> None:
        tr = Localizer("fr")
        self.assertEqual(tr.t("download"), "Download")

    def test_detect_language_uses_android_property_locale(self) -> None:
        with mock.patch("src.i18n.subprocess.run") as run_mock:
            run_mock.return_value.stdout = "es-MX\n"
            self.assertEqual(detect_language(), "es")


if __name__ == "__main__":
    unittest.main()

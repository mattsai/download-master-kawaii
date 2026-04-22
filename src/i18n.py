from __future__ import annotations

import locale
import os
import subprocess


TRANSLATIONS = {
    "en": {
        "hero_subtitle": "Paste a link, pick a format, queue it if needed, then tap Download.",
        "supported_title": "Supported",
        "supported_summary": "Public YouTube, TikTok, Facebook and Instagram links work best.",
        "settings_button": "Settings",
        "settings_title": "Settings",
        "settings_language_title": "Language",
        "settings_about_title": "About me",
        "settings_about_instagram": "Instagram: {handle}",
        "settings_about_github": "GitHub: {handle}",
        "settings_about_paypal": "PayPal: {handle}",
        "settings_about_hint": "Tap any icon or handle to open it.",
        "settings_close": "Close",
        "language_name_en": "English",
        "language_name_es": "Spanish",
        "language_auto_short": "Auto",
        "language_choice_auto": "Auto",
        "language_choice_en": "English",
        "language_choice_es": "Spanish",
        "language_saved": "Language updated to {language}.",
        "language_summary_auto": "Language: Auto",
        "language_summary_manual": "Language: {language}",
        "paste_link": "Paste link",
        "detected_platform": "Detected: {platform}",
        "detected_platform_unknown": "Detected: paste a public link to preview the source.",
        "selected_format": "Selected format",
        "format_best": "HD 4K quality :3",
        "format_audio_mp3": "MP3 audio ^_^",
        "format_audio_only": "Audio only",
        "format_720p": "Video 720p",
        "selected_suffix": " [Selected]",
        "hint_best": "Best quality video in an MP4-friendly format.",
        "hint_audio_mp3": "Best audio converted to MP3 on device.",
        "hint_audio_only": "Source audio without MP3 conversion.",
        "hint_720p": "Smaller video capped at 720p.",
        "add_to_queue": "Add to queue",
        "download": "Download",
        "clear_all": "Clear all",
        "download_status": "Download status",
        "status_stage_ready": "Ready",
        "status_stage_queue": "Queue ready",
        "status_stage_downloading": "Downloading",
        "status_stage_processing": "Processing",
        "status_stage_saved": "Saved",
        "status_stage_failed": "Need attention",
        "status_hint_ready": "Paste a public link to start.",
        "status_hint_queue": "Review the queue, then tap Download.",
        "status_hint_downloading": "Keep the app open while the file finishes.",
        "status_hint_saved": "Use the folder buttons below to find the newest file.",
        "status_hint_failed": "Try the public post link and run it again.",
        "active_queue": "Active queue",
        "recent_library": "Recent library",
        "latest_item_title": "Latest file",
        "latest_item_empty": "No recent file yet.",
        "latest_item_empty_meta": "Download something and quick actions will appear here.",
        "recent_actions_title": "Folders",
        "open_downloads": "Open downloads",
        "open_music": "Open music",
        "no_links_queued": "No links queued yet.",
        "no_downloads_yet": "No downloads yet.",
        "ready_status_missing_ffmpeg": "Ready. MP3 still needs FFmpeg bundled in the APK.",
        "ready_status_full": "Ready for a new download.",
        "shared_link_ready": "Shared {platform} link ready to review.",
        "shared_link_ready_unknown": "Shared link ready to review.",
        "input_required_title": "Input required",
        "input_required_message": "Paste or share a public video link first.",
        "invalid_url_title": "Invalid URL",
        "invalid_url_message": "That link does not look valid yet. Try the full public URL.",
        "unsupported_link_title": "Unsupported link",
        "queued_platform": "Queued {platform} link",
        "busy_title": "Busy",
        "busy_message": "Wait until the current download finishes.",
        "draft_cleared": "Draft cleared. Paste a new link when you are ready.",
        "no_pending_items_title": "No pending items",
        "no_pending_items_message": "Add links before starting.",
        "download_started": "Download started for {count} item(s)",
        "download_failed_title": "Download failed",
        "saved_in": "Saved in {path}",
        "queue_finished": "Queue finished. Completed: {completed}. Failed: {failed}.",
        "downloading_percent": "Downloading {percent}",
        "processing": "Processing",
        "action_unavailable_title": "Not ready yet",
        "action_unavailable_message": "Download a new file first.",
        "folder_opened": "Opening {folder}.",
        "file_opened": "Opening {title}.",
        "folder_open_failed_title": "Couldn't open folder",
        "folder_open_failed_message": "Try Files or Downloads manually for {path}.",
        "link_opened": "Opening {label}.",
        "link_open_failed_title": "Couldn't open link",
        "link_open_failed_message": "Open this manually: {url}",
        "downloads_folder_name": "downloads",
        "music_folder_name": "music",
        "error_need_public_post": "That link needs the real public post, reel, or video page.",
        "error_private_or_login": "That post may be private or require login. Try a public link.",
        "error_connection": "Connection failed. Try again in a moment.",
        "error_link_changed": "That site changed the link format. Try opening the real post first.",
        "error_rate_limited": "That site asked us to slow down. Wait a bit and try again.",
        "error_not_found": "That post may be gone or unavailable now.",
        "error_download_generic": "That download did not finish. Try the direct public link again.",
        "warning": "Warning: {message}",
        "error": "Error: {message}",
        "ok": "OK",
    },
    "es": {
        "hero_subtitle": "Pega un link, elige formato, agregalo si quieres y toca Descargar.",
        "supported_title": "Compatible",
        "supported_summary": "Los links publicos de YouTube, TikTok, Facebook e Instagram funcionan mejor.",
        "settings_button": "Ajustes",
        "settings_title": "Ajustes",
        "settings_language_title": "Idioma",
        "settings_about_title": "About me",
        "settings_about_instagram": "Instagram: {handle}",
        "settings_about_github": "GitHub: {handle}",
        "settings_about_paypal": "PayPal: {handle}",
        "settings_about_hint": "Toca cualquier icono o usuario para abrirlo.",
        "settings_close": "Cerrar",
        "language_name_en": "English",
        "language_name_es": "Español",
        "language_auto_short": "Auto",
        "language_choice_auto": "Auto",
        "language_choice_en": "English",
        "language_choice_es": "Español",
        "language_saved": "Idioma actualizado a {language}.",
        "language_summary_auto": "Idioma: Auto",
        "language_summary_manual": "Idioma: {language}",
        "paste_link": "Pegar link",
        "detected_platform": "Detectado: {platform}",
        "detected_platform_unknown": "Detectado: pega un link publico para ver la fuente.",
        "selected_format": "Formato seleccionado",
        "format_best": "Calidad HD 4k :3",
        "format_audio_mp3": "Audio MP3 ^_^",
        "format_audio_only": "Solo audio",
        "format_720p": "Video 720p",
        "selected_suffix": " [Elegido]",
        "hint_best": "La mejor calidad posible en un formato amigable con MP4.",
        "hint_audio_mp3": "Mejor audio convertido a MP3 en el dispositivo.",
        "hint_audio_only": "Audio original sin convertir a MP3.",
        "hint_720p": "Video mas ligero con tope de 720p.",
        "add_to_queue": "Agregar",
        "download": "Descargar",
        "clear_all": "Limpiar",
        "download_status": "Estado de descarga",
        "status_stage_ready": "Lista",
        "status_stage_queue": "Cola lista",
        "status_stage_downloading": "Descargando",
        "status_stage_processing": "Procesando",
        "status_stage_saved": "Guardado",
        "status_stage_failed": "Revisar",
        "status_hint_ready": "Pega un link publico para empezar.",
        "status_hint_queue": "Revisa la cola y luego toca Descargar.",
        "status_hint_downloading": "Deja la app abierta mientras termina.",
        "status_hint_saved": "Usa los botones de carpeta para encontrar el archivo mas nuevo.",
        "status_hint_failed": "Prueba con el link publico real y vuelve a intentar.",
        "active_queue": "Cola activa",
        "recent_library": "Recientes",
        "latest_item_title": "Ultimo archivo",
        "latest_item_empty": "Todavia no hay archivo reciente.",
        "latest_item_empty_meta": "Descarga algo y las acciones rapidas apareceran aqui.",
        "recent_actions_title": "Carpetas",
        "open_downloads": "Abrir descargas",
        "open_music": "Abrir musica",
        "no_links_queued": "Todavia no hay links en cola.",
        "no_downloads_yet": "Todavia no hay descargas.",
        "ready_status_missing_ffmpeg": "Lista. El MP3 todavia necesita FFmpeg dentro del APK.",
        "ready_status_full": "Lista para una descarga nueva.",
        "shared_link_ready": "Link compartido de {platform} listo para revisar.",
        "shared_link_ready_unknown": "Link compartido listo para revisar.",
        "input_required_title": "Falta el link",
        "input_required_message": "Pega o comparte primero un link publico de video.",
        "invalid_url_title": "Link invalido",
        "invalid_url_message": "Ese link todavia no se ve valido. Prueba la URL publica completa.",
        "unsupported_link_title": "Link no compatible",
        "queued_platform": "Se agrego link de {platform}",
        "busy_title": "Ocupada",
        "busy_message": "Espera a que termine la descarga actual.",
        "draft_cleared": "Borrado. Pega un link nuevo cuando quieras.",
        "no_pending_items_title": "No hay pendientes",
        "no_pending_items_message": "Agrega links antes de empezar.",
        "download_started": "Descarga iniciada para {count} elemento(s)",
        "download_failed_title": "Fallo la descarga",
        "saved_in": "Guardado en {path}",
        "queue_finished": "Cola terminada. Completados: {completed}. Fallidos: {failed}.",
        "downloading_percent": "Descargando {percent}",
        "processing": "Procesando",
        "action_unavailable_title": "Todavia no",
        "action_unavailable_message": "Descarga un archivo nuevo primero.",
        "folder_opened": "Abriendo {folder}.",
        "file_opened": "Abriendo {title}.",
        "folder_open_failed_title": "No pude abrir la carpeta",
        "folder_open_failed_message": "Prueba Files o Descargas manualmente en {path}.",
        "link_opened": "Abriendo {label}.",
        "link_open_failed_title": "No pude abrir el link",
        "link_open_failed_message": "Abre esto manualmente: {url}",
        "downloads_folder_name": "descargas",
        "music_folder_name": "musica",
        "error_need_public_post": "Ese link necesita la pagina publica real del post, reel o video.",
        "error_private_or_login": "Ese post puede ser privado o pedir login. Prueba un link publico.",
        "error_connection": "Fallo la conexion. Intenta otra vez en un momento.",
        "error_link_changed": "Ese sitio cambio el formato del link. Prueba abriendo primero el post real.",
        "error_rate_limited": "Ese sitio pidio bajar la velocidad. Espera un poco e intenta otra vez.",
        "error_not_found": "Ese post puede haber desaparecido o ya no estar disponible.",
        "error_download_generic": "Esa descarga no termino. Intenta otra vez con el link publico directo.",
        "warning": "Aviso: {message}",
        "error": "Error: {message}",
        "ok": "OK",
    },
}


def _normalize_language(value: str | None) -> str:
    if not value:
        return ""
    lowered = value.lower()
    if lowered.startswith("es"):
        return "es"
    return "en"


def _detect_android_language_from_props() -> str:
    for prop_name in ("persist.sys.locale", "ro.product.locale", "ro.product.locale.language"):
        try:
            result = subprocess.run(
                ["getprop", prop_name],
                capture_output=True,
                check=False,
                text=True,
                timeout=1,
            )
        except Exception:
            continue

        normalized = _normalize_language(result.stdout.strip())
        if normalized:
            return normalized
    return ""


def detect_language() -> str:
    try:
        from jnius import autoclass

        Locale = autoclass("java.util.Locale")
        language = Locale.getDefault().getLanguage()
        normalized = _normalize_language(str(language))
        if normalized:
            return normalized
    except Exception:
        pass

    prop_language = _detect_android_language_from_props()
    if prop_language:
        return prop_language

    for candidate in (
        os.environ.get("LANG"),
        os.environ.get("LC_ALL"),
        locale.getlocale()[0],
    ):
        normalized = _normalize_language(candidate)
        if normalized:
            return normalized
    return "en"


class Localizer:
    def __init__(self, language: str | None = None) -> None:
        self.language = _normalize_language(language or detect_language()) or "en"

    def t(self, key: str, **kwargs) -> str:
        template = TRANSLATIONS.get(self.language, {}).get(key) or TRANSLATIONS["en"].get(key) or key
        return template.format(**kwargs)

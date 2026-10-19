# Narmer__kun-downloader

Autor: Narumero Osorio

## Requisitos
- Python 3.9 o superior (Windows, macOS o Linux)
- `yt-dlp` (se instala desde `requirements.txt`)
- Opcional: `ffmpeg` en el PATH para mejores combinaciones video/audio

## Instalación rápida
```bash
python -m pip install --user -r requirements.txt
```
> Si tu red usa proxy, configura `HTTP_PROXY` y `HTTPS_PROXY` antes del comando.

## Ejecución desde la raíz del proyecto
```bash
python main.py
```
- La app crea un directorio `downloads/` junto al código
donde guardará los videos.
- La ventana desktop usa ahora el branding `Narmer__kun-downloader`.

## Descarga en un paso
- Pega un enlace y pulsa **Download now** para resolverlo y comenzar la descarga sin pasar primero por la cola.
- Para varias URL o para preparar una tanda, usa **Add to queue**; luego pulsa **Download** para iniciar los elementos pendientes.
- Al descargar directamente una playlist, se agregan todos sus elementos automáticamente.

## Proxies
- Panel “Proxy (optional)” permite añadir o limpiar un proxy mientras la app está corriendo.
- También puedes usar variables de entorno antes de lanzar la app:
  ```bash
  set HTTP_PROXY=http://usuario:clave@host:puerto
  set HTTPS_PROXY=http://usuario:clave@host:puerto
  ```
- El valor se sanitiza automáticamente para evitar formatos inválidos.

## Formatos
- **Best (video + audio)**: usa streams de mayor calidad (requiere `ffmpeg` para combinar).
- **Audio only (.mp3)**: descarga sólo audio en formato MP3.
- **Video <= 720p**: limita resolución; sin `ffmpeg` toma el mejor MP4 progresivo <=720p.

## Historial
- `history.json` almacena los últimos 500 resultados. Bórralo para reiniciar el registro.

## Mockups web guardados
- `web_mockups/narmer_kun_home.html`
- `web_mockups/narmer_kun_downloading.html`

## Empaquetado opcional (PyInstaller)
1. Instala PyInstaller:
   ```bash
   python -m pip install --user pyinstaller
   ```
2. Crea `history.json` (vacío) en la raíz si no existe:
   ```bash
   New-Item -ItemType File history.json -Force
   ```
3. Construye el ejecutable:
   ```bash
   python scripts/build_exe.py
   ```
4. El exe queda en `dist/download_visual/download_visual.exe`.

¡Listo! Ejecuta y disfruta.


# Android / APK

This repo ships a separate Android path with Kivy because the desktop `tkinter` UI is not practical to package as an APK.

## Current output

- APK: `bin/downloadvisualalt-0.1.1-arm64-v8a_armeabi-v7a-debug.apk`
- Package: `org.narumero.downloadvisualalt`
- Version: `0.1.1`
- Status: local Android build passes, arm64 native libraries verify as 16 KB aligned, and the APK now embeds `ffmpeg` plus `ffprobe` for both Android ABIs

## Android behavior

- `main.py` dispatches to the Android app when running on Android.
- `src/android_app.py` provides the mobile UI.
- `src/download_core.py` centralizes format selection and validation.
- The Android app branding now uses `Narmer__kun-downloader`.
- The Android UI auto-detects `es` or `en` from the device locale and falls back to English when detection is unavailable.
- Without FFmpeg, Android uses direct or progressive formats to avoid merge failures.
- Without FFmpeg, the UI offers `Audio only` instead of MP3 conversion so audio downloads still work.
- `Audio only` now prefers direct `.m4a` audio when the source provides it.
- When bundled `ffmpeg` is present, the UI exposes `Audio only (.mp3)` and runs the conversion on-device.
- The Android FFmpeg build exposes MP3 encoding through `libshine`, and the app now remaps yt-dlp's default MP3 post-processing inside the APK at runtime.
- The Android UI now stays focused on the main download flow: paste link, choose format, add to queue, tap `Download`, and review status, queue, and recent library.
- Completed downloads are exported to `/storage/emulated/0/Download/DownloadVisual`.
- Audio downloads are exported to `/storage/emulated/0/Music/DownloadVisual` and inserted into Android's audio media collection.
- The temporary app-private staging directory is `/storage/emulated/0/Android/data/org.narumero.downloadvisualalt/files/Download/DownloadVisual`.
- Bundled binaries live under `android_bins/<abi>/ffmpeg.bin` and `android_bins/<abi>/ffprobe.bin` inside the packaged private app data.

## Required environment

Run Android builds from WSL/Ubuntu. The repo already uses a no-space Buildozer directory in `buildozer.spec`:

```ini
[buildozer]
build_dir = /home/alosorio/apk-build-download-python-visual/.buildozer
```

Install the usual Android build dependencies in WSL:

```bash
sudo apt update
sudo apt install -y python3-pip python3-venv openjdk-17-jdk git zip unzip autoconf libtool pkg-config zlib1g-dev libncurses5-dev libtinfo5 cmake libffi-dev libssl-dev
python3 -m pip install --user --upgrade buildozer cython
```

## Proxy note

Oracle corporate network requires proxy access for outbound downloads. Before running Buildozer, make sure `HTTPS_PROXY` is set as well as `HTTP_PROXY`.

Minimal safe setup:

```bash
if [ -n "${HTTP_PROXY:-}" ] && [ -z "${HTTPS_PROXY:-}" ]; then
  export HTTPS_PROXY="$HTTP_PROXY"
fi
if [ -n "${http_proxy:-}" ] && [ -z "${https_proxy:-}" ]; then
  export https_proxy="$http_proxy"
fi
```

## Build workflow

From WSL in the repo root:

```bash
bash tools/build_android_mp3.sh
```

If only Python/UI code changed and the native FFmpeg build is already present, use the faster repack path:

```bash
bash tools/repack_android_debug.sh
```

If an older already-installed debug build still tries to encode MP3 with `libmp3lame`, you can hotfix the connected device from Windows with:

```powershell
powershell -ExecutionPolicy Bypass -File .\tools\patch_android_device_mp3_encoder.ps1
```

That script is now only a legacy fallback. Current rebuilt APKs should not require it, because the app remaps MP3 extraction to `libshine` during startup.

Current queue flow in the APK:

- Paste the link.
- Pick the format.
- Tap `Add to queue`.
- Tap `Download` once you have all the links you want.
- `Clear all` resets the draft URL, selected queue items, and format choice back to the default.

That wrapper script runs:

```bash
bash tools/prepare_android_16kb_build.sh
buildozer android debug
bash tools/stage_android_ffmpeg.sh
buildozer android debug
python3 tools/verify_apk_16kb.py bin/downloadvisualalt-0.1.1-arm64-v8a_armeabi-v7a-debug.apk
```

## What the 16 KB prep script patches

- `pythonforandroid/archs.py`
- `pythonforandroid/bootstraps/sdl2/build/jni/Application.mk`
- `pythonforandroid/recipes/sqlite3/Android.mk`

Those patches force the linker flags required to emit 16 KB aligned ELF LOAD segments for the native Android libraries.

## Verification

These checks passed for the current APK:

- `python -m unittest discover -s tests -v`
- `python -m compileall main.py src tests`
- `buildozer android debug`
- `bash tools/stage_android_ffmpeg.sh`
- `python3 tools/verify_apk_16kb.py bin/downloadvisualalt-0.1.1-arm64-v8a_armeabi-v7a-debug.apk`
- Python validation that `assets/private.tar` contains both ABI copies of `ffmpeg.bin` and `ffprobe.bin`
- `aapt dump badging bin/downloadvisualalt-0.1.1-arm64-v8a_armeabi-v7a-debug.apk`

Manual spot checks also confirmed `0x4000` LOAD alignment for:

- `libSDL2.so`
- `libSDL2_image.so`
- `libSDL2_mixer.so`
- `libSDL2_ttf.so`
- `libmain.so`
- `libsqlite3.so`

## Device install

Only do this after the build and verification steps above are green.

At the moment, the remaining gap is device access: the APK is ready, but `adb devices -l` must list the phone before final MP3 download validation can be rerun.

On this workstation, if port `5037` is already occupied, use the Windows `adb.exe` client with `ADB_SERVER_PORT=5038`.

Example:

```powershell
$env:ADB_SERVER_PORT='5038'
& 'C:\platform-tools\adb.exe' devices -l
& 'C:\platform-tools\adb.exe' install -r .\bin\downloadvisualalt-0.1.1-arm64-v8a_armeabi-v7a-debug.apk
& 'C:\platform-tools\adb.exe' shell am start -W -n org.narumero.downloadvisualalt/org.kivy.android.PythonActivity
```

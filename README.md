# Narmer__kun-downloader

Desktop downloader with a separate Android/Kivy path for APK packaging.

## Current Android build

- APK: `bin/downloadvisualalt-0.1.1-arm64-v8a_armeabi-v7a-debug.apk`
- Package id: `org.narumero.downloadvisualalt`
- Launch activity: `org.kivy.android.PythonActivity`
- Android native arm64 libraries now verify with 16 KB ELF LOAD alignment, including `libSDL2.so`, `libSDL2_image.so`, `libSDL2_mixer.so`, `libSDL2_ttf.so`, `libmain.so`, and `libsqlite3.so`.
- The current APK also packages on-device `ffmpeg` and `ffprobe` binaries for `arm64-v8a` and `armeabi-v7a` inside `assets/private.tar`.

## What was fixed

- Android can now bundle `ffmpeg` and `ffprobe` into the APK, so the mobile UI can expose real `Audio only (.mp3)` conversion instead of only `.m4a` fallback.
- On Android, the bundled FFmpeg exposes MP3 encoding through `libshine`, and the app remaps yt-dlp's MP3 extractor accordingly at runtime.
- Android still falls back to direct or progressive formats when FFmpeg is not bundled.
- When FFmpeg is absent, Android exposes `Audio only` so audio downloads still work without MP3 conversion.
- That fallback still prefers direct `.m4a` audio when the source provides it for better playback, sharing, and media-library compatibility.
- The Android UI now stays centered on the core flow only: paste link, choose format, add to queue, tap `Download`, then review status, queue, and recent library.
- Shared TikTok links such as `vm.tiktok.com`, `vt.tiktok.com`, and `/t/...` now pass validation instead of being rejected as non-video links.
- For TikTok video downloads, the shared downloader logic now prefers non-`download*` extractor formats before falling back, which is a better no-watermark path than the earlier fixed-position delogo hack.
- Facebook links are no longer pre-rejected just because they are not `/videos/` or `/watch/`; reels, `story.php`, posts with attached video, and `fb.watch` links now reach the extractor normally.
- Instagram links are no longer pre-rejected based on a narrow path whitelist; posts, `reel`, `reels`, `tv`, stories, and app-redirected share links now reach the extractor normally.
- Finished downloads are exported to `/storage/emulated/0/Download/DownloadVisual` so they are visible in the phone Downloads app and file managers.
- Audio downloads are exported to `/storage/emulated/0/Music/DownloadVisual` and registered in Android's music library.
- The Buildozer build now uses a no-space WSL build directory so `python-for-android` does not fail on the Windows path.
- Cached `python-for-android` sources are patched before the build so both the regular linker path and the `ndk-build` SDL2 or sqlite3 path emit 16 KB aligned native libraries.
- Verification tooling was added so the built APK can be checked locally before any device install.
- A two-pass Android build script now stages the compiled `ffmpeg` binaries back into `android_bins/` and repackages the APK automatically.

## What was validated

- `python -m unittest discover -s tests -v`
- `python -m compileall main.py src tests`
- `buildozer android debug` in WSL/Ubuntu
- `bash tools/stage_android_ffmpeg.sh`
- `python` check that `assets/private.tar` contains `android_bins/arm64-v8a/ffmpeg.bin`, `android_bins/arm64-v8a/ffprobe.bin`, `android_bins/armeabi-v7a/ffmpeg.bin`, and `android_bins/armeabi-v7a/ffprobe.bin`
- `python3 tools/verify_apk_16kb.py bin/downloadvisualalt-0.1.1-arm64-v8a_armeabi-v7a-debug.apk`
- `aapt dump badging` on the generated APK
- Earlier device validation confirmed install and launch on a Pixel 8 Pro
- Earlier device validation confirmed download export in `/storage/emulated/0/Download/DownloadVisual`
- Earlier device validation confirmed audio export in `/storage/emulated/0/Music/DownloadVisual` and indexing by `content://media/external/audio/media`
- Final on-device MP3 validation is still pending the phone being visible to `adb` again

## Build notes

- Build Android from WSL/Ubuntu, not native PowerShell.
- This repo already pins Buildozer output to `/home/alosorio/apk-build-download-python-visual/.buildozer` because `python-for-android` rejects storage paths with spaces.
- On Oracle corporate network, make sure both `HTTP_PROXY` and `HTTPS_PROXY` are set before running Android tooling.
- For an MP3-ready APK, use `bash tools/build_android_mp3.sh`. The first pass compiles FFmpeg, the staging step copies the resulting binaries into `android_bins/`, and the second pass packages them into the APK.

## Visual mockups

- Web home mockup: `web_mockups/narmer_kun_home.html`
- Web downloading-state mockup: `web_mockups/narmer_kun_downloading.html`
- Android branding now follows the same `Narmer__kun-downloader` direction with a kawaii card layout and no extra navigation sections.

## Device step

The APK is ready for on-device install and final MP3 validation once `adb` sees the phone again.

If `adb` port `5037` is busy on this machine, use `ADB_SERVER_PORT=5038` with `C:\platform-tools\adb.exe`.

See `README_android.md` for the Android build workflow and `README_usage.md` for desktop usage.

import os
import sys
from pathlib import Path

SRC_DIR = Path(__file__).resolve().parent / "src"
if SRC_DIR.exists() and str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))


def _is_android_runtime() -> bool:
    return sys.platform == "android" or "ANDROID_ARGUMENT" in os.environ


def _configure_android_runtime() -> None:
    android_private = os.environ.get("ANDROID_PRIVATE")
    if not android_private:
        return

    kivy_home = Path(android_private) / "kivy_home"
    kivy_home.mkdir(parents=True, exist_ok=True)
    os.environ.setdefault("KIVY_HOME", str(kivy_home))


if __name__ == "__main__":
    if _is_android_runtime():
        _configure_android_runtime()
        import threading

        import ytdlp_updater

        ytdlp_cache = Path(os.environ.get("ANDROID_PRIVATE", str(Path.home()))) / "ytdlp"
        activated = ytdlp_updater.activate(ytdlp_cache)
        try:
            import yt_dlp.version
        except Exception:
            if not activated:
                raise
            # Broken download: fall back to the yt-dlp bundled in the APK.
            sys.path[:] = [p for p in sys.path if "ytdlp" not in Path(p).parts]
            for name in [m for m in sys.modules if m == "yt_dlp" or m.startswith("yt_dlp.")]:
                del sys.modules[name]
            for wheel in ytdlp_cache.glob(ytdlp_updater.WHEEL_GLOB):
                wheel.unlink(missing_ok=True)
            import yt_dlp.version

        threading.Thread(
            target=ytdlp_updater.update,
            args=(ytdlp_cache, yt_dlp.version.__version__),
            daemon=True,
        ).start()
        from android_app import DownloadAndroidApp

        DownloadAndroidApp().run()
    else:
        # Every [KATFILE]/[DIRECT]/... line also lands in app.log: a failed queue row
        # shows only the last error, the log shows why each step failed.
        class _Tee:
            def __init__(self, *streams):
                self.streams = [s for s in streams if s]

            def write(self, text):
                for stream in self.streams:
                    stream.write(text)
                    stream.flush()

            def flush(self):
                for stream in self.streams:
                    stream.flush()

        log = open(Path(__file__).resolve().parent / "app.log", "a", encoding="utf-8", errors="replace")  # ponytail: grows forever, truncate when it bothers
        sys.stdout, sys.stderr = _Tee(sys.stdout, log), _Tee(sys.stderr, log)
        from app import DownloadApp

        app = DownloadApp()
        app.mainloop()

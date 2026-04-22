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
        from android_app import DownloadAndroidApp

        DownloadAndroidApp().run()
    else:
        from app import DownloadApp

        app = DownloadApp()
        app.mainloop()

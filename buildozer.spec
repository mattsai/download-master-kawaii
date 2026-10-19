[app]
title = Download Visual
package.name = downloadvisualalt
package.domain = org.narumero

source.dir = .
source.include_exts = py,kv,json,bin,png,jpg,jpeg,version
source.exclude_dirs = __pycache__,downloads,.git,.venv,tests,leech_profile,vendor
source.exclude_patterns = *.apk,*.diff,*.pid,*.pyc,history.json,src/history.json,src/sess.txt

version = 0.1.1

requirements = python3,kivy,yt-dlp,certifi,ffmpeg,ffpyplayer_codecs

# Use repo-local recipe overrides so APK builds do not depend on patching cached
# python-for-android sources by hand.
p4a.local_recipes = ./p4a_recipes
p4a.hook = tools/p4a_vault_provider_hook.py

orientation = portrait
fullscreen = 0
icon.filename = ui_assets/app_icon.png
android.activity_launch_mode = singleTop
android.add_src = android_src
android.archs = arm64-v8a

android.permissions = INTERNET
android.accept_sdk_license = True

[buildozer]
build_dir = /home/alosorio/apk-build-download-python-visual/.buildozer
log_level = 2
warn_on_root = 1

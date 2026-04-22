param(
    [string]$PackageName = "org.narumero.downloadvisualalt",
    [string]$AdbPath = "C:\platform-tools\adb.exe"
)

$ErrorActionPreference = "Stop"

$repoRoot = Split-Path -Parent $PSScriptRoot
$workDir = Join-Path $repoRoot "device_patch"
$patchedPy = Join-Path $workDir "ffmpeg_android_libshine.py"
$patchedPyc = Join-Path $workDir "ffmpeg.pyc"
$deviceTemp = "/data/local/tmp/ffmpeg.pyc"
$targetPyc = "/data/user/0/$PackageName/files/app/_python_bundle/site-packages/yt_dlp/postprocessor/ffmpeg.pyc"
$backupPyc = "$targetPyc.bak"
$sourcePath = (& python -c "import importlib.util; print(importlib.util.find_spec('yt_dlp.postprocessor.ffmpeg').origin)" 2>$null)

if (-not $sourcePath) {
    throw "Could not locate yt_dlp.postprocessor.ffmpeg with the current Python environment."
}

New-Item -ItemType Directory -Force -Path $workDir | Out-Null

$patchScript = @'
from pathlib import Path
import py_compile

source = Path(r"__SOURCE_PATH__")
work_dir = Path(r"__WORK_DIR__")
patched_py = work_dir / "ffmpeg_android_libshine.py"
patched_pyc = work_dir / "ffmpeg.pyc"

text = source.read_text(encoding="utf-8")
old = "'mp3': ('mp3', 'libmp3lame', ())"
new = "'mp3': ('mp3', 'libshine', ())"
if old not in text:
    raise SystemExit("original MP3 encoder mapping not found")

patched_py.write_text(text.replace(old, new, 1), encoding="utf-8")
py_compile.compile(str(patched_py), cfile=str(patched_pyc), doraise=True)
print(patched_pyc)
'@.Replace("__WORK_DIR__", ($workDir -replace "\\", "\\")).Replace("__SOURCE_PATH__", ($sourcePath -replace "\\", "\\"))

$patchScript | py -3.11 -

& $AdbPath devices | Out-Null
& $AdbPath push $patchedPyc $deviceTemp | Out-Null
& $AdbPath shell am force-stop $PackageName | Out-Null
& $AdbPath shell "run-as $PackageName cp $targetPyc $backupPyc" | Out-Null
& $AdbPath shell "run-as $PackageName sh -c 'cat $deviceTemp > $targetPyc && chmod 600 $targetPyc'" | Out-Null

Write-Host "Patched MP3 encoder to libshine for $PackageName"

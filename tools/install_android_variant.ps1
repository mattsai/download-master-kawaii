param(
    [ValidateSet("private", "public")]
    [string]$Variant = $(if ($env:APP_VARIANT) { $env:APP_VARIANT } else { "private" }),
    [string]$AdbPath = "C:\platform-tools\adb.exe",
    [string]$AdbServerPort = "5038"
)

$repoRoot = Split-Path -Parent $PSScriptRoot
$apkPath = Join-Path $repoRoot "bin\downloadvisualalt-$Variant-latest.apk"

if (-not (Test-Path -LiteralPath $apkPath)) {
    throw "APK not found: $apkPath"
}

if (-not (Test-Path -LiteralPath $AdbPath)) {
    $resolvedAdb = Get-Command adb -ErrorAction SilentlyContinue
    if ($null -eq $resolvedAdb) {
        throw "adb not found. Connect the phone and install platform-tools or pass -AdbPath."
    }
    $AdbPath = $resolvedAdb.Source
}

$env:ADB_SERVER_PORT = $AdbServerPort

& $AdbPath devices -l
if ($LASTEXITCODE -ne 0) {
    throw "adb devices failed"
}

& $AdbPath install -r $apkPath
if ($LASTEXITCODE -ne 0) {
    throw "adb install failed"
}

Write-Host "Installed $Variant variant from $apkPath"

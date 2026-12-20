<#
.SYNOPSIS
  Builds "PhoneBotFarm Desktop", the Tauri desktop app, on this Windows PC and adds it to the Start menu.

.DESCRIPTION
    powershell -ExecutionPolicy Bypass -File desktop\build-windows.ps1 [-OutDir DIR] [-StartMenuDir DIR] [-NoShortcut] [-Start]

  Needs Rust (https://rustup.rs) and Microsoft's C++ build tools (Visual Studio Build Tools with "Desktop
  development with C++"). The first build downloads and compiles Tauri, which takes several minutes; later builds
  are quick. The app shows its window with WebView2, which comes with Windows 11 and with current Windows 10.

  Run as administrator (the installer does), the app goes in C:\Program Files\PhoneBotFarm Desktop and the shortcut
  in the Start menu for everyone. Run as an ordinary user, it goes in %LOCALAPPDATA%\Programs and that user's Start
  menu. Set PF_WINDOWS_INSTALLER_URL (or pass -InstallerUrl) to build an app whose "Update PhoneBotFarm" runs a
  different installer.
#>
param(
    [string]$OutDir = "",
    [string]$StartMenuDir = "",
    [switch]$NoShortcut,
    [switch]$Start,
    [string]$InstallerUrl = $env:PF_WINDOWS_INSTALLER_URL
)

$ErrorActionPreference = "Stop"
$Here = Split-Path -Parent $MyInvocation.MyCommand.Path
$Name = "PhoneBotFarm Desktop"
$Exe = "phonebotfarm-desktop.exe"

function Stop-Build([string]$Text) { Write-Host "error: $Text" -ForegroundColor Red; exit 1 }

# Runs a program with its output on screen. Cargo writes its progress to stderr, which must not count as a failure.
function Invoke-Tool {
    param([string]$Program, [string[]]$Arguments)
    $old = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    try { & $Program @Arguments } finally { $ErrorActionPreference = $old }
    if ($LASTEXITCODE -ne 0) { Stop-Build "'$Program $($Arguments -join ' ')' failed (exit code $LASTEXITCODE)." }
}

if ($PSVersionTable.PSEdition -eq "Core" -and -not $IsWindows) { Stop-Build "This script is for Windows." }
if ($InstallerUrl -and $InstallerUrl -notmatch '^https://') { Stop-Build "The installer address must start with https://" }

$isAdmin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole(
    [Security.Principal.WindowsBuiltInRole]::Administrator)
if (-not $OutDir) {
    if ($isAdmin) { $OutDir = Join-Path $env:ProgramFiles $Name } else { $OutDir = Join-Path $env:LOCALAPPDATA "Programs\$Name" }
}
if (-not $StartMenuDir) {
    if ($isAdmin) { $StartMenuDir = Join-Path $env:ProgramData "Microsoft\Windows\Start Menu\Programs" }
    else { $StartMenuDir = Join-Path $env:APPDATA "Microsoft\Windows\Start Menu\Programs" }
}

# Rust: on PATH, or where rustup puts it (a window opened before Rust was installed doesn't know yet).
$cargoBin = Join-Path $env:USERPROFILE ".cargo\bin"
if (-not (Get-Command cargo.exe -ErrorAction SilentlyContinue) -and (Test-Path (Join-Path $cargoBin "cargo.exe"))) {
    $env:Path = "$cargoBin;$env:Path"
}
if (-not (Get-Command cargo.exe -ErrorAction SilentlyContinue)) {
    Stop-Build "Rust isn't installed. Install it from https://rustup.rs (or: winget install Rustlang.Rustup), then run this script again."
}

# Microsoft's C++ tools: Rust links with them. Without them cargo's own message is hard to read.
# vswhere is the reliable way to ask. link.exe on PATH is only a fallback, and Git for Windows has an unrelated link.exe in usr\bin.
$vswhere = Join-Path ${env:ProgramFiles(x86)} "Microsoft Visual Studio\Installer\vswhere.exe"
$haveCpp = $false
if (Test-Path $vswhere) {
    $found = & $vswhere -products * -latest -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath
    $haveCpp = [bool]$found
}
if (-not $haveCpp) {
    $link = Get-Command link.exe -ErrorAction SilentlyContinue | Select-Object -First 1
    $haveCpp = [bool]($link -and $link.Source -notmatch '\\usr\\bin\\')
}
if (-not $haveCpp) {
    Stop-Build ("Microsoft's C++ build tools aren't installed. Install them with: winget install Microsoft.VisualStudio.2022.BuildTools " +
        "--override '--quiet --wait --add Microsoft.VisualStudio.Workload.VCTools --includeRecommended', then run this script again.")
}

# WebView2 shows the window. A warning, not an error: it may be there under a name this check does not look at.
$webview = $false
foreach ($key in @("HKLM:\SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}",
        "HKLM:\SOFTWARE\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}",
        "HKCU:\Software\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}")) {
    if ((Get-ItemProperty -Path $key -Name pv -ErrorAction SilentlyContinue).pv) { $webview = $true }
}
if (-not $webview) {
    Write-Host "warning: the Microsoft Edge WebView2 runtime wasn't found. The app needs it to show the dashboard:" -ForegroundColor Yellow
    Write-Host "         https://go.microsoft.com/fwlink/p/?LinkId=2124703" -ForegroundColor Yellow
}

# Build in a copy of this folder that belongs to you: the installer's copy is in Program Files, and the build writes
# files next to the sources (Tauri's generated permission schemas). The copy keeps the sources' timestamps, so a later
# build of unchanged sources doesn't compile them again.
$target = if ($env:PF_DESKTOP_TARGET) { $env:PF_DESKTOP_TARGET } else { Join-Path $env:LOCALAPPDATA "PhoneBotFarm-desktop-build" }
$work = Join-Path $target "src"
New-Item -ItemType Directory -Force -Path $work | Out-Null
robocopy $Here $work /MIR /XD target gen /NFL /NDL /NJH /NJS /NP | Out-Null
if ($LASTEXITCODE -gt 7) { Stop-Build "Couldn't copy the sources to $work (robocopy exit code $LASTEXITCODE)." }
$global:LASTEXITCODE = 0

Push-Location $work
try {
    $env:CARGO_TARGET_DIR = $target
    if ($InstallerUrl) { $env:PF_WINDOWS_INSTALLER_URL = $InstallerUrl }
    Invoke-Tool cargo.exe @("test", "--locked", "-p", "phonebotfarm-core")
    Invoke-Tool cargo.exe @("build", "--release", "--locked", "-p", "phonebotfarm-desktop", "--features", "custom-protocol")
} finally { Pop-Location }

$built = Join-Path $target "release\$Exe"
if (-not (Test-Path $built)) { Stop-Build "The build finished but $built isn't there." }

# Stop a running copy so its file can be replaced.
$dest = Join-Path $OutDir $Exe
foreach ($p in @(Get-Process -Name "phonebotfarm-desktop" -ErrorAction SilentlyContinue)) {
    try { $p.Kill(); $p.WaitForExit(10000) | Out-Null } catch { }
}
New-Item -ItemType Directory -Force -Path $OutDir | Out-Null
for ($try = 1; ; $try++) {
    try { Copy-Item -Force $built $dest; break }
    catch {
        # antivirus can hold a new file for a moment
        if ($try -ge 5) { Stop-Build "Couldn't put the app in $OutDir : $($_.Exception.Message)" }
        Start-Sleep -Seconds 2
    }
}

if (-not $NoShortcut) {
    New-Item -ItemType Directory -Force -Path $StartMenuDir | Out-Null
    $link = Join-Path $StartMenuDir "$Name.lnk"
    $shell = New-Object -ComObject WScript.Shell
    $shortcut = $shell.CreateShortcut($link)
    $shortcut.TargetPath = $dest
    $shortcut.WorkingDirectory = $OutDir
    $shortcut.IconLocation = "$dest,0"
    $shortcut.Description = "Tray icon and window for the PhoneBotFarm dashboard"
    $shortcut.Save()
}

Write-Host "Installed $dest"
if (-not $NoShortcut) { Write-Host "Start menu: $Name" }
if ($Start) { Start-Process -FilePath $dest -WorkingDirectory $OutDir }

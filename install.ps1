<#
PhoneBotFarm host installer for Windows 10 and 11

Sets up a Windows PC (a mini PC works well) as the host for the 10-phone test lab:
  adb from Google, Python automation env, pf-* commands, the PhoneBotFarm dashboard
  (port 8080, starts at boot without anyone logged in), Java and Maestro for UI tests,
  no-sleep power settings, Tailscale, and PhoneBotFarm Desktop (a tray icon and a window for
  the dashboard, built on this PC; Rust and Microsoft's C++ build tools are installed for it).
The Linux installer (install.sh) also sets up STF; on Windows the dashboard's Screen
page does that job. Nothing here needs WSL.

Run it in PowerShell opened with "Run as administrator", signed in as the account that
will own the lab:
  & ([scriptblock]::Create((irm https://raw.githubusercontent.com/migtam628/PhoneBotFarm/main/install.ps1)))
or from a copy of the repo:
  powershell -ExecutionPolicy Bypass -File .\install.ps1

Options go after either form, for example: -Phones 10 -Yes
It's safe to run again: finished steps are skipped and adb is updated to Google's latest.
Run it with -Help to see every option.
#>
[CmdletBinding()]
param(
    [int]$Phones = 10,
    [string]$AlertUrl = "",
    [string]$TailscaleAuthKey = $env:TS_AUTHKEY,
    [string]$ComputerName = "",
    [switch]$NoDashboard,
    [switch]$NoMaestro,
    [switch]$NoDesktop,
    [int]$DashboardPort = 8080,
    [string]$DashboardPassword = $env:PF_DASHBOARD_PASSWORD,
    [switch]$NoTailscale,
    [switch]$Yes,
    [switch]$DryRun,
    [switch]$Help
)

$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"   # the progress bar makes downloads many times slower
Set-StrictMode -Version 2.0

$RepoZip = "https://github.com/migtam628/PhoneBotFarm/archive/refs/heads/$(if ($env:PBF_BRANCH) { $env:PBF_BRANCH } else { 'main' }).zip"
$PtUrl = "https://dl.google.com/android/repository/platform-tools-latest-windows.zip"
# Maestro (UI tests). Pinned and checked: update all three together, and in install.sh and install-mac.sh.
$MaestroVersion = "2.13.0"
$MaestroUrl = "https://github.com/mobile-dev-inc/Maestro/releases/download/cli-$MaestroVersion/maestro.zip"
$MaestroSha256 = "ccc536679ed35e3a84b7e9e5c364f2371204c291fb331fec8c00e3e496dda5ff"
# scrcpy server (live screens): the jar the dashboard pushes to each phone. Pinned and checked: update all three
# installers together, and VERSION and JAR_SHA256 in dashboard/server/app/services/scrcpy_proto.py.
$ScrcpyVersion = "5.0.1"
$ScrcpyUrl = "https://github.com/Genymobile/scrcpy/releases/download/v5.0.1/scrcpy-server-v5.0.1"
$ScrcpySha256 = "764eb6f79811d5211fe9df341120882ba9994c7a61b897d7bf3fb662e53bc536"
$JavaUrl = "https://api.adoptium.net/v3/binary/latest/17/ga/windows/x64/jre/hotspot/normal/eclipse"
$PythonVersion = "3.12.10"
$PythonUrl = "https://www.python.org/ftp/python/$PythonVersion/python-$PythonVersion-amd64.exe"
# The desktop app is built here. Rust: rustup's own installer, checked against the checksum Rust publishes next to it.
# Microsoft's C++ build tools, which Rust links with: Microsoft's own installer (aka.ms is Microsoft's redirect), whose
# digital signature is checked. Both are only fetched when missing.
$RustupUrl = "https://static.rust-lang.org/rustup/dist/x86_64-pc-windows-msvc/rustup-init.exe"
$BuildToolsUrl = "https://aka.ms/vs/17/release/vs_BuildTools.exe"
$BuildToolsMinFreeGb = 12

$ProgDir = Join-Path $env:ProgramFiles "PhoneBotFarm"
$AppDir = Join-Path $ProgDir "app"
$BinDir = Join-Path $ProgDir "bin"
$PtDir = Join-Path $ProgDir "platform-tools"
$JavaDir = Join-Path $ProgDir "java"
$MaestroDir = Join-Path $ProgDir "maestro"
$DesktopDir = Join-Path $env:ProgramFiles "PhoneBotFarm Desktop"
$DataDir = Join-Path $env:ProgramData "PhoneBotFarm"
$Conf = Join-Path $DataDir "phonebotfarm.conf"
$StateDir = Join-Path $DataDir "state"
$LogDir = Join-Path $DataDir "logs"
$TaskName = "PhoneBotFarm Dashboard"
$Log = Join-Path $env:TEMP "phonebotfarm-install.log"
$Detail = "$Log.detail"

$script:Step = 0
$script:Total = 12
$script:Warnings = New-Object System.Collections.Generic.List[string]
$script:DashUrl = ""
$script:DashGenerated = ""
$script:Py = ""
$script:DesktopExe = ""
$script:DesktopWasRunning = $false
$script:Src = $AppDir
$script:Failed = $false

function Show-Usage {
    @"
PhoneBotFarm host installer for Windows

Usage: install.ps1 [options]

  -Phones N                number of phones in the lab (default 10)
  -AlertUrl URL            webhook for health alerts (n8n, a Telegram relay, ...)
  -TailscaleAuthKey K      join Tailscale without the browser login (or set TS_AUTHKEY)
  -ComputerName NAME       rename this PC (the guide uses pf-host; takes effect after a restart)
  -NoDashboard             skip the PhoneBotFarm dashboard
  -NoMaestro               skip Java and Maestro (UI test runs)
  -NoDesktop               skip PhoneBotFarm Desktop (tray icon and window for the dashboard; built here,
                           and Rust and Microsoft's C++ build tools are installed for it when missing)
  -DashboardPort N         port for the dashboard (default 8080)
  -DashboardPassword PW    set the dashboard password without asking (or set PF_DASHBOARD_PASSWORD)
  -NoTailscale             skip Tailscale
  -Yes                     don't ask any questions
  -DryRun                  show what would be done, change nothing
  -Help                    show this help
"@
}

# ------------------------------------------------------------------ output
function Write-Step([string]$text) {
    $script:Step++
    Write-Host ""
    Write-Host ("[{0}/{1}] {2}" -f $script:Step, $script:Total, $text) -ForegroundColor White
}
function Write-Info([string]$text) { Write-Host "      $text" }
function Write-Ok([string]$text) { Write-Host "   ok " -ForegroundColor Green -NoNewline; Write-Host " $text" }
function Write-Warn([string]$text) {
    Write-Host "   !  " -ForegroundColor Yellow -NoNewline; Write-Host " $text"
    $script:Warnings.Add($text)
}
function Stop-Install([string]$text) { throw $text }

# ------------------------------------------------------------------ helpers
function Show-Dry([string]$text) { Write-Host "      + $text" -ForegroundColor DarkGray }

# Run a program, its output going to the detail log. Stops the install if it fails.
function Invoke-Quiet {
    param([Parameter(Mandatory)][string]$Exe, [string[]]$Arguments = @(), [switch]$AllowFail)
    if ($DryRun) { Show-Dry "$Exe $($Arguments -join ' ')"; return 0 }
    Add-Content -Path $Detail -Value "> $Exe $($Arguments -join ' ')" -Encoding UTF8
    $old = $ErrorActionPreference
    $ErrorActionPreference = "Continue"   # a native program writing to stderr isn't an error by itself
    try {
        & $Exe @Arguments 2>&1 | ForEach-Object { "$_" } | Add-Content -Path $Detail -Encoding UTF8
        $code = $LASTEXITCODE
    } finally { $ErrorActionPreference = $old }
    if ($code -ne 0 -and -not $AllowFail) {
        Get-Content -Path $Detail -Tail 25 | ForEach-Object { Write-Host "      $_" -ForegroundColor DarkGray }
        Stop-Install "$(Split-Path $Exe -Leaf) failed (exit code $code)."
    }
    return $code
}

# Run a program and return its output (empty if it isn't there or fails).
function Get-Output {
    param([string]$Exe, [string[]]$Arguments = @())
    $old = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    try { return (& $Exe @Arguments 2>$null | Out-String).Trim() } catch { return "" } finally { $ErrorActionPreference = $old }
}

function Save-Text([string]$Path, [string]$Text) {
    if ($DryRun) { Show-Dry "write $Path"; return }
    New-Item -ItemType Directory -Force -Path (Split-Path $Path) | Out-Null
    [IO.File]::WriteAllText($Path, $Text, (New-Object Text.UTF8Encoding $false))
}

function Get-File([string]$Url, [string]$OutFile) {
    if ($DryRun) { Show-Dry "download $Url"; return }
    Invoke-WebRequest -Uri $Url -OutFile $OutFile -UseBasicParsing
}

# Unzip into a new folder and move its single top folder (or the folder named $Inner) to $Dest.
function Expand-To([string]$Zip, [string]$Dest, [string]$Inner = "") {
    if ($DryRun) { Show-Dry "unzip to $Dest"; return }
    $tmp = Join-Path $env:TEMP ("pf-unzip-" + [guid]::NewGuid().ToString("N"))
    Expand-Archive -Path $Zip -DestinationPath $tmp -Force
    if ($Inner) { $top = Join-Path $tmp $Inner } else { $top = (Get-ChildItem -Path $tmp -Directory | Select-Object -First 1).FullName }
    if (-not $top -or -not (Test-Path $top)) { Stop-Install "Unexpected contents in $Zip." }
    if (Test-Path $Dest) { Remove-Item -Recurse -Force -Path $Dest }
    New-Item -ItemType Directory -Force -Path (Split-Path $Dest) | Out-Null
    Move-Item -Path $top -Destination $Dest
    Remove-Item -Recurse -Force -Path $tmp
}

function Confirm-Step([string]$Question, [bool]$Default = $true) {
    if ($Yes -or -not [Environment]::UserInteractive) { return $Default }
    if ($Default) { $hint = "[Y/n]" } else { $hint = "[y/N]" }
    $ans = Read-Host "$Question $hint"
    if (-not $ans) { return $Default }
    return $ans -match '^(y|yes)$'
}

function Add-MachinePath([string]$Dir) {
    $path = [Environment]::GetEnvironmentVariable("Path", "Machine")
    if (($path -split ';') -notcontains $Dir) {
        if ($DryRun) { Show-Dry "add $Dir to PATH"; return }
        [Environment]::SetEnvironmentVariable("Path", ($path.TrimEnd(';') + ";" + $Dir), "Machine")
    }
    if (($env:Path -split ';') -notcontains $Dir) { $env:Path = $env:Path.TrimEnd(';') + ";" + $Dir }
}

# Stop programs started from a folder, so their files can be replaced.
function Stop-From([string]$Dir, [int]$Port = 0) {
    # Stops programs started from $Dir (and cmd windows running a script there), whatever
    # listens on $Port, and all their children: a venv's python.exe only launches the real
    # Python as a child, and that child keeps the dashboard folder open while it runs.
    if ($DryRun) { return }
    $all = @(Get-CimInstance Win32_Process -ErrorAction SilentlyContinue)
    $byId = @{}
    foreach ($p in $all) { $byId[[int]$p.ProcessId] = $p }
    $kill = @{}
    foreach ($p in $all) {
        $exe = [string]$p.ExecutablePath
        $line = [string]$p.CommandLine
        if ($exe.StartsWith($Dir, [StringComparison]::OrdinalIgnoreCase) -or
            ($p.Name -eq "cmd.exe" -and $line.IndexOf($Dir, [StringComparison]::OrdinalIgnoreCase) -ge 0)) {
            $kill[[int]$p.ProcessId] = $true
        }
    }
    if ($Port -gt 0) {
        Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue |
            ForEach-Object { $kill[[int]$_.OwningProcess] = $true }
    }
    do {
        $more = $false
        foreach ($p in $all) {
            $id = [int]$p.ProcessId
            $parent = $byId[[int]$p.ParentProcessId]
            # Started after its parent, so a reused process ID can't pull in a stranger.
            if (-not $kill.ContainsKey($id) -and $parent -and $kill.ContainsKey([int]$parent.ProcessId) -and
                $p.CreationDate -ge $parent.CreationDate) {
                $kill[$id] = $true
                $more = $true
            }
        }
    } while ($more)
    # Never this installer or the window that runs it.
    $id = $PID
    for ($hop = 0; $hop -lt 64 -and $id -and $byId.ContainsKey($id); $hop++) {
        $kill.Remove($id)
        $next = [int]$byId[$id].ParentProcessId
        if ($next -eq $id) { break }
        $id = $next
    }
    $ids = @($kill.Keys | Where-Object { $_ -gt 4 })
    if ($ids.Count -eq 0) { return }
    foreach ($i in $ids) { Stop-Process -Id $i -Force -ErrorAction SilentlyContinue }
    try { Wait-Process -Id $ids -Timeout 15 -ErrorAction SilentlyContinue } catch { }
}

function Get-LanIp {
    try {
        $route = Get-NetRoute -DestinationPrefix "0.0.0.0/0" -ErrorAction Stop | Sort-Object RouteMetric | Select-Object -First 1
        $ip = Get-NetIPAddress -InterfaceIndex $route.InterfaceIndex -AddressFamily IPv4 -ErrorAction Stop | Select-Object -First 1
        return $ip.IPAddress
    } catch { return "localhost" }
}

# ------------------------------------------------------------------ steps
function Test-Preflight {
    Write-Host "PhoneBotFarm host installer for Windows" -ForegroundColor White
    if ($env:OS -ne "Windows_NT") { Stop-Install "This installer is for Windows. On Ubuntu use install.sh; on macOS use install-mac.sh." }
    $me = [Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()
    if (-not $DryRun -and -not $me.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
        Stop-Install "Open PowerShell with 'Run as administrator' and run the installer again."
    }
    if ($Phones -lt 1) { Stop-Install "-Phones needs a number of 1 or more." }
    if ($DashboardPort -lt 1 -or $DashboardPort -gt 65535) { Stop-Install "-DashboardPort needs a port number." }
    if ($DashboardPassword -and $DashboardPassword.Length -lt 8) { Stop-Install "The dashboard password needs at least 8 characters." }
    $script:PfUser = $env:USERNAME
    $script:PfAccount = "$env:USERDOMAIN\$env:USERNAME"
    $script:PfHome = $env:USERPROFILE
    $script:PfDir = Join-Path $env:USERPROFILE "pf"
    $os = (Get-CimInstance Win32_OperatingSystem -ErrorAction SilentlyContinue)
    $osName = if ($os) { "$($os.Caption) $($os.Version)" } else { "Windows" }
    Write-Info "Lab user:  $script:PfAccount ($script:PfDir)"
    Write-Info "Phones:    $Phones"
    Write-Info "Host:      $env:COMPUTERNAME - $osName - $env:PROCESSOR_ARCHITECTURE"
    $inc = "adb, Python env, pf-* commands"
    if (-not $NoDashboard) { $inc += ", dashboard on port $DashboardPort with health checks" }
    if (-not $NoMaestro) { $inc += ", Maestro" }
    if (-not $NoDesktop -and -not $NoDashboard) { $inc += ", desktop app" }
    if (-not $NoTailscale) { $inc += ", Tailscale" }
    Write-Info "Includes:  $inc"
    if ($DryRun) { Write-Info "Dry run: nothing will be changed." }
    return (Confirm-Step "Continue?")
}

function Find-Python {
    $own = Join-Path $env:ProgramFiles "Python312\python.exe"
    if (Test-Path $own) { return $own }
    $launcher = Get-Command py.exe -ErrorAction SilentlyContinue
    if ($launcher) {
        $exe = Get-Output $launcher.Source @("-3.12", "-c", "import sys; print(sys.executable)")
        if ($exe -and (Test-Path $exe)) { return $exe }
    }
    return ""
}

function Install-PythonStep {
    Write-Step "Python $($PythonVersion.Substring(0, 4))"
    $script:Py = Find-Python
    if ($script:Py) { Write-Ok "Using $script:Py"; return }
    $tmp = Join-Path $env:TEMP "python-$PythonVersion-amd64.exe"
    Get-File $PythonUrl $tmp
    Write-Info "Installing Python for all users (a minute or two)..."
    Invoke-Quiet $tmp @("/quiet", "InstallAllUsers=1", "PrependPath=0", "Include_launcher=1", "Include_test=0",
        "TargetDir=$(Join-Path $env:ProgramFiles 'Python312')") | Out-Null
    if (-not $DryRun) { Remove-Item -Force $tmp -ErrorAction SilentlyContinue }
    $script:Py = Join-Path $env:ProgramFiles "Python312\python.exe"
    if (-not $DryRun -and -not (Test-Path $script:Py)) { Stop-Install "Python didn't install: $script:Py is missing." }
    Write-Ok "Python $PythonVersion in $(Split-Path $script:Py)"
}

function Install-SourceStep {
    Write-Step "PhoneBotFarm tools"
    $here = ""
    if ($PSScriptRoot -and (Test-Path (Join-Path $PSScriptRoot "host\bin\pf-status"))) { $here = $PSScriptRoot }
    $tmp = ""
    if (-not $here) {
        $tmp = Join-Path $env:TEMP ("pf-src-" + [guid]::NewGuid().ToString("N"))
        $zip = "$tmp.zip"
        Get-File $RepoZip $zip
        if (-not $DryRun) {
            Expand-Archive -Path $zip -DestinationPath $tmp -Force
            $here = (Get-ChildItem -Path $tmp -Directory | Select-Object -First 1).FullName
            Remove-Item -Force $zip
        }
    }
    if ($DryRun) { Show-Dry "copy the tools to $AppDir"; $script:Src = $here; return }
    # Stop the dashboard, so its files can be replaced. It starts again in the dashboard step.
    try { Stop-ScheduledTask -TaskName $TaskName -ErrorAction Stop } catch { }
    Stop-From (Join-Path $AppDir "dashboard") $DashboardPort
    Stop-From $PtDir  # the adb server outlives the dashboard that started it
    New-Item -ItemType Directory -Force -Path $AppDir, (Join-Path $AppDir "dashboard\web") | Out-Null
    foreach ($d in @("host", "windows", "dashboard\server", "dashboard\web\dist")) {
        $dest = Join-Path $AppDir $d
        for ($try = 1; (Test-Path $dest); $try++) {
            # Antivirus can hold a file for a moment after the program using it stops.
            try { Remove-Item -Recurse -Force -Path $dest -ErrorAction Stop }
            catch { if ($try -ge 5) { throw }; Start-Sleep -Seconds 2 }
        }
        Copy-Item -Recurse -Path (Join-Path $here $d) -Destination $dest
    }
    # The desktop app's sources (small), which the desktop step builds. Not the build output a build by hand leaves beside them.
    $deskSrc = Join-Path $here "desktop"
    if (Test-Path $deskSrc) {
        robocopy $deskSrc (Join-Path $AppDir "desktop") /MIR /XD target gen /NFL /NDL /NJH /NJS /NP | Out-Null
        if ($LASTEXITCODE -gt 7) { Write-Warn "Couldn't copy the desktop app's sources (robocopy exit code $LASTEXITCODE), so the desktop app can't be built." }
        $global:LASTEXITCODE = 0
    }
    Copy-Item -Force -Path (Join-Path $here "install.ps1") -Destination $AppDir
    $script:Src = $AppDir
    if ($tmp) { Remove-Item -Recurse -Force -Path $tmp; Write-Ok "Downloaded the tools to $AppDir" }
    else { Write-Ok "Copied the tools from $here to $AppDir" }
}

function Install-AdbStep {
    Write-Step "adb from Google's platform-tools"
    $adb = Join-Path $PtDir "adb.exe"
    if (Test-Path $adb) { Get-Output $adb @("kill-server") | Out-Null }
    Stop-From $PtDir
    $zip = Join-Path $env:TEMP "platform-tools.zip"
    Get-File $PtUrl $zip
    Expand-To $zip $PtDir "platform-tools"
    if (-not $DryRun) { Remove-Item -Force $zip }
    Add-MachinePath $PtDir
    if ($DryRun) { Write-Ok "adb would be installed in $PtDir" }
    else {
        $ver = (Get-Output $adb @("version")) -split "`n" | Where-Object { $_ -match '^Version' } | Select-Object -First 1
        Write-Ok "adb $(($ver -split ' ')[1]) in $PtDir (added to PATH)"
    }
    Write-Info "Only this adb is used. Two different adb versions knock every phone offline."
    $others = @(Get-Command adb.exe -All -ErrorAction SilentlyContinue | Where-Object { -not $_.Source.StartsWith($PtDir, [StringComparison]::OrdinalIgnoreCase) })
    if ($others.Count -gt 0) { Write-Warn "Another adb is on PATH ($($others[0].Source)). Remove it, or close the program that uses it, so only one adb runs." }
    Write-Info "Samsung phones need Samsung's USB driver: https://developer.samsung.com/android-usb-driver"
}

function Set-PowerStep {
    Write-Step "Power settings (never sleep, keep USB powered)"
    # The phones and the dashboard need the PC awake. The display may still turn off.
    Invoke-Quiet powercfg.exe @("/change", "standby-timeout-ac", "0") -AllowFail | Out-Null
    Invoke-Quiet powercfg.exe @("/change", "hibernate-timeout-ac", "0") -AllowFail | Out-Null
    Invoke-Quiet powercfg.exe @("/change", "monitor-timeout-ac", "10") -AllowFail | Out-Null
    Write-Ok "The PC won't sleep on mains power (the display turns off after 10 minutes)"
    # USB selective suspend powers down idle USB ports, which drops phones off adb.
    $usb = "2a737441-1930-4402-8d77-b2bebba308a3"; $suspend = "48e6b7a6-50f5-4782-a5d4-53bb8f07e226"
    $code = Invoke-Quiet powercfg.exe @("/setacvalueindex", "SCHEME_CURRENT", $usb, $suspend, "0") -AllowFail
    Invoke-Quiet powercfg.exe @("/setactive", "SCHEME_CURRENT") -AllowFail | Out-Null
    if ($code -eq 0) { Write-Ok "USB selective suspend is off" } else { Write-Info "Couldn't turn off USB selective suspend; do it in Power Options." }
    Write-Info "To start again by itself after a power cut, turn on 'Restore on AC power loss' in the PC's BIOS."
    if ($ComputerName -and $ComputerName -ne $env:COMPUTERNAME) {
        if ($DryRun) { Show-Dry "rename the PC to $ComputerName" }
        else { Rename-Computer -NewName $ComputerName -Force -WarningAction SilentlyContinue; Write-Ok "The PC will be called $ComputerName after a restart" }
    }
}

# sha256 of example run_all.py files shipped by older versions of the installers, unchanged.
$OldExamples = @("54343d93f72740f587266cf261bab079490b5e317382147c2d29901ea85a592f")

function Install-LabStep {
    Write-Step "Lab folder and Python automation"
    $d = $script:PfDir
    if (-not $DryRun) { New-Item -ItemType Directory -Force -Path (Join-Path $d "shots") | Out-Null }
    $csv = Join-Path $d "phones.csv"
    if (Test-Path $csv) { Write-Ok "Kept your phones.csv" }
    else { Save-Text $csv "label,serial,hub_port,notes`n"; Write-Ok "Created $csv (pf-map fills it in)" }
    $job = Join-Path $d "run_all.py"
    $example = Join-Path $script:Src "host\pf\run_all.py"
    if (-not (Test-Path $job)) {
        if (-not $DryRun) { Copy-Item $example $job }
        Write-Ok "Added the example job $job"
    } elseif ($OldExamples -contains (Get-FileHash -Algorithm SHA256 $job).Hash.ToLower()) {
        if (-not $DryRun) { Copy-Item -Force $job "$job.old"; Copy-Item -Force $example $job }
        Write-Ok "Updated the example run_all.py (it now runs only on the phones you pick; old copy in run_all.py.old)"
    } elseif (Select-String -Path $job -Pattern "PF_SERIALS" -Quiet) { Write-Ok "Kept your run_all.py" }
    else {
        Write-Ok "Kept your run_all.py"
        Write-Warn "Your run_all.py doesn't read PF_SERIALS, so the dashboard runs it on every phone. host/pf/run_all.py in the PhoneBotFarm repo shows how to pick phones."
    }
    $flows = Join-Path $d "flows"
    if (-not (Test-Path $flows)) {
        if (-not $DryRun) {
            New-Item -ItemType Directory -Force -Path $flows | Out-Null
            Copy-Item (Join-Path $script:Src "host\pf\flows\example_settings.yaml") $flows
        }
        Write-Ok "Added an example UI test: $flows\example_settings.yaml"
    }
    $venvPy = Join-Path $d "venv\Scripts\python.exe"
    if (-not (Test-Path $venvPy)) { Invoke-Quiet $script:Py @("-I", "-m", "venv", (Join-Path $d "venv")) | Out-Null }
    Invoke-Quiet $venvPy @("-I", "-m", "pip", "install", "-q", "-U", "pip", "uiautomator2", "adbutils") | Out-Null
    Write-Ok "Python env $d\venv with uiautomator2 and adbutils"
}

function Install-CommandsStep {
    Write-Step "pf-* commands and settings"
    if (-not $DryRun) { New-Item -ItemType Directory -Force -Path $BinDir | Out-Null }
    foreach ($f in Get-ChildItem -Path (Join-Path $script:Src "host\bin") -Filter "pf-*" -ErrorAction SilentlyContinue) {
        # A small launcher: the commands are Python and only need the standard library.
        $cmd = @("@echo off", "rem PhoneBotFarm $($f.Name) (see $AppDir\host\bin)",
                 "`"$script:Py`" `"$AppDir\host\bin\$($f.Name)`" %*") -join "`r`n"
        Save-Text (Join-Path $BinDir "$($f.Name).cmd") ($cmd + "`r`n")
    }
    Add-MachinePath $BinDir
    Write-Ok "Commands: pf-status, pf-map, pf-configure, pf-health, pf-run, pf-reboot-all, pf-dashboard-passwd"

    if (Test-Path $Conf) { Write-Ok "Kept your settings in $Conf" }
    else {
        Save-Text $Conf (@(
            "# PhoneBotFarm settings, read by the pf-* commands and the dashboard.",
            "PF_USER=$script:PfUser",
            "PF_DIR=`"$script:PfDir`"",
            "PF_EXPECTED=$Phones",
            "# Battery temperature limits in degrees C (guide: check at 40, unplug at 45).",
            "PF_TEMP_WARN=40",
            "PF_TEMP_UNPLUG=45",
            "# Webhook for pf-health alerts (n8n, a Telegram bot relay, ...). It gets a POST",
            "# with a form field `"text`". Leave empty for no alerts.",
            "ALERT_URL=`"`"") -join "`n")
        Write-Ok "Settings saved in $Conf"
    }
    if ($AlertUrl) {
        if ($AlertUrl -match '["`$\r\n]') { Stop-Install "The alert URL can't contain quotes or line breaks." }
        if (-not $DryRun) {
            $text = (Get-Content -Raw -Path $Conf) -replace '(?m)^ALERT_URL=.*$', "ALERT_URL=`"$AlertUrl`""
            Save-Text $Conf $text
        }
        Write-Ok "Alert webhook set"
    }
    # The lab user may change the settings (the dashboard's Settings page saves them).
    Invoke-Quiet icacls.exe @($DataDir, "/grant", "${script:PfAccount}:(OI)(CI)M") | Out-Null
}

function Install-MaestroStep {
    Write-Step "Maestro (UI test runs on the phones)"
    if ($NoMaestro) { Write-Info "Skipped (-NoMaestro)"; return }
    $java = Join-Path $JavaDir "bin\java.exe"
    if (Test-Path $java) { Write-Ok "Java 17 already in $JavaDir" }
    else {
        $zip = Join-Path $env:TEMP "temurin-jre17.zip"
        Get-File $JavaUrl $zip
        Expand-To $zip $JavaDir
        if (-not $DryRun) { Remove-Item -Force $zip }
        Write-Ok "Java 17 (Eclipse Temurin) in $JavaDir"
    }
    $verFile = Join-Path $MaestroDir "VERSION"
    if ((Test-Path $verFile) -and ((Get-Content -Raw $verFile).Trim() -eq $MaestroVersion)) {
        Write-Ok "Maestro $MaestroVersion already installed"
    } else {
        $zip = Join-Path $env:TEMP "maestro.zip"
        Get-File $MaestroUrl $zip
        if (-not $DryRun -and (Get-FileHash -Algorithm SHA256 $zip).Hash.ToLower() -ne $MaestroSha256) {
            Remove-Item -Force $zip
            Write-Warn "The Maestro download didn't match its checksum, so it wasn't installed. Run the installer again later."
            return
        }
        Expand-To $zip $MaestroDir "maestro"
        if (-not $DryRun) { Remove-Item -Force $zip }
        Save-Text $verFile "$MaestroVersion`n"
        Write-Ok "Maestro $MaestroVersion in $MaestroDir"
    }
    # A maestro command for your own use, with this Java (the dashboard starts Java itself).
    Save-Text (Join-Path $BinDir "maestro.cmd") ((@("@echo off", "setlocal", "set `"JAVA_HOME=$JavaDir`"",
        "call `"$MaestroDir\bin\maestro.bat`" %*") -join "`r`n") + "`r`n")
    Write-Info "Put your test flows in $script:PfDir\flows, or upload them on the dashboard's Tests page."
}

# The password goes in an environment variable, not a pipe: Windows PowerShell re-encodes
# text it pipes to a program, so the saved password wouldn't match the one typed.
function Invoke-DashAuth([string[]]$Arguments, $Password = $null) {
    $py = Join-Path $AppDir "dashboard\venv\Scripts\python.exe"
    $old = $env:PYTHONPATH
    $env:PYTHONPATH = Join-Path $AppDir "dashboard\server"
    if ($null -ne $Password) { $env:PF_NEW_DASHBOARD_PASSWORD = $Password }
    # Start in the dashboard's own folder: python -m looks in the current folder before PYTHONPATH, and the
    # installer may be started from a folder that has an app.py of its own.
    $pushed = $false
    try {
        Push-Location $env:PYTHONPATH
        $pushed = $true
        & $py -m app.auth @Arguments | Out-Null
        return $LASTEXITCODE
    } finally {
        if ($pushed) { Pop-Location }
        $env:PYTHONPATH = $old
        Remove-Item Env:\PF_NEW_DASHBOARD_PASSWORD -ErrorAction SilentlyContinue
    }
}

function Install-DashboardStep {
    Write-Step "PhoneBotFarm dashboard (control the lab from a browser)"
    if ($NoDashboard) {
        Write-Info "Skipped (-NoDashboard)"
        Write-Warn "Without the dashboard nothing runs the 10-minute health check on Windows. Run pf-health yourself, or from Task Scheduler."
        return
    }
    $dash = Join-Path $AppDir "dashboard"
    $venv = Join-Path $dash "venv"
    $py = Join-Path $venv "Scripts\python.exe"
    if (-not (Test-Path $py)) { Invoke-Quiet $script:Py @("-I", "-m", "venv", $venv) | Out-Null }
    Invoke-Quiet $py @("-I", "-m", "pip", "install", "-q", "-U", "pip") | Out-Null
    Invoke-Quiet $py @("-I", "-m", "pip", "install", "-q", "-r", (Join-Path $dash "server\requirements.txt")) | Out-Null
    Write-Ok "Python packages for the dashboard in $venv"

    # Private state (password hash, sessions, job logs) belongs to the lab user only.
    if (-not $DryRun) { New-Item -ItemType Directory -Force -Path $StateDir, $LogDir | Out-Null }
    Invoke-Quiet icacls.exe @($StateDir, "/inheritance:r", "/grant:r",
        "${script:PfAccount}:(OI)(CI)F", "*S-1-5-18:(OI)(CI)F", "*S-1-5-32-544:(OI)(CI)F") | Out-Null
    Write-Ok "Private data in $StateDir (only you, SYSTEM and administrators can read it)"

    if ($DryRun) { Show-Dry "set the dashboard password" }
    elseif ((Invoke-DashAuth @("has-password")) -eq 0) {
        if ($DashboardPassword) { Invoke-DashAuth @("set-password") $DashboardPassword | Out-Null; Write-Ok "Dashboard password changed" }
        else { Write-Ok "Kept your dashboard password (reset it with pf-dashboard-passwd in an administrator window)" }
    } else {
        $pw = $DashboardPassword
        if (-not $pw -and -not $Yes -and [Environment]::UserInteractive) {
            while ($true) {
                $a = Read-Host "      Choose a dashboard password (8+ characters)" -AsSecureString
                $b = Read-Host "      Type it again" -AsSecureString
                $pa = [Runtime.InteropServices.Marshal]::PtrToStringBSTR([Runtime.InteropServices.Marshal]::SecureStringToBSTR($a))
                $pb = [Runtime.InteropServices.Marshal]::PtrToStringBSTR([Runtime.InteropServices.Marshal]::SecureStringToBSTR($b))
                if ($pa.Length -lt 8) { Write-Info "Too short, try again." }
                elseif ($pa -ne $pb) { Write-Info "They don't match, try again." }
                else { $pw = $pa; break }
            }
        }
        if (-not $pw) {
            $pw = Get-Output $script:Py @("-I", "-c", "import secrets; print(secrets.token_urlsafe(12))")
            $script:DashGenerated = $pw
        }
        if ((Invoke-DashAuth @("set-password") $pw) -ne 0) { Stop-Install "Couldn't set the dashboard password." }
        if ($script:DashGenerated) { Write-Ok "Dashboard password set (a random one, shown at the end)" } else { Write-Ok "Dashboard password set" }
    }

    # A launcher that keeps a log (a scheduled task's own output goes nowhere).
    $logFile = Join-Path $LogDir "dashboard.log"
    Save-Text (Join-Path $dash "run-dashboard.cmd") ((@(
        "@echo off",
        "rem Started at boot by the '$TaskName' scheduled task.",
        "rem It works from the state folder, not the program folder: everything it starts (the adb",
        "rem server keeps running) inherits that, and Windows won't replace a folder a program is in.",
        "cd /d `"$StateDir`"",
        "if exist `"$logFile`" for %%F in (`"$logFile`") do if %%~zF GTR 10485760 move /y `"$logFile`" `"$logFile.old`" >nul",
        "`"$py`" -P -m uvicorn app.main:app --app-dir `"$dash\server`" --host 0.0.0.0 --port $DashboardPort --no-server-header --log-level warning >> `"$logFile`" 2>&1"
    ) -join "`r`n") + "`r`n")

    # Starts at boot as the lab user, with nobody logged in, and comes back if it stops.
    if ($DryRun) { Show-Dry "register the scheduled task '$TaskName'" }
    else {
        Stop-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
        Stop-From $dash $DashboardPort
        $action = New-ScheduledTaskAction -Execute "$env:SystemRoot\System32\cmd.exe" -Argument "/c `"`"$dash\run-dashboard.cmd`"`""
        $trigger = New-ScheduledTaskTrigger -AtStartup
        $principal = New-ScheduledTaskPrincipal -UserId $script:PfAccount -LogonType S4U -RunLevel Limited
        $settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable `
            -ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 999 -RestartInterval (New-TimeSpan -Minutes 1) -MultipleInstances IgnoreNew
        Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger -Principal $principal -Settings $settings `
            -Description "PhoneBotFarm dashboard on port $DashboardPort" -Force | Out-Null
        Start-ScheduledTask -TaskName $TaskName
    }
    Write-Ok "Dashboard running on port $DashboardPort; it starts at boot (log: $logFile)"

    # Allow the port on home/work networks, and from Tailscale on any network.
    if (-not $DryRun) {
        Remove-NetFirewallRule -Name "PhoneBotFarm-Dashboard", "PhoneBotFarm-Dashboard-Tailscale" -ErrorAction SilentlyContinue
        New-NetFirewallRule -Name "PhoneBotFarm-Dashboard" -DisplayName "PhoneBotFarm dashboard" -Direction Inbound -Action Allow `
            -Protocol TCP -LocalPort $DashboardPort -Profile Private, Domain | Out-Null
        New-NetFirewallRule -Name "PhoneBotFarm-Dashboard-Tailscale" -DisplayName "PhoneBotFarm dashboard (Tailscale)" -Direction Inbound `
            -Action Allow -Protocol TCP -LocalPort $DashboardPort -RemoteAddress "100.64.0.0/10" -Profile Any | Out-Null
        $public = @(Get-NetConnectionProfile -ErrorAction SilentlyContinue | Where-Object { $_.NetworkCategory -eq "Public" -and $_.InterfaceAlias -notmatch "Tailscale" })
        if ($public.Count -gt 0) {
            Write-Warn "Your network '$($public[0].Name)' is set to Public, so other PCs on the LAN can't open the dashboard. If it's your own network: Set-NetConnectionProfile -InterfaceAlias '$($public[0].InterfaceAlias)' -NetworkCategory Private"
        }
    }
    Write-Ok "Allowed through Windows Firewall (private networks and Tailscale)"
    $script:DashUrl = "http://$(Get-LanIp):$DashboardPort"
    Write-Info "Open it on your LAN or over Tailscale only. Never port-forward it."
}

function Install-ScrcpyStep {
    Write-Step "Live screens (the scrcpy server the dashboard sends to each phone)"
    if ($NoDashboard) { Write-Info "Skipped (-NoDashboard)"; return }
    $jar = Join-Path $StateDir "scrcpy-server-$ScrcpyVersion.jar"
    if (-not $DryRun -and (Test-Path $jar) -and ((Get-FileHash -Algorithm SHA256 $jar).Hash.ToLower() -eq $ScrcpySha256)) {
        Write-Ok "scrcpy server $ScrcpyVersion already in place"
        return
    }
    $tmp = Join-Path ([IO.Path]::GetTempPath()) ("scrcpy-server-" + [guid]::NewGuid().ToString("N") + ".jar")
    Get-File $ScrcpyUrl $tmp
    if (-not $DryRun) {
        if ((Get-FileHash -Algorithm SHA256 $tmp).Hash.ToLower() -ne $ScrcpySha256) {
            Remove-Item -Force $tmp -ErrorAction SilentlyContinue
            Stop-Install "The scrcpy server download didn't match its checksum, so it wasn't installed. Run the installer again; if it keeps failing, the pinned file has changed upstream."
        }
        # Copy rather than move, so the file takes the state folder's private permissions, not the temp folder's.
        Copy-Item -Force $tmp "$jar.new"
        Move-Item -Force "$jar.new" $jar
        Remove-Item -Force $tmp -ErrorAction SilentlyContinue
    }
    Write-Ok "scrcpy server $ScrcpyVersion in $StateDir"
}

# ------------------------------------------------------------------ desktop app
# Microsoft's C++ tools, which Rust links with. vswhere is the reliable way to ask; link.exe on PATH is only a fallback, and
# Git for Windows has an unrelated link.exe in usr\bin, so that one doesn't count.
function Test-CppTools {
    $vswhere = Join-Path ${env:ProgramFiles(x86)} "Microsoft Visual Studio\Installer\vswhere.exe"
    if (Test-Path $vswhere) {
        $found = & $vswhere -products * -latest -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath
        if ($found) { return $true }
    }
    $link = Get-Command link.exe -ErrorAction SilentlyContinue | Select-Object -First 1
    return [bool]($link -and $link.Source -notmatch '\\usr\\bin\\')
}

# Rust, on PATH or where rustup puts it (a window opened before Rust was installed doesn't know yet).
function Test-Cargo {
    if (Get-Command cargo.exe -ErrorAction SilentlyContinue) { return $true }
    return (Test-Path (Join-Path $env:USERPROFILE ".cargo\bin\cargo.exe"))
}

# Rust's installer, downloaded and checked against the checksum Rust publishes next to it. Returns its path, or $null
# (after saying why) when it can't be had or doesn't match. Nothing is run here.
function Get-RustupInstaller {
    $exe = Join-Path ([IO.Path]::GetTempPath()) ("rustup-init-" + [guid]::NewGuid().ToString("N") + ".exe")
    try {
        Invoke-WebRequest -Uri $RustupUrl -OutFile $exe -UseBasicParsing
        $published = (Invoke-WebRequest -Uri "$RustupUrl.sha256" -UseBasicParsing).Content
    } catch {
        Remove-Item -Force $exe -ErrorAction SilentlyContinue
        Write-Warn "Couldn't download Rust's installer, so the desktop app wasn't built. Run this installer again when you're online."
        return $null
    }
    if ($published -is [byte[]]) { $published = [Text.Encoding]::ASCII.GetString($published) }
    $want = ([string]$published).Trim() -split '\s+' | Select-Object -First 1
    $got = (Get-FileHash -Algorithm SHA256 -Path $exe).Hash
    if ($want -notmatch '^[0-9a-fA-F]{64}$' -or $got -ne $want) {
        Remove-Item -Force $exe -ErrorAction SilentlyContinue
        Write-Warn "Rust's installer didn't match the checksum Rust publishes for it, so it was not run and the desktop app wasn't built."
        return $null
    }
    return $exe
}

# Microsoft's installer for the C++ build tools, downloaded and checked: it must carry a valid digital signature from Microsoft.
# Returns its path, or $null (after saying why). Nothing is run here.
function Get-BuildToolsInstaller {
    $exe = Join-Path ([IO.Path]::GetTempPath()) ("vs_BuildTools-" + [guid]::NewGuid().ToString("N") + ".exe")
    try { Invoke-WebRequest -Uri $BuildToolsUrl -OutFile $exe -UseBasicParsing }
    catch {
        Remove-Item -Force $exe -ErrorAction SilentlyContinue
        Write-Warn "Couldn't download Microsoft's C++ build tools installer, so the desktop app wasn't built. Run this installer again when you're online."
        return $null
    }
    $sig = Get-AuthenticodeSignature -FilePath $exe
    if ($sig.Status -ne "Valid" -or -not $sig.SignerCertificate -or $sig.SignerCertificate.Subject -notmatch 'O=Microsoft Corporation') {
        Remove-Item -Force $exe -ErrorAction SilentlyContinue
        Write-Warn "The C++ build tools installer wasn't signed by Microsoft, so it was not run and the desktop app wasn't built."
        return $null
    }
    return $exe
}

function Install-CppTools {
    $drive = $env:SystemDrive.TrimEnd(':')
    $freeGb = [math]::Round((Get-PSDrive -Name $drive).Free / 1GB, 1)
    if ($freeGb -lt $BuildToolsMinFreeGb) {
        Write-Warn "The C++ build tools need about $BuildToolsMinFreeGb GB free on ${drive}: and there is $freeGb GB, so the desktop app wasn't built. Free some space and run this installer again (or skip the app with -NoDesktop)."
        return $false
    }
    Write-Info "Installing Microsoft's C++ build tools (one time, a few GB, 10 to 20 minutes): Rust links the app with them."
    $exe = Get-BuildToolsInstaller
    if (-not $exe) { return $false }
    $arguments = @("--quiet", "--wait", "--norestart", "--nocache", "--add", "Microsoft.VisualStudio.Workload.VCTools", "--includeRecommended")
    Add-Content -Path $Detail -Value "> $exe $($arguments -join ' ')" -Encoding UTF8
    # Start-Process, not &: the installer is a window program, which & doesn't wait for.
    $code = (Start-Process -FilePath $exe -ArgumentList $arguments -Wait -PassThru).ExitCode
    Add-Content -Path $Detail -Value "exit code $code" -Encoding UTF8
    Remove-Item -Force $exe -ErrorAction SilentlyContinue
    # 3010 means "done, restart when convenient"; what counts is whether the tools are there.
    if (-not (Test-CppTools)) {
        Write-Warn "Microsoft's C++ build tools didn't install (exit code $code), so the desktop app wasn't built. Details: $Detail"
        return $false
    }
    Write-Ok "Installed Microsoft's C++ build tools"
    return $true
}

function Install-Rust {
    Write-Info "Installing Rust (one time, into ~\.cargo): it builds the desktop app."
    $exe = Get-RustupInstaller
    if (-not $exe) { return $false }
    # --no-modify-path: the build script finds ~\.cargo\bin by itself, so PATH is left alone.
    $code = Invoke-Quiet -Exe $exe -Arguments @("-y", "--profile", "minimal", "--no-modify-path") -AllowFail
    Remove-Item -Force $exe -ErrorAction SilentlyContinue
    if ($code -ne 0 -or -not (Test-Cargo)) {
        Write-Warn "Rust didn't install, so the desktop app wasn't built. Details: $Detail"
        return $false
    }
    Write-Ok "Installed Rust in ~\.cargo"
    return $true
}

# PhoneBotFarm Desktop: the Tauri app with the tray icon and a window for the dashboard, built on this PC from the same
# sources as the dashboard, so one run of this installer updates both. It goes in Program Files with a Start menu entry for
# everyone. A failure here is a warning: the dashboard is already installed.
function Install-DesktopStep {
    Write-Step "PhoneBotFarm Desktop app (tray icon and window for the dashboard)"
    if ($NoDesktop) { Write-Info "Skipped (-NoDesktop)"; return }
    if ($NoDashboard) { Write-Info "Skipped (it shows the dashboard, and -NoDashboard skipped that)"; return }
    if ($DryRun) {
        Show-Dry "install Rust and Microsoft's C++ build tools if they are missing (checked before they run)"
        Show-Dry "build the desktop app with desktop\build-windows.ps1 into $DesktopDir and add it to the Start menu"
        return
    }
    $arch = if ($env:PROCESSOR_ARCHITEW6432) { $env:PROCESSOR_ARCHITEW6432 } else { $env:PROCESSOR_ARCHITECTURE }
    if ($arch -ne "AMD64") {
        Write-Warn "The desktop app is only built for 64-bit Intel/AMD PCs so far ($arch isn't supported), so it wasn't built. Use -NoDesktop to skip this step."
        return
    }
    $build = Join-Path $script:Src "desktop\build-windows.ps1"
    if (-not (Test-Path $build)) { Write-Warn "The desktop app's build script is missing from $script:Src\desktop, so the app wasn't built."; return }

    $haveCpp = Test-CppTools
    $haveRust = Test-Cargo
    if (-not $haveCpp -or -not $haveRust) {
        $missing = @(); if (-not $haveCpp) { $missing += "Microsoft's C++ build tools (a few GB)" }; if (-not $haveRust) { $missing += "Rust" }
        if (-not (Confirm-Step "The desktop app is built on this PC, which needs $($missing -join ' and '). Install $(if ($missing.Count -gt 1) { 'them' } else { 'it' }) now?")) {
            Write-Info "Skipped. Run this installer again when you want the app (or use -NoDesktop to stop being asked)."
            return
        }
    }
    if (-not $haveCpp -and -not (Install-CppTools)) { return }
    if (-not $haveRust -and -not (Install-Rust)) { return }

    $script:DesktopWasRunning = [bool](Get-Process -Name "phonebotfarm-desktop" -ErrorAction SilentlyContinue)
    Write-Info "Building it from this version's sources (the first build takes several minutes, later ones are quick)..."
    $code = Invoke-Quiet -Exe "powershell.exe" -Arguments @("-NoProfile", "-ExecutionPolicy", "Bypass", "-File", $build, "-OutDir", $DesktopDir) -AllowFail
    $exe = Join-Path $DesktopDir "phonebotfarm-desktop.exe"
    if ($code -ne 0 -or -not (Test-Path $exe)) {
        Write-Warn "The desktop app didn't build (the dashboard is not affected). Details: $Detail"
        return
    }
    $script:DesktopExe = $exe
    Write-Ok "Installed ${exe}: a tray icon and a window for the dashboard (Start menu > PhoneBotFarm Desktop)"
    if ($script:DesktopWasRunning) { Write-Info "It was closed so it could be updated. Open it again from the Start menu." }
}

function Get-TailscaleExe {
    $exe = Join-Path $env:ProgramFiles "Tailscale\tailscale.exe"
    if (Test-Path $exe) { return $exe }
    return ""
}

function Install-TailscaleStep {
    Write-Step "Tailscale (remote access without opening ports)"
    if ($NoTailscale) { Write-Info "Skipped (-NoTailscale)"; return }
    $ts = Get-TailscaleExe
    if ($ts) { Write-Ok "Already installed" }
    elseif (Get-Command winget.exe -ErrorAction SilentlyContinue) {
        Invoke-Quiet winget.exe @("install", "--id", "Tailscale.Tailscale", "-e", "--silent",
            "--accept-package-agreements", "--accept-source-agreements") -AllowFail | Out-Null
        $ts = Get-TailscaleExe
        if ($ts -or $DryRun) { Write-Ok "Installed" } else { Write-Warn "Tailscale didn't install. Get it from https://tailscale.com/download/windows" }
    } else {
        Write-Warn "winget isn't available, so Tailscale wasn't installed. Get it from https://tailscale.com/download/windows"
    }
    if (-not $ts -or $DryRun) { return }
    # Unattended: it stays connected when nobody is logged in.
    if ($TailscaleAuthKey) {
        Invoke-Quiet $ts @("up", "--unattended", "--authkey", $TailscaleAuthKey) | Out-Null
        Write-Ok "Joined your tailnet"
    } elseif ((Get-Output $ts @("ip", "-4"))) {
        Write-Ok "Connected as $(((Get-Output $ts @('ip', '-4')) -split "`n")[0])"
        Invoke-Quiet $ts @("set", "--unattended") -AllowFail | Out-Null
    } else {
        Write-Info "To connect it, run: tailscale up --unattended   (then open the link it prints)"
    }
    Enable-TailscaleHttps $ts
}

# Live video is fastest on an https page (plain http works, with a little more delay). Tailscale Serve gives the dashboard one (https://<this PC>.<your
# tailnet>.ts.net, reachable by your tailnet only). If the tailnet hasn't turned HTTPS on yet the command can wait
# for that, so it gets half a minute and a failure is a warning, not an error.
function Enable-TailscaleHttps([string]$ts) {
    if ($NoDashboard) { return }
    if ($DryRun) { Show-Dry "tailscale serve --bg $DashboardPort"; return }
    if (Get-Output $ts @("ip", "-4")) {
        $out = Join-Path $env:TEMP "pf-tailscale-serve.txt"
        $p = Start-Process -FilePath $ts -ArgumentList @("serve", "--bg", "$DashboardPort") -PassThru -WindowStyle Hidden `
            -RedirectStandardOutput $out -RedirectStandardError "$out.err"
        $null = $p.Handle   # keeps the exit code readable once the process ends
        if (-not $p.WaitForExit(30000)) { try { $p.Kill() } catch { } }
        $p.WaitForExit()
        if ($p.ExitCode -eq 0) {
            $url = ((Get-Output $ts @("serve", "status")) -split "`n" | Where-Object { $_ -match "^https://" } | Select-Object -First 1)
            if ($url) { $url = ($url -split "\s+")[0] } else { $url = "see: tailscale serve status" }
            Write-Ok "https address for live video: $url"
        } else {
            Write-Warn "Tailscale couldn't set up the https address yet. Turn on HTTPS certificates (see below), then run: tailscale serve --bg $DashboardPort"
        }
    } else {
        Write-Info "Once Tailscale is connected, run: tailscale serve --bg $DashboardPort   (the https address, for the fastest live video)"
    }
    Write-Info "One time, in your Tailscale admin console (https://login.tailscale.com/admin/dns): turn on HTTPS Certificates."
    Write-Info "Without https live video still works, with a little more delay. pf-view gives full speed from a computer next to the farm."
}

function Test-InstallStep {
    Write-Step "Checking the install"
    if ($DryRun) { Write-Info "Skipped in a dry run"; return }
    $adb = Join-Path $PtDir "adb.exe"
    $ver = (Get-Output $adb @("version")) -split "`n" | Where-Object { $_ -match '^Version' } | Select-Object -First 1
    if ($ver) { Write-Ok "adb $(($ver -split ' ')[1])" } else { Write-Warn "adb doesn't run" }
    $old = $ErrorActionPreference; $ErrorActionPreference = "Continue"
    & (Join-Path $BinDir "pf-status.cmd") --help *> $null; $code = $LASTEXITCODE
    $ErrorActionPreference = $old
    if ($code -eq 0) { Write-Ok "pf-* commands run" } else { Write-Warn "pf-status doesn't run: $script:Py" }
    $labPy = Join-Path $script:PfDir "venv\Scripts\python.exe"
    if ((Get-Output $labPy @("-I", "-c", "import uiautomator2; print('ok')")) -eq "ok") { Write-Ok "Python automation env works" }
    else { Write-Warn "Python env problem: $script:PfDir\venv" }
    if (-not $NoDashboard) {
        $up = $false
        for ($i = 0; $i -lt 20 -and -not $up; $i++) {
            try { Invoke-WebRequest -Uri "http://127.0.0.1:$DashboardPort/api/session" -UseBasicParsing -TimeoutSec 2 | Out-Null; $up = $true }
            catch { Start-Sleep -Seconds 1 }
        }
        if ($up) { Write-Ok "Dashboard answers on port $DashboardPort" }
        else { Write-Warn "The dashboard isn't answering. See: $(Join-Path $LogDir 'dashboard.log')" }
    }
    if (-not $NoMaestro -and (Test-Path (Join-Path $MaestroDir "bin\maestro.bat"))) {
        $env:MAESTRO_CLI_NO_ANALYTICS = "1"; $env:MAESTRO_CLI_ANALYSIS_NOTIFICATION_DISABLED = "true"
        $mv = ((Get-Output (Join-Path $BinDir "maestro.cmd") @("--version")) -split "`n" | Select-Object -Last 1).Trim()
        if ($mv) { Write-Ok "Maestro $mv runs" } else { Write-Warn "Maestro doesn't run. Check Java: $JavaDir\bin\java.exe -version" }
    }
    $n = @((Get-Output $adb @("devices")) -split "`n" | Select-Object -Skip 1 | Where-Object { $_ -match "\sdevice\s*$" }).Count
    Write-Info "Phones connected and authorized right now: $n of $Phones"
}

function Show-Summary {
    Write-Host ""
    Write-Host "Done. " -ForegroundColor White -NoNewline
    if ($script:Warnings.Count -eq 0) { Write-Host "No problems." }
    else {
        Write-Host "$($script:Warnings.Count) thing(s) to look at:"
        foreach ($w in $script:Warnings) { Write-Host "   !  " -ForegroundColor Yellow -NoNewline; Write-Host " $w" }
    }
    Write-Host ""
    Write-Host "Next steps" -ForegroundColor White
    Write-Host @"
  1. On each phone, do guide section 7.1 by hand: Battery protection 80%, no
     screen lock, Developer options, USB debugging + "Disable adb authorization
     timeout", auto updates off. Plug it in and tap "Always allow".
  2. Open a new PowerShell window (so it sees the new PATH), then:
     pf-map         match serials to hub ports (writes ~\pf\phones.csv)
  3. pf-configure   apply animations off, dark mode, 2-minute timeout to all
  4. pf-status      every phone should say "device"
"@
    if ($script:DesktopExe) {
        Write-Host "  Desktop app:   Start menu > PhoneBotFarm Desktop (a phone icon by the clock; it may be under the ^ arrow)"
    }
    if ($script:DashUrl) {
        Write-Host "  Dashboard:     $script:DashUrl"
        $ts = Get-TailscaleExe
        if ($ts) {
            $tip = ((Get-Output $ts @("ip", "-4")) -split "`n")[0]
            if ($tip) { Write-Host "                 http://${tip}:$DashboardPort  (over Tailscale)" }
        }
        if ($script:DashGenerated) { Write-Host "  Password:      $script:DashGenerated   (change it on the Settings page or with pf-dashboard-passwd as administrator)" }
    }
    Write-Host "  Settings:      $Conf"
    Write-Host "  Logs:          $Log (summary), $Detail (full command output)"
    Write-Host "  Windows Update can restart the PC during a test run: set Active hours in Settings > Windows Update."
}

# ------------------------------------------------------------------ main
# No `exit` here: run as a script block (the irm form), exit would close the PowerShell window.
if ($Help) { Show-Usage; return }
if (-not $DryRun) {
    Set-Content -Path $Detail -Value "" -Encoding UTF8
    try { Start-Transcript -Path $Log -Force | Out-Null } catch { }
}
try {
    if (-not (Test-Preflight)) { Write-Host "Cancelled."; if (-not $DryRun) { try { Stop-Transcript | Out-Null } catch { } }; return }
    Install-PythonStep
    Install-SourceStep
    Install-AdbStep
    Set-PowerStep
    Install-LabStep
    Install-CommandsStep
    Install-MaestroStep
    Install-DashboardStep
    Install-ScrcpyStep
    Install-DesktopStep
    Install-TailscaleStep
    Test-InstallStep
    Show-Summary
} catch {
    Write-Host ""
    Write-Host "Error: $($_.Exception.Message)" -ForegroundColor Red
    Write-Host "The installer stopped at step $script:Step. Fix the error above and run it again; it picks up where it left off. Full output: $Detail" -ForegroundColor Red
    $script:Failed = $true
}
if (-not $DryRun) { try { Stop-Transcript | Out-Null } catch { } }
if ($script:Failed -and $PSCommandPath) { exit 1 }   # run as a file: report the failure to the caller

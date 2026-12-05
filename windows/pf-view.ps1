<#
pf-view.ps1: view and control one lab phone from your Windows PC (guide 8.3).
Opens the SSH tunnel to the headless host, runs scrcpy, and closes the tunnel when you're done.
The Windows version of mac/pf-view.sh. The host can run Linux, macOS or Windows
(a Windows host needs OpenSSH Server turned on in Settings > Optional features).

  .\pf-view.ps1                 pick a phone from the list
  .\pf-view.ps1 PF-03           by label (read from ~/pf/phones.csv on the host)
  .\pf-view.ps1 R5CXA1B2C3D     by serial
  .\pf-view.ps1 PF-03 -HostName you@pf-host

The first run installs scrcpy and Google's adb with winget if they're missing.
If Windows blocks the script: powershell -ExecutionPolicy Bypass -File .\pf-view.ps1
#>
param(
    [string]$Phone = "",
    [string]$HostName = $(if ($env:PF_HOST) { $env:PF_HOST } else { "pf-host" })
)
$ErrorActionPreference = "Stop"

function Find-Tool([string]$Name) {
    $c = Get-Command $Name -ErrorAction SilentlyContinue
    if ($c) { return $c.Source }
    return ""
}

if (-not (Find-Tool "ssh.exe")) {
    Write-Error "ssh isn't installed. Add 'OpenSSH Client' in Settings > System > Optional features."
}
if (-not (Find-Tool "scrcpy.exe") -or -not (Find-Tool "adb.exe")) {
    if (-not (Find-Tool "winget.exe")) { Write-Error "Install scrcpy and Android platform-tools, or get winget (App Installer) from the Microsoft Store." }
    if (-not (Find-Tool "scrcpy.exe")) { winget install --id Genymobile.scrcpy -e --accept-package-agreements --accept-source-agreements }
    if (-not (Find-Tool "adb.exe")) { winget install --id Google.PlatformTools -e --accept-package-agreements --accept-source-agreements }
    # winget adds them to PATH for new windows; pick that up in this one.
    $env:Path = [Environment]::GetEnvironmentVariable("Path", "Machine") + ";" + [Environment]::GetEnvironmentVariable("Path", "User")
    if (-not (Find-Tool "scrcpy.exe") -or -not (Find-Tool "adb.exe")) { Write-Error "Open a new PowerShell window and run pf-view again." }
}
# scrcpy brings its own adb; use Google's, the same one the host runs, so the versions match
# (a mismatched adb restarts the host's adb server through the tunnel).
$env:ADB = Find-Tool "adb.exe"

function Invoke-Adb([string[]]$Arguments) {
    $old = $ErrorActionPreference; $ErrorActionPreference = "Continue"
    try { return (& $env:ADB @Arguments 2>$null) } finally { $ErrorActionPreference = $old }
}

# Your PC's own adb server must be stopped so the tunnel can use port 5037.
Invoke-Adb @("kill-server") | Out-Null

Write-Host "Opening the tunnel to $HostName..."
$tunnel = Start-Process -FilePath (Find-Tool "ssh.exe") -NoNewWindow -PassThru -ArgumentList @(
    "-CN", "-o", "ExitOnForwardFailure=yes", "-L5037:localhost:5037", "-R27183:localhost:27183", $HostName)
try {
    for ($i = 0; $i -lt 20; $i++) {
        Invoke-Adb @("devices") | Out-Null
        if ($LASTEXITCODE -eq 0) { break }
        Start-Sleep -Milliseconds 500
    }
    if ($tunnel.HasExited) { Write-Error "The SSH tunnel failed. Check: ssh $HostName" }

    $old = $ErrorActionPreference; $ErrorActionPreference = "Continue"
    $csv = (& ssh $HostName "cat ~/pf/phones.csv" 2>$null | Out-String)
    if (-not $csv.Trim()) { $csv = (& ssh $HostName "type %USERPROFILE%\pf\phones.csv" 2>$null | Out-String) }   # a Windows host
    $ErrorActionPreference = $old
    $rows = @($csv -split "`r?`n" | Select-Object -Skip 1 | Where-Object { $_ -match "," } | ForEach-Object {
        $f = $_.Split(","); [pscustomobject]@{ Label = $f[0].Trim(); Serial = $f[1].Trim() } })
    function Get-Label([string]$s) { ($rows | Where-Object { $_.Serial -eq $s } | Select-Object -First 1).Label }

    $serial = ""
    if ($Phone) {
        $serial = ($rows | Where-Object { $_.Label -ieq $Phone } | Select-Object -First 1).Serial
        if (-not $serial) { $serial = $Phone }
    } else {
        $ready = @(Invoke-Adb @("devices") | Select-Object -Skip 1 | Where-Object { $_ -match "\tdevice$" } | ForEach-Object { ($_ -split "\t")[0] })
        if ($ready.Count -eq 0) { Write-Error "No phones are ready on $HostName. Run pf-status there." }
        for ($i = 0; $i -lt $ready.Count; $i++) { "{0,2}) {1,-7} {2}" -f ($i + 1), (Get-Label $ready[$i]), $ready[$i] | Write-Host }
        $n = 0
        if (-not [int]::TryParse((Read-Host "Phone number"), [ref]$n) -or $n -lt 1 -or $n -gt $ready.Count) { Write-Error "No such number." }
        $serial = $ready[$n - 1]
    }

    Write-Host "Mirroring $serial. Close the window to finish."
    & (Find-Tool "scrcpy.exe") -s $serial --turn-screen-off --stay-awake --window-title "$(Get-Label $serial) $serial"
} finally {
    if (-not $tunnel.HasExited) { Stop-Process -Id $tunnel.Id -Force -ErrorAction SilentlyContinue }
}

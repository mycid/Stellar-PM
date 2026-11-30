<#
.SYNOPSIS
  Installs or updates Stellar PM on this Windows PC. No admin rights needed.

.DESCRIPTION
  1. Checks for Python 3.10 or newer; installs Python 3.12 for your user only if it is missing
     (winget first, the python.org installer as a fallback).
  2. Copies Stellar PM to a permanent folder (default: Documents\Stellar PM). Your data folder there
     (project, file map, mail index, reminders, history) is never touched when you update.
  3. Checks that the program loads.
  4. Puts a "Stellar PM" shortcut on your desktop and in the Start menu: it opens Stellar PM in its own
     window (no console window) and stops the local server when you close it.
  5. Puts "Stellar PM reminders" in your Startup folder and starts it now: the shooting star and reminder
     windows for your own reminders and your meetings (Outlook, your calendar link, mail invitations).
  Optional: pywin32 for the board's "Outlook desktop app" mail source (reading who mails whom).

.EXAMPLE
  Double-click "Install Stellar PM.bat"   (runs this script)
#>
[CmdletBinding()]
param(
    [string]$InstallDir = (Join-Path ([Environment]::GetFolderPath('MyDocuments')) 'Stellar PM'),
    [switch]$NoShortcut
)

$ErrorActionPreference = 'Stop'
$Source = $PSScriptRoot
$PyVersion = '3.12.7'
$PyUrl = "https://www.python.org/ftp/python/$PyVersion/python-$PyVersion-amd64.exe"

function Say($msg, $color = 'Gray') { Write-Host $msg -ForegroundColor $color }
function Ok($msg)   { Say "  [ok]  $msg" 'Green' }
function Warn($msg) { Say "  [!]   $msg" 'Yellow' }
function Fail($msg) { Say "  [x]   $msg" 'Red' }

function Refresh-Path {
    $machine = [Environment]::GetEnvironmentVariable('Path', 'Machine')
    $user = [Environment]::GetEnvironmentVariable('Path', 'User')
    $env:Path = "$machine;$user"
}

# Asks one Python for its version and real executable. Windows PowerShell 5.1 drops double quotes inside arguments
# passed to programs, so the code given to -c has no quotes and no spaces.
function Test-Python($exe, $pre) {
    $ErrorActionPreference = 'Continue'
    try {
        $out = & $exe @($pre + @('-c', 'import sys;print(sys.version_info[0],sys.version_info[1],sys.version_info[2],sys.executable,sep=chr(124))')) 2>$null
        if ($LASTEXITCODE -ne 0 -or -not $out) { return $null }
        $line = @($out | Where-Object { $_ -match '^\d+\|\d+\|\d+\|' })[0]
        if (-not $line) { return $null }
        $p = $line.Trim().Split('|')
        if ([int]$p[0] -ne 3 -or [int]$p[1] -lt 10) { return $null }
        if (-not (Test-Path -LiteralPath $p[3])) { return $null }
        return @{Exe = $p[3]; Args = @(); Version = "$($p[0]).$($p[1]).$($p[2])"; Minor = [int]$p[1]}
    } catch { return $null }
}

# The newest working Python >= 3.10: py launcher, python/python3 on PATH and the usual install folders.
function Find-Python {
    $tries = @(@{E = 'py'; A = @('-3')}, @{E = 'py'; A = @()}, @{E = 'python'; A = @()}, @{E = 'python3'; A = @()})
    $globs = @((Join-Path $env:LOCALAPPDATA 'Programs\Python\Python3*\python.exe'),
               (Join-Path $env:LOCALAPPDATA 'Python\pythoncore-3*\python.exe'),
               (Join-Path $env:LOCALAPPDATA 'Python\*\python.exe'),
               (Join-Path $env:ProgramFiles 'Python3*\python.exe'),
               'C:\Python3*\python.exe')
    if (${env:ProgramFiles(x86)}) { $globs += (Join-Path ${env:ProgramFiles(x86)} 'Python3*\python.exe') }
    foreach ($g in $globs) {
        Get-ChildItem -Path $g -ErrorAction SilentlyContinue | ForEach-Object { $tries += @{E = $_.FullName; A = @()} }
    }
    $found = @()
    foreach ($t in $tries) {
        if (-not (Get-Command $t.E -ErrorAction SilentlyContinue)) { continue }
        $r = Test-Python $t.E $t.A
        if ($r) { $found += $r }
    }
    if (-not $found) { return $null }
    return ($found | Sort-Object @{Expression = { $_.Minor }; Descending = $true}, @{Expression = { if ($_.Exe -like '*\WindowsApps\*') { 1 } else { 0 } }} | Select-Object -First 1)
}

# Runs the Python found above; stderr is tolerated and only the exit code counts.
function Invoke-Py([string[]]$PyArgs, [switch]$Quiet, [switch]$ShowOnFail) {
    $ErrorActionPreference = 'Continue'
    try {
        $out = & $py.Exe @($py.Args + $PyArgs) 2>&1 | ForEach-Object { "$_" }
        $code = $LASTEXITCODE
    } catch { $out = @("$($_.Exception.Message)"); $code = 1 }
    if (-not $Quiet -or ($ShowOnFail -and $code -ne 0)) { $out | Out-Host }
    return $code
}

Say ''
Say 'Stellar PM: installation' 'Cyan'
Say '========================' 'Cyan'

# ------------------------------------------------------------------ 1. Python
Say ''
Say '1. Python'
$py = Find-Python
if ($py) {
    Ok "Python $($py.Version) found ($($py.Exe))."
} else {
    Warn 'Python 3.10+ not found. Installing Python 3.12 for your user account (no admin rights needed)...'
    $installed = $false
    if (Get-Command winget -ErrorAction SilentlyContinue) {
        try {
            winget install --id Python.Python.3.12 -e --scope user --silent --accept-package-agreements --accept-source-agreements | Out-Host
            $installed = ($LASTEXITCODE -eq 0)
        } catch { $installed = $false }
        if (-not $installed) { Warn 'winget could not install Python; trying the python.org installer.' }
    }
    if (-not $installed) {
        $tmp = Join-Path $env:TEMP "python-$PyVersion-amd64.exe"
        try {
            [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
            Say "  Downloading $PyUrl ..."
            Invoke-WebRequest -Uri $PyUrl -OutFile $tmp -UseBasicParsing
            Say '  Running the installer quietly (1-2 minutes)...'
            $p = Start-Process -FilePath $tmp -ArgumentList '/quiet', 'InstallAllUsers=0', 'PrependPath=1', 'Include_launcher=1', 'Include_test=0' -Wait -PassThru
            $installed = ($p.ExitCode -eq 0)
        } catch {
            Fail "Download or install failed: $($_.Exception.Message)"
        }
    }
    Refresh-Path
    $py = Find-Python
    if (-not $py) {
        Fail 'Python is still not available.'
        Say '      Install "Python 3.12" from the Microsoft Store or python.org (or ask your IT department),'
        Say '      then run this installer again.'
        exit 1
    }
    Ok "Python $($py.Version) installed."
}

# ------------------------------------------------------------------ 2. copy
Say ''
Say "2. Program files -> $InstallDir"
$keepDirs = @('data')   # your project, history and reminders: never copied over
if ((Resolve-Path -LiteralPath $Source).Path.TrimEnd('\') -ieq ([IO.Path]::GetFullPath($InstallDir)).TrimEnd('\')) {
    Ok 'Already running from the install folder; nothing to copy.'
} else {
    New-Item -ItemType Directory -Force -Path $InstallDir | Out-Null
    Get-ChildItem -LiteralPath $Source -Force | Where-Object { $_.Name -notin $keepDirs -and $_.Name -notin @('__pycache__', '.git', 'tests') } | ForEach-Object {
        if ($_.PSIsContainer) { Copy-Item -LiteralPath $_.FullName -Destination $InstallDir -Recurse -Force }
        else { Copy-Item -LiteralPath $_.FullName -Destination (Join-Path $InstallDir $_.Name) -Force }
    }
    New-Item -ItemType Directory -Force -Path (Join-Path $InstallDir 'data') | Out-Null
    Ok 'Files copied (your data folder was left as it is).'
}
Get-ChildItem -Path $InstallDir -Recurse -File | Unblock-File -ErrorAction SilentlyContinue

# ------------------------------------------------------------------ 3. checks
Say ''
Say '3. Checks'
Push-Location $InstallDir
try {
    $rc = Invoke-Py @('-c', 'import sys,os;sys.path.insert(0,os.getcwd());import stellar_server;print(1)') -Quiet -ShowOnFail
    if ($rc -eq 0) { Ok 'Stellar PM loads.' } else { Fail 'Stellar PM did not load (see the message above).' }
    if ((Invoke-Py @('-c', 'import tkinter') -Quiet) -eq 0) { Ok 'Reminder windows available (tkinter).' }
    else { Warn 'tkinter is missing from this Python: the desktop reminders will not show. Reinstall Python with "tcl/tk" ticked.' }
    if ((Invoke-Py @('-c', 'import win32com.client') -Quiet) -eq 0) { Ok 'pywin32 found (board mail source "Outlook desktop app").' }
    else {
        Say '  Installing pywin32 (optional; lets the board read who you mail with from Outlook)...'
        if ((Invoke-Py @('-m', 'pip', 'install', '--user', '--upgrade', 'pywin32') -Quiet -ShowOnFail) -eq 0) { Ok 'pywin32 installed.' }
        else { Warn 'pip could not install pywin32. Everything works except the Outlook mail source (use IMAP or .eml/.mbox).' }
    }
} finally { Pop-Location }

# ------------------------------------------------------------------ 4. shortcuts and reminders
if (-not $NoShortcut) {
    Say ''
    Say '4. Shortcuts and reminders'
    $pyw = Join-Path (Split-Path $py.Exe -Parent) 'pythonw.exe'
    if (-not (Test-Path -LiteralPath $pyw)) { $pyw = $py.Exe; Warn 'pythonw.exe not found; Stellar PM will show a console window.' }
    $ws = New-Object -ComObject WScript.Shell
    $icon = (Join-Path $InstallDir 'stellar_pm.ico') + ',0'
    foreach ($lnk in @((Join-Path ([Environment]::GetFolderPath('Desktop')) 'Stellar PM.lnk'),
                       (Join-Path ([Environment]::GetFolderPath('Programs')) 'Stellar PM.lnk'))) {
        $s = $ws.CreateShortcut($lnk)
        $s.TargetPath = $pyw
        $s.Arguments = '"' + (Join-Path $InstallDir 'stellar_pm.pyw') + '"'
        $s.WorkingDirectory = $InstallDir
        $s.Description = 'Stellar PM: to-do board, reminders, contacts, network, files, activities and constellation'
        $s.IconLocation = $icon
        $s.Save()
        Ok "Shortcut: $lnk"
    }
    $startup = Join-Path ([Environment]::GetFolderPath('Startup')) 'Stellar PM reminders.lnk'
    $s = $ws.CreateShortcut($startup)
    $s.TargetPath = $pyw
    $s.Arguments = '"' + (Join-Path $InstallDir 'stellar_reminders.pyw') + '"'
    $s.WorkingDirectory = $InstallDir
    $s.Description = 'Stellar PM: meeting reminders and your own reminders (shooting star)'
    $s.IconLocation = $icon
    $s.Save()
    Ok "Reminders start at sign-in: $startup"
    # stop a reminder program that is already running (an older version), so the new one takes over
    try {
        Get-CimInstance Win32_Process -Filter "Name like 'python%'" -ErrorAction Stop |
            Where-Object { $_.CommandLine -like '*stellar_reminders.pyw*' } |
            ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue; Ok 'Stopped the running reminder program (it restarts below).' }
    } catch { Warn 'Could not check for a running reminder program; if reminders do not work, sign out of Windows and in again.' }
    Start-Sleep -Milliseconds 500
    Start-Process -FilePath $pyw -ArgumentList ('"' + (Join-Path $InstallDir 'stellar_reminders.pyw') + '"') -WorkingDirectory $InstallDir
    Ok 'Reminders started.'
}

Say ''
Say 'Done. Start Stellar PM from the shortcut on your desktop or in the Start menu.' 'Cyan'
Say 'It opens in its own window (F11 = full screen); close the window to stop it. The reminders keep running.' 'Cyan'
Say ''

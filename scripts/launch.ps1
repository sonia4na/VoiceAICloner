# VoiceAICloner launcher for Windows.
# First run: installs a private runtime (uv, Python, PyTorch) inside this folder. Then starts the app.
# Nothing is installed system-wide; delete the folder to remove everything.
param([Parameter(ValueFromRemainingArguments = $true)][string[]]$AppArgs)

$ErrorActionPreference = 'Continue'
$ProgressPreference = 'SilentlyContinue'
$UvVersion = '0.14.0'

$Root = Split-Path -Parent $PSScriptRoot
$Runtime = Join-Path $Root '.runtime'
$UvDir = Join-Path $Runtime 'uv'
$Uv = Join-Path $UvDir 'uv.exe'
$Venv = Join-Path $Root '.venv'
$Python = Join-Path $Venv 'Scripts\python.exe'
$Stamp = Join-Path $Runtime 'synced.hash'
$LogDir = Join-Path $Root 'data\logs'
$Log = Join-Path $LogDir 'launcher.log'

$env:UV_PYTHON_INSTALL_DIR = Join-Path $Runtime 'python'
$env:UV_CACHE_DIR = Join-Path $Runtime 'cache'
$env:UV_PYTHON_PREFERENCE = 'only-managed'
$env:UV_PROJECT_ENVIRONMENT = $Venv
$env:UV_NO_MODIFY_PATH = '1'
$env:PYTHONUTF8 = '1'

New-Item -ItemType Directory -Force -Path $Runtime, $LogDir | Out-Null
Set-Location $Root

function Write-Log([string]$Message) {
    try { Add-Content -Path $Log -Value ('{0:yyyy-MM-dd HH:mm:ss} {1}' -f (Get-Date), $Message) } catch { }
}

function Say([string]$Message, [string]$Color = 'Gray') {
    Write-Host $Message -ForegroundColor $Color
    Write-Log $Message
}

function Fail([string]$Message, [string]$Hint) {
    Write-Host ''
    Write-Host "  Something went wrong: $Message" -ForegroundColor Red
    if ($Hint) { Write-Host "  $Hint" -ForegroundColor Yellow }
    Write-Host "  Details: $Log" -ForegroundColor DarkGray
    Write-Log "ERROR: $Message"
    exit 1
}

function Show-ConsoleWindow {
    # Shortcuts start this window minimized; bring it up when there is progress to show.
    try {
        Add-Type -Namespace VoiceAICloner -Name Win -MemberDefinition @'
[DllImport("kernel32.dll")] public static extern System.IntPtr GetConsoleWindow();
[DllImport("user32.dll")] public static extern bool ShowWindow(System.IntPtr hWnd, int nCmdShow);
'@ -ErrorAction Stop
        [void][VoiceAICloner.Win]::ShowWindow([VoiceAICloner.Win]::GetConsoleWindow(), 9)
    } catch { }
}

function Test-Python {
    if (-not (Test-Path $Python)) { return $false }
    & $Python -c "import voiceaicloner" 2>$null
    return ($LASTEXITCODE -eq 0)
}

Write-Host ''
Write-Host '  VoiceAICloner' -ForegroundColor Magenta
Write-Host ''
Write-Log "Launch from $Root"

# 1. The installer tool (uv), downloaded once into .runtime\uv
if (-not (Test-Path $Uv)) {
    Show-ConsoleWindow
    Say 'Setting up VoiceAICloner for the first time. This only happens once.' 'Cyan'
    Say "Downloading the installer tool (uv $UvVersion)..."
    $zip = Join-Path $Runtime 'uv.zip'
    try {
        [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12
        Invoke-WebRequest -UseBasicParsing -Uri "https://github.com/astral-sh/uv/releases/download/$UvVersion/uv-x86_64-pc-windows-msvc.zip" -OutFile $zip -ErrorAction Stop
        Expand-Archive -Path $zip -DestinationPath $UvDir -Force -ErrorAction Stop
        Remove-Item $zip -Force -ErrorAction SilentlyContinue
    } catch {
        Fail "couldn't download uv ($($_.Exception.Message))" 'Check your internet connection and try again.'
    }
    if (-not (Test-Path $Uv)) { Fail 'uv.exe is missing after download.' 'Delete the .runtime folder and try again.' }
}

# 2. Python + packages, (re)installed when uv.lock changes or the environment is broken
$hash = (Get-FileHash -Path (Join-Path $Root 'uv.lock') -Algorithm SHA256).Hash
$synced = (Test-Path $Stamp) -and ((Get-Content $Stamp -Raw).Trim() -eq $hash)
$healthy = Test-Python
if (-not ($synced -and $healthy)) {
    Show-ConsoleWindow
    $firstInstall = -not (Test-Path $Python)
    if ((Test-Path $Venv) -and -not $healthy) {
        # Usually means the folder was moved; the environment is rebuilt from the local cache.
        Write-Log 'Environment is broken; recreating it'
        Remove-Item -Recurse -Force $Venv -ErrorAction SilentlyContinue
    }
    if ($firstInstall) {
        Say 'Installing the AI runtime (Python, PyTorch with CUDA and friends).' 'Cyan'
        Say 'This downloads about 3 GB and takes 5-15 minutes. Grab a coffee!' 'Cyan'
    } else {
        Say 'Updating the runtime...' 'Cyan'
    }
    & $Uv sync --frozen
    if ($LASTEXITCODE -ne 0) {
        Fail 'installing the runtime failed (see the messages above).' 'Check your internet connection and free disk space, then start VoiceAICloner again. It continues where it left off.'
    }
    if (-not (Test-Python)) { Fail 'the runtime was installed but does not start.' 'Delete the .venv folder and start VoiceAICloner again.' }
    Set-Content -Path $Stamp -Value $hash -Encoding ASCII
    Say 'Runtime ready.' 'Green'
    if ($firstInstall) {
        try {
            & (Join-Path $PSScriptRoot 'create-shortcut.ps1') -Quiet
            Say 'Added VoiceAICloner to your Desktop and Start menu.' 'Green'
        } catch {
            Write-Log "Couldn't create shortcuts: $($_.Exception.Message)"
        }
    }
}

# Shortcuts made before the folder was moved still point at the old place; refresh them.
$ShortcutStamp = Join-Path $Runtime 'shortcuts-for.txt'
if ((Test-Path $ShortcutStamp) -and ((Get-Content $ShortcutStamp -Raw -Encoding UTF8).Trim() -ne $Root)) {
    try {
        & (Join-Path $PSScriptRoot 'create-shortcut.ps1') -Quiet
        Write-Log "Shortcuts updated for the new folder location: $Root"
    } catch {
        Write-Log "Couldn't update shortcuts: $($_.Exception.Message)"
    }
}

# 3. Run. The app opens its own window; closing this console window quits it.
Write-Log 'Starting the app'
& $Python -m voiceaicloner serve @AppArgs
$code = $LASTEXITCODE
if ($code -ne 0) {
    Show-ConsoleWindow
    Fail "VoiceAICloner stopped unexpectedly (exit code $code)." "The app log is in $(Join-Path $LogDir 'app.log')"
}
exit 0

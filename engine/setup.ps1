# One-time setup: puts a private Python with everything Proxy Voice needs into engine\python.
# Nothing is installed outside this folder. Run by ProxyVoice.bat when engine\python is missing.
#
# 1. downloads uv (Astral's open-source Python installer), pinned version, SHA-256 checked
# 2. uv installs a standalone Python 3.10 (uv checks its SHA-256) and the packages in
#    engine\requirements.lock: exact versions, every file checked against its SHA-256
# 3. removes the temporary files (uv itself and its download cache)

$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"   # Invoke-WebRequest is very slow with its progress bar

$UvVersion = "0.11.3"
$UvSha256  = "ae681c0aaec7cc96af184648cb88d73f8393ed60fa5880abdd6bdb910f9b227c"
$PythonVersion = "3.10.20"

$Engine = $PSScriptRoot
$Python = Join-Path $Engine "python"
$Tmp    = Join-Path $Engine ".setup"

function Step($msg) { Write-Host ""; Write-Host "== $msg" -ForegroundColor Cyan }

try {
    Write-Host "Proxy Voice first-time setup. This downloads about 3.6 GB (Python and the AI libraries)."
    Write-Host "Everything goes into: $Engine"

    if (Test-Path $Tmp) { Remove-Item $Tmp -Recurse -Force }
    if (Test-Path $Python) { Remove-Item $Python -Recurse -Force }   # half-finished earlier attempt
    New-Item -ItemType Directory -Path $Tmp | Out-Null

    Step "Downloading uv $UvVersion"
    $zip = Join-Path $Tmp "uv.zip"
    Invoke-WebRequest "https://github.com/astral-sh/uv/releases/download/$UvVersion/uv-x86_64-pc-windows-msvc.zip" -OutFile $zip
    $hash = (Get-FileHash $zip -Algorithm SHA256).Hash.ToLower()
    if ($hash -ne $UvSha256) { throw "uv download has the wrong SHA-256 ($hash); refusing to use it." }
    Expand-Archive $zip -DestinationPath (Join-Path $Tmp "uv")
    $uv = Join-Path $Tmp "uv\uv.exe"

    # Keep everything uv does inside this folder.
    $env:UV_CACHE_DIR = Join-Path $Tmp "cache"
    $env:UV_PYTHON_INSTALL_DIR = Join-Path $Tmp "pythons"
    $env:UV_NO_CONFIG = "1"
    $env:UV_PYTHON_DOWNLOADS = "automatic"

    Step "Installing Python $PythonVersion"
    & $uv python install $PythonVersion --no-bin
    if ($LASTEXITCODE -ne 0) { throw "Python install failed." }
    $installed = Get-ChildItem $env:UV_PYTHON_INSTALL_DIR -Directory | Where-Object { $_.Name -like "cpython-$PythonVersion-*" } | Select-Object -First 1
    if (-not $installed) { throw "Python install not found." }
    Move-Item $installed.FullName $Python
    $py = Join-Path $Python "python.exe"

    Step "Installing PyTorch and the AI libraries (the big part, several minutes)"
    & $uv pip install --python $py --break-system-packages --index-strategy unsafe-best-match --require-hashes --no-deps -r (Join-Path $Engine "requirements.lock")
    if ($LASTEXITCODE -ne 0) { throw "Package install failed." }

    Step "Checking"
    & $py -c "import torch, torchaudio, librosa, transformers, sounddevice, pycaw; print('PyTorch', torch.__version__, '| GPU:', torch.cuda.get_device_name(0) if torch.cuda.is_available() else 'NOT FOUND')"
    if ($LASTEXITCODE -ne 0) { throw "The installed Python does not work." }

    # uv deletes its own download cache: its paths can exceed Windows' 260-character
    # limit, which uv handles but PowerShell's Remove-Item may not.
    & $uv cache clean | Out-Null
    Remove-Item $Tmp -Recurse -Force
    Write-Host ""
    Write-Host "Setup complete." -ForegroundColor Green
    exit 0
}
catch {
    Write-Host ""
    Write-Host "SETUP FAILED: $_" -ForegroundColor Red
    Write-Host "Check your internet connection and run ProxyVoice.bat again."
    if ($uv -and (Test-Path $uv)) { & $uv cache clean }
    if (Test-Path $Python) { Remove-Item $Python -Recurse -Force -ErrorAction SilentlyContinue }
    exit 1
}

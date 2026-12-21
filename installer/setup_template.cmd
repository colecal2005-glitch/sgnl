@echo off
rem SGNL setup: double-click to install. It puts SGNL in your user folder and on your desktop.
rem Nothing here needs admin rights. The PowerShell part below runs from this same file.
title SGNL setup
powershell -NoProfile -ExecutionPolicy Bypass -Command "$t = Get-Content -LiteralPath '%~f0' -Raw; $m = '#SGNL-' + 'PS'; Invoke-Expression $t.Substring($t.IndexOf($m))"
if errorlevel 1 (
  echo.
  echo Setup didn't finish. Scroll up to see what went wrong, then run this file again.
  pause
)
exit /b

#SGNL-PS
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
$Repo  = '__REPO__'
$Local = '__LOCAL__'
$Dir   = if ($env:SGNL_HOME) { $env:SGNL_HOME } else { Join-Path $env:LOCALAPPDATA 'SGNL' }

function Step($m) { Write-Host ''; Write-Host "== $m" -ForegroundColor Cyan }
Write-Host 'Installing SGNL into' $Dir
New-Item -ItemType Directory -Force -Path $Dir, (Join-Path $Dir 'bin'), (Join-Path $Dir 'data') | Out-Null

# 1. uv: a small tool that installs Python and the packages without touching the rest of your computer
$uv = Join-Path $Dir 'bin\uv.exe'
if (-not (Test-Path $uv)) {
  Step 'Getting the Python installer (uv)'
  $arch = if ($env:PROCESSOR_ARCHITECTURE -eq 'ARM64') { 'aarch64' } else { 'x86_64' }
  $zip = Join-Path $env:TEMP 'sgnl-uv.zip'
  Invoke-WebRequest "https://github.com/astral-sh/uv/releases/latest/download/uv-$arch-pc-windows-msvc.zip" -OutFile $zip -UseBasicParsing
  $tmp = Join-Path $env:TEMP 'sgnl-uv'
  if (Test-Path $tmp) { Remove-Item -Recurse -Force $tmp }
  Expand-Archive $zip $tmp
  Copy-Item (Get-ChildItem $tmp -Recurse -Filter uv.exe | Select-Object -First 1).FullName $uv
  Remove-Item -Recurse -Force $tmp, $zip
}

# 2. Python 3.12, kept inside the SGNL folder
Step 'Setting up Python (first time takes a minute)'
$env:UV_PYTHON_INSTALL_DIR = Join-Path $Dir 'python'
$venvPy = Join-Path $Dir '.venv\Scripts\python.exe'
if (-not (Test-Path $venvPy)) { & $uv venv (Join-Path $Dir '.venv') --python 3.12; if ($LASTEXITCODE) { throw 'Python setup failed' } }
[Environment]::SetEnvironmentVariable('UV_PYTHON_INSTALL_DIR', $null, 'Process')

# 3. Where updates come from, and the launcher
$cfg = if ($Local) { @{ local = $Local } } else { @{ repo = $Repo } }
[IO.File]::WriteAllText((Join-Path $Dir 'update.json'), ($cfg | ConvertTo-Json), (New-Object Text.UTF8Encoding $false))
Step 'Getting the SGNL launcher'
$launcher = Join-Path $Dir 'launcher.py'
if ($Local) {
  Copy-Item (Join-Path $Local 'launcher.py') $launcher -Force
} else {
  $rel = Invoke-RestMethod "https://api.github.com/repos/$Repo/releases/latest" -Headers @{ 'User-Agent' = 'sgnl-setup' }
  $asset = $rel.assets | Where-Object { $_.name -eq 'launcher.py' } | Select-Object -First 1
  if (-not $asset) { throw "No SGNL release found at github.com/$Repo" }
  Invoke-WebRequest $asset.browser_download_url -OutFile $launcher -UseBasicParsing
}

# 4. Desktop + Start menu shortcuts
if (-not $env:SGNL_NO_SHORTCUT) {
Step 'Adding SGNL to your desktop'
$ws = New-Object -ComObject WScript.Shell
foreach ($folder in @([Environment]::GetFolderPath('Desktop'), [Environment]::GetFolderPath('Programs'))) {
  $lnk = $ws.CreateShortcut((Join-Path $folder 'SGNL.lnk'))
  $lnk.TargetPath = $venvPy
  $lnk.Arguments = '"' + $launcher + '"'
  $lnk.WorkingDirectory = $Dir
  $lnk.IconLocation = (Join-Path $Dir 'sgnl.ico') + ',0'
  $lnk.Description = 'SGNL: NBA prop signals'
  $lnk.Save()
}
}

# 5. First start: downloads the app and starter data, installs packages, opens your browser
Step 'Starting SGNL (the first start installs everything; a few minutes)'
& $venvPy $launcher

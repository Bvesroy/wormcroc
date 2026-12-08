# wormcroc installer for Windows (PowerShell)
#   irm https://raw.githubusercontent.com/Bvesroy/wormcroc/main/install.ps1 | iex
#
# Installs to %LOCALAPPDATA%\wormcroc and adds it to your user PATH.

$ErrorActionPreference = 'Stop'
$Raw  = 'https://raw.githubusercontent.com/Bvesroy/wormcroc/main/wormcroc.py'
$Repo = 'https://github.com/Bvesroy/wormcroc'

function Say-Ok($m)   { Write-Host "  OK   $m" -ForegroundColor Green }
function Say-Warn($m) { Write-Host "  !!   $m" -ForegroundColor Yellow }
function Say-Info($m) { Write-Host "       $m" -ForegroundColor DarkGray }
function Say-Err($m)  { Write-Host "  error $m" -ForegroundColor Red }

Write-Host ""
Write-Host "  wormcroc installer"
Write-Host "  ------------------------------------------------------------"

# ---- python --------------------------------------------------------------
$py = $null
foreach ($cand in @('python', 'python3', 'py')) {
    $exe = Get-Command $cand -ErrorAction SilentlyContinue
    if (-not $exe) { continue }
    try {
        $ver = & $exe.Source -c "import sys;print('%d.%d' % sys.version_info[:2])" 2>$null
        if ($LASTEXITCODE -eq 0 -and [version]$ver -ge [version]'3.8') { $py = $exe.Source; break }
    } catch { }
}
if (-not $py) {
    Say-Err "python 3.8+ not found."
    Say-Info "install it with:  winget install Python.Python.3.12"
    Say-Info "or download from https://www.python.org/downloads/ (tick 'Add to PATH')"
    exit 1
}
Say-Ok "python $(& $py -c 'import platform;print(platform.python_version())')  ($py)"

# ---- download ------------------------------------------------------------
$dir = Join-Path $env:LOCALAPPDATA 'wormcroc'
New-Item -ItemType Directory -Force -Path $dir | Out-Null
$script = Join-Path $dir 'wormcroc.py'
Say-Ok "install dir $dir"
try {
    Invoke-WebRequest -Uri $Raw -OutFile $script -UseBasicParsing
} catch {
    Say-Err "download failed: $($_.Exception.Message)"
    exit 1
}
Say-Ok "downloaded wormcroc.py"

# run wrapper: a .cmd shim next to the script
$shim = Join-Path $dir 'wormcroc.cmd'
$shimBody = "@echo off`r`n`"$py`" `"%~dp0wormcroc.py`" %*`r`n"
Set-Content -Path $shim -Value $shimBody -Encoding ASCII -NoNewline
Say-Ok "created $shim"

# also a .ps1 wrapper so it works from PowerShell if .cmd is restricted
$ps1 = Join-Path $dir 'wormcroc.ps1'
Set-Content -Path $ps1 -Value "& `"$py`" `"$dir\wormcroc.py`" @args" -Encoding ASCII
Say-Ok "created $ps1"

# ---- PATH ---------------------------------------------------------------
$userPath = [Environment]::GetEnvironmentVariable('Path', 'User')
if (-not $userPath) { $userPath = '' }
if ($userPath -notlike "*$dir*") {
    $newPath = if ($userPath.TrimEnd(';')) { "$($userPath.TrimEnd(';'));$dir" } else { $dir }
    [Environment]::SetEnvironmentVariable('Path', $newPath, 'User')
    $env:Path = "$env:Path;$dir"
    Say-Ok "added $dir to your user PATH"
} else {
    Say-Ok "$dir is already on your PATH"
}

# ---- engines -------------------------------------------------------------
Write-Host ""
foreach ($e in @('croc', 'wormhole')) {
    $found = Get-Command $e -ErrorAction SilentlyContinue
    if ($found) {
        Say-Ok "$e  $(& $found.Source --version 2>&1 | Select-Object -First 1)"
    } else {
        Say-Warn "$e is not installed - you need at least one engine"
        if ($e -eq 'croc') { Say-Info "winget install schollz.croc    (or: scoop install croc)" }
        else               { Say-Info "pip install magic-wormhole" }
    }
}

# ---- verify -------------------------------------------------------------
Write-Host ""
& $py $script --version
if ($LASTEXITCODE -ne 0) {
    Say-Err "the installed file did not run - report at $Repo/issues"
    exit 1
}
Say-Ok "wormcroc is installed"
Write-Host "  ------------------------------------------------------------"
Write-Host "  open a NEW terminal, then run:  wormcroc"
Write-Host "  docs: $Repo"
Write-Host ""

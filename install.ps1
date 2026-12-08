# wormcroc 2.0 installer for Windows (PowerShell)
#   irm https://raw.githubusercontent.com/Bvesroy/wormcroc/main/install.ps1 | iex
#
# Env knobs:
#   $env:WORMCROC_BIN              override install directory (default %LOCALAPPDATA%\wormcroc)
#   $env:WORMCROC_NO_PATH = '1'    do not modify user PATH
#   $env:WORMCROC_MIRROR_URL       override/custom mirror base URL
#   $env:WORMCROC_INSTALL_MODE     auto | binary | python
#   $env:WORMCROC_INSTALL_ENGINES  croc | wormhole | both | none
#   $env:WORMCROC_NO_HANDLER = '1' skip OS wormcroc:// URL handler registration

$ErrorActionPreference = 'Stop'
$Repo  = 'https://github.com/Bvesroy/wormcroc'
$GhRaw = 'https://raw.githubusercontent.com/Bvesroy/wormcroc/main'
$GhRel = 'https://github.com/Bvesroy/wormcroc/releases/latest/download'
$GlRaw = 'https://gitlab.com/Bvesroy/wormcroc/-/raw/main'
$GlRel = 'https://gitlab.com/Bvesroy/wormcroc/-/releases/permalink/latest/downloads'

function Say-Ok($m)   { Write-Host "  OK   $m" -ForegroundColor Green }
function Say-Warn($m) { Write-Host "  !!   $m" -ForegroundColor Yellow }
function Say-Info($m) { Write-Host "       $m" -ForegroundColor DarkGray }
function Say-Err($m)  { Write-Host "  error $m" -ForegroundColor Red }

Write-Host ""
Write-Host "  wormcroc 2.0 installer"
Write-Host "  ------------------------------------------------------------"

# ---- Windows architecture detection ---------------------------------------
$rawArch = if ($env:PROCESSOR_ARCHITEW6432) { $env:PROCESSOR_ARCHITEW6432 } else { $env:PROCESSOR_ARCHITECTURE }
if (-not $rawArch) {
    try {
        $rawArch = [System.Runtime.InteropServices.RuntimeInformation]::OSArchitecture.ToString()
    } catch {
        $rawArch = 'unknown'
    }
}

$arch = switch -Regex ($rawArch.ToUpperInvariant()) {
    '^(AMD64|X86_64|X64)$' { 'amd64' }
    '^(ARM64|AARCH64)$'    { 'arm64' }
    '^(X86|I386|I686)$'    { '386' }
    default                { $rawArch.ToLowerInvariant() }
}
$binSupported = ($arch -eq 'amd64')
Say-Ok "platform: windows ($arch)"

$installMode = if ($env:WORMCROC_INSTALL_MODE) { $env:WORMCROC_INSTALL_MODE.ToLowerInvariant() } else { 'auto' }
if ($installMode -eq 'binary' -and -not $binSupported) {
    Say-Warn "standalone binary is not supported on windows ($arch); falling back to Python mode"
    $installMode = 'python'
}

# ---- install dir -----------------------------------------------------------
$dir = if ($env:WORMCROC_BIN) { $env:WORMCROC_BIN } else { Join-Path $env:LOCALAPPDATA 'wormcroc' }
New-Item -ItemType Directory -Force -Path $dir | Out-Null
Say-Ok "install dir: $dir"

$tmpDir = Join-Path ([System.IO.Path]::GetTempPath()) ("wormcroc-install-" + [System.Guid]::NewGuid().ToString('N').Substring(0, 8))
New-Item -ItemType Directory -Force -Path $tmpDir | Out-Null

# ---- download & SHA-256 helpers --------------------------------------------
function Invoke-FetchUrl {
    param([string]$Url, [string]$OutFile)
    for ($attempt = 1; $attempt -le 3; $attempt++) {
        try {
            Invoke-WebRequest -Uri $Url -OutFile $OutFile -TimeoutSec 20 -UseBasicParsing
            if ((Test-Path $OutFile) -and ((Get-Item $OutFile).Length -gt 0)) {
                return $true
            }
        } catch {
            if ($attempt -eq 3) { return $false }
            Start-Sleep -Seconds 1
        }
    }
    return $false
}

function Test-Sha256 {
    param([string]$FilePath, [string]$SumsPath, [string]$ExpectedName)
    if (-not (Test-Path $SumsPath)) { return $false }
    $expectedHash = $null
    foreach ($line in (Get-Content -Path $SumsPath)) {
        if ($line -match '^\s*([0-9a-fA-F]{64})\s+[\*\./]*(.+?)\s*$') {
            $hash = $Matches[1].ToLowerInvariant()
            $name = $Matches[2].Trim()
            if ($name -eq $ExpectedName) {
                $expectedHash = $hash
                break
            }
        }
    }
    if (-not $expectedHash) {
        Say-Warn "SHA256SUMS does not contain an entry for $ExpectedName"
        return $false
    }
    $actualHash = (Get-FileHash -Path $FilePath -Algorithm SHA256).Hash.ToLowerInvariant()
    if ($actualHash -ne $expectedHash) {
        Say-Warn "SHA-256 mismatch for $ExpectedName (expected $expectedHash, got $actualHash)"
        return $false
    }
    return $true
}

$mirrors = @()
if ($env:WORMCROC_MIRROR_URL) {
    $custom = $env:WORMCROC_MIRROR_URL.TrimEnd('/')
    $mirrors += @{ Label = 'custom'; Raw = $custom; Rel = $custom }
} else {
    $mirrors += @{ Label = 'github'; Raw = $GhRaw; Rel = $GhRel }
    $mirrors += @{ Label = 'gitlab'; Raw = $GlRaw; Rel = $GlRel }
}

function Get-VerifiedFile {
    param([string]$Kind, [string]$Filename, [string]$DestPath)
    foreach ($m in $mirrors) {
        $base = if ($Kind -eq 'release') { $m.Rel } else { $m.Raw }
        $artTmp  = Join-Path $tmpDir "$Filename.$($m.Label)"
        $sumsTmp = Join-Path $tmpDir "SHA256SUMS.$($m.Label)"

        if (Invoke-FetchUrl -Url "$base/$Filename" -OutFile $artTmp) {
            $gotSums = Invoke-FetchUrl -Url "$base/SHA256SUMS" -OutFile $sumsTmp
            if (-not $gotSums -and $Kind -eq 'release' -and $m.Raw -ne $m.Rel) {
                $gotSums = Invoke-FetchUrl -Url "$($m.Raw)/SHA256SUMS" -OutFile $sumsTmp
            }
            if ($gotSums -and (Test-Sha256 -FilePath $artTmp -SumsPath $sumsTmp -ExpectedName $Filename)) {
                Move-Item -Force -Path $artTmp -Destination $DestPath
                Say-Ok "downloaded $Filename from $($m.Label) mirror ($base)"
                Say-Ok "SHA-256 verified ($Filename)"
                return $true
            } else {
                Say-Warn "verification failed from $($m.Label) mirror; trying next mirror"
            }
        }
        Remove-Item -Force -ErrorAction SilentlyContinue $artTmp, $sumsTmp
    }
    return $false
}

function Find-Python {
    foreach ($cand in @('python', 'python3', 'py')) {
        $exe = Get-Command $cand -ErrorAction SilentlyContinue
        if (-not $exe) { continue }
        try {
            $ver = & $exe.Source -c "import sys;print('%d.%d' % sys.version_info[:2])" 2>$null
            if ($LASTEXITCODE -eq 0 -and [version]$ver -ge [version]'3.8') {
                return $exe.Source
            }
        } catch { }
    }
    return $null
}

$isInteractive = [Environment]::UserInteractive -and (-not [Console]::IsInputRedirected)
$installedMode = $null
$targetExe = $null

try {
    # ---- Step 1: Try standalone binary first -------------------------------
    if ($installMode -ne 'python' -and $binSupported) {
        $binName = "wormcroc-windows-$arch.exe"
        $binDest = Join-Path $dir 'wormcroc.exe'
        $binTmp  = Join-Path $tmpDir $binName
        if (Get-VerifiedFile -Kind 'release' -Filename $binName -DestPath $binTmp) {
            Move-Item -Force -Path $binTmp -Destination $binDest
            Say-Ok "installed standalone binary: $binDest"
            $installedMode = 'binary'
            $targetExe = $binDest
        } else {
            Say-Warn "standalone binary $binName not available; using Python mode"
        }
    } elseif ($installMode -ne 'python' -and -not $binSupported) {
        Say-Warn "no standalone binary for windows ($arch); using Python mode"
    }

    # ---- Step 2: Python venv fallback --------------------------------------
    if (-not $installedMode) {
        $py = Find-Python
        if (-not $py) {
            Say-Warn "python 3.8+ not found"
            $winget = Get-Command winget -ErrorAction SilentlyContinue
            if ($winget -and $isInteractive) {
                $ans = Read-Host "  Install Python 3.12 via winget now? [Y/n]"
                if ([string]::IsNullOrWhiteSpace($ans) -or $ans -match '^[Yy]') {
                    & $winget.Source install -e --id Python.Python.3.12 --accept-package-agreements --accept-source-agreements
                    $py = Find-Python
                }
            }
        }
        if (-not $py) {
            Say-Err "python 3.8+ is required for Python mode."
            Say-Info "install it with:  winget install Python.Python.3.12"
            Say-Info "or download from https://www.python.org/downloads/ (tick 'Add to PATH')"
            exit 1
        }
        Say-Ok "python $(& $py -c 'import platform;print(platform.python_version())')  ($py)"

        $venvDir = Join-Path $dir 'venv'
        $venvPy  = Join-Path $venvDir 'Scripts\python.exe'
        $runPy   = $py

        if (-not (Test-Path $venvPy)) {
            try {
                & $py -m venv $venvDir 2>$null
                if ($LASTEXITCODE -eq 0 -and (Test-Path $venvPy)) {
                    $runPy = $venvPy
                    Say-Ok "created isolated venv: $venvDir"
                } else {
                    Say-Warn "could not create venv; using system Python"
                }
            } catch {
                Say-Warn "could not create venv; using system Python"
            }
        } else {
            $runPy = $venvPy
            Say-Ok "using existing venv: $venvDir"
        }

        if ($runPy -eq $venvPy) {
            try {
                & $runPy -m pip install --quiet --upgrade segno 2>$null
                if ($LASTEXITCODE -eq 0) {
                    Say-Ok "installed segno in venv (QR support enabled)"
                } else {
                    Say-Warn "could not install segno (offline?); QR terminal/PNG may be limited"
                }
            } catch {
                Say-Warn "could not install segno (offline?); QR terminal/PNG may be limited"
            }
        }

        $scriptTmp  = Join-Path $tmpDir 'wormcroc.py'
        $scriptDest = Join-Path $dir 'wormcroc.py'
        if (-not (Get-VerifiedFile -Kind 'raw' -Filename 'wormcroc.py' -DestPath $scriptTmp)) {
            Say-Err "failed to download and verify wormcroc.py from all mirrors"
            exit 1
        }
        Move-Item -Force -Path $scriptTmp -Destination $scriptDest

        $shim = Join-Path $dir 'wormcroc.cmd'
        $shimBody = "@echo off`r`n`"$runPy`" `"%~dp0wormcroc.py`" %*`r`n"
        Set-Content -Path $shim -Value $shimBody -Encoding ASCII -NoNewline
        Say-Ok "created $shim"

        $ps1 = Join-Path $dir 'wormcroc.ps1'
        Set-Content -Path $ps1 -Value "& `"$runPy`" `"$scriptDest`" @args" -Encoding ASCII
        Say-Ok "created $ps1"

        $installedMode = 'python'
        $targetExe = $shim
    }

    # ---- PATH --------------------------------------------------------------
    if ($env:WORMCROC_NO_PATH -ne '1') {
        $userPath = [Environment]::GetEnvironmentVariable('Path', 'User')
        if (-not $userPath) { $userPath = '' }
        $parts = $userPath -split ';' | Where-Object { $_ -ne '' }
        if ($parts -notcontains $dir) {
            $newPath = if ($userPath.TrimEnd(';')) { "$($userPath.TrimEnd(';'));$dir" } else { $dir }
            [Environment]::SetEnvironmentVariable('Path', $newPath, 'User')
            if (($env:Path -split ';') -notcontains $dir) {
                $env:Path = "$env:Path;$dir"
            }
            Say-Ok "added $dir to your user PATH"
        } else {
            Say-Ok "$dir is already on your PATH"
        }
    }

    # ---- engines -----------------------------------------------------------
    function Install-Engine {
        param([string]$Eng)
        if ($Eng -eq 'croc') {
            $winget = Get-Command winget -ErrorAction SilentlyContinue
            $scoop  = Get-Command scoop -ErrorAction SilentlyContinue
            if ($winget) {
                & $winget.Source install -e --id schollz.croc --accept-package-agreements --accept-source-agreements
                return ($LASTEXITCODE -eq 0)
            } elseif ($scoop) {
                & $scoop.Source install croc
                return ($LASTEXITCODE -eq 0)
            }
            return $false
        } elseif ($Eng -eq 'wormhole') {
            $pipx = Get-Command pipx -ErrorAction SilentlyContinue
            $pyCmd = Find-Python
            if ($pipx) {
                & $pipx.Source install magic-wormhole
                return ($LASTEXITCODE -eq 0)
            } elseif ($pyCmd) {
                & $pyCmd -m pip install --user magic-wormhole
                return ($LASTEXITCODE -eq 0)
            }
            return $false
        }
        return $false
    }

    Write-Host ""
    $haveCroc     = [bool](Get-Command croc -ErrorAction SilentlyContinue)
    $haveWormhole = [bool](Get-Command wormhole -ErrorAction SilentlyContinue)

    if ($haveCroc) {
        Say-Ok "croc  $(& croc --version 2>&1 | Select-Object -First 1)"
    } else {
        Say-Warn "croc is not installed"
    }
    if ($haveWormhole) {
        Say-Ok "wormhole  $(& wormhole --version 2>&1 | Select-Object -First 1)"
    } else {
        Say-Warn "wormhole is not installed"
    }

    $engPref = if ($env:WORMCROC_INSTALL_ENGINES) { $env:WORMCROC_INSTALL_ENGINES.ToLowerInvariant() } else { '' }
    if ((-not $haveCroc) -or (-not $haveWormhole)) {
        if ($engPref -eq 'none') {
            # skip
        } elseif ($engPref -in @('croc', 'wormhole', 'both')) {
            if ($engPref -in @('croc', 'both') -and -not $haveCroc) {
                if (Install-Engine 'croc') { Say-Ok "installed croc" } else { Say-Warn "failed to auto-install croc" }
            }
            if ($engPref -in @('wormhole', 'both') -and -not $haveWormhole) {
                if (Install-Engine 'wormhole') { Say-Ok "installed wormhole" } else { Say-Warn "failed to auto-install wormhole" }
            }
        } elseif ($isInteractive) {
            if ((-not $haveCroc) -and (-not $haveWormhole)) {
                Say-Info "Neither croc nor wormhole is installed (at least one is required)."
                Say-Info "[1] Install croc (recommended)  [2] Install magic-wormhole  [3] Both  [N] Skip"
                $choice = Read-Host "  choice [1/2/3/N]"
                switch ($choice) {
                    '1' { if (Install-Engine 'croc') { Say-Ok "installed croc" } else { Say-Warn "failed to install croc" } }
                    '2' { if (Install-Engine 'wormhole') { Say-Ok "installed wormhole" } else { Say-Warn "failed to install wormhole" } }
                    '3' {
                        if (Install-Engine 'croc') { Say-Ok "installed croc" } else { Say-Warn "failed to install croc" }
                        if (Install-Engine 'wormhole') { Say-Ok "installed wormhole" } else { Say-Warn "failed to install wormhole" }
                    }
                    default {
                        Say-Info "winget install schollz.croc    (or: scoop install croc)"
                        Say-Info "pip install magic-wormhole"
                    }
                }
            } elseif (-not $haveCroc) {
                $ans = Read-Host "  Install croc as well? [y/N]"
                if ($ans -match '^[Yy]') {
                    if (Install-Engine 'croc') { Say-Ok "installed croc" } else { Say-Warn "failed to install croc" }
                } else {
                    Say-Info "winget install schollz.croc    (or: scoop install croc)"
                }
            } elseif (-not $haveWormhole) {
                $ans = Read-Host "  Install magic-wormhole as well? [y/N]"
                if ($ans -match '^[Yy]') {
                    if (Install-Engine 'wormhole') { Say-Ok "installed wormhole" } else { Say-Warn "failed to install wormhole" }
                } else {
                    Say-Info "pip install magic-wormhole"
                }
            }
        } else {
            if (-not $haveCroc)     { Say-Info "winget install schollz.croc    (or: scoop install croc)" }
            if (-not $haveWormhole) { Say-Info "pip install magic-wormhole" }
        }
    }

    # ---- verify ------------------------------------------------------------
    Write-Host ""
    & $targetExe --version
    if ($LASTEXITCODE -ne 0) {
        Say-Err "the installed file did not run - report at $Repo/issues"
        exit 1
    }
    & $targetExe doctor --no-net *> $null
    if ($LASTEXITCODE -eq 0) {
        Say-Ok "wormcroc doctor --no-net passed"
    } else {
        Say-Warn "wormcroc doctor --no-net reported warnings (run 'wormcroc doctor' for details)"
    }

    # ---- URL handler -------------------------------------------------------
    if ($env:WORMCROC_NO_HANDLER -ne '1') {
        try {
            & $targetExe register-handler *> $null
            if ($LASTEXITCODE -eq 0) {
                Say-Ok "registered wormcroc:// URL handler (HKCU\Software\Classes\wormcroc)"
            } else {
                Say-Warn "could not register wormcroc:// URL handler (run 'wormcroc register-handler' later)"
            }
        } catch {
            Say-Warn "could not register wormcroc:// URL handler (run 'wormcroc register-handler' later)"
        }
    }

    Say-Ok "wormcroc is installed ($installedMode mode)"
    Write-Host "  ------------------------------------------------------------"
    Write-Host "  open a NEW terminal, then run:  wormcroc"
    Write-Host "  docs: $Repo"
    Write-Host ""
} finally {
    Remove-Item -Recurse -Force -ErrorAction SilentlyContinue $tmpDir
}

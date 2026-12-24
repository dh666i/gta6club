param(
    [string]$Python = 'python',
    [string]$GitHub = '',
    [string]$Cache = (Join-Path $PSScriptRoot '.cache\club'),
    [switch]$Offline,
    [switch]$UseCurrentPython
)
$ErrorActionPreference = 'Stop'
Push-Location -LiteralPath $PSScriptRoot
try {
    if ($GitHub -and $GitHub -notmatch '^[\w-][\w.-]*/[\w-][\w.-]*$') { throw 'Expected owner/repository.' }
    if (-not $UseCurrentPython) {
        $venv = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
        if (-not (Test-Path -LiteralPath $venv)) {
            if ($Offline) { throw 'Prepare .venv once before using -Offline.' }
            & $Python -m venv .venv
            if ($LASTEXITCODE) { throw 'Cannot create Python environment.' }
        }
        $Python = $venv
        if (-not $Offline) {
            & $Python -m pip install --disable-pip-version-check --only-binary=:all: -r requirements-build.txt
            if ($LASTEXITCODE) { throw 'Cannot install build dependencies.' }
        }
    }
    $argsForAssets = @('--cache', $Cache)
    if ($Offline) { $argsForAssets += '--offline' }
    & $Python tools/prepare_build.py @argsForAssets
    if ($LASTEXITCODE) { throw 'Build input verification failed.' }
    & $Python tools/fork_catalog.py
    if ($LASTEXITCODE) { throw 'Catalog verification failed.' }
    & $Python tools/community_art.py
    if ($LASTEXITCODE) { throw 'Artwork generation failed.' }
    $stage = Join-Path $PSScriptRoot '.cache\work-input'
    & (Join-Path $PSScriptRoot 'desktop\work-input\build.cmd') (Join-Path $PSScriptRoot '.cache\vicehook') $stage
    if ($LASTEXITCODE) { throw 'Native input build or tests failed.' }
    $hashes = foreach ($name in @('ClubWorkInput.asi', 'ClubWorkKeys.exe')) {
        $file = Join-Path $stage $name
        Copy-Item -LiteralPath $file -Destination (Join-Path $PSScriptRoot 'desktop\work-input') -Force
        (Get-FileHash -LiteralPath $file -Algorithm SHA256).Hash.ToLowerInvariant()
    }
    $hashFile = Join-Path $PSScriptRoot 'launcher\_native_hashes.py'
    [IO.File]::WriteAllText($hashFile, "ADAPTER = '$($hashes[0])'" + [Environment]::NewLine + "KEYS = '$($hashes[1])'" + [Environment]::NewLine, [Text.Encoding]::ASCII)
    & (Join-Path $PSScriptRoot 'build.ps1') -Python $Python
    if ($LASTEXITCODE) { throw 'Desktop build failed.' }
    $package = @('tools/pack_community.py')
    if ($GitHub) { $package += @('--github', $GitHub) }
    & $Python @package
    if ($LASTEXITCODE) { throw 'Single-file packaging failed.' }
} finally {
    Pop-Location
}

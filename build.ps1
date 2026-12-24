param([string]$Python = "python")
$ErrorActionPreference = 'Stop'
Push-Location $PSScriptRoot
try {
    $csc = Join-Path $env:WINDIR 'Microsoft.NET\Framework64\v4.0.30319\csc.exe'
    if (-not (Test-Path $csc)) { throw 'The .NET Framework x64 compiler is required.' }
    $stage = Join-Path ([IO.Path]::GetTempPath()) ('gta6club-build-' + [Guid]::NewGuid().ToString('N'))
    [void][IO.Directory]::CreateDirectory($stage)
    try {
        & $csc /nologo /target:library /optimize+ "/out:$stage\ClubPromptArt.dll" /r:System.Drawing.dll /r:System.IO.Compression.dll /r:System.IO.Compression.FileSystem.dll desktop\keycaps\ClubPromptArt.cs
        if ($LASTEXITCODE) { throw 'The in-game prompt artwork library did not build.' }
        [IO.File]::Copy((Join-Path $stage 'ClubPromptArt.dll'), (Join-Path $PSScriptRoot 'desktop\keycaps\ClubPromptArt.dll'), $true)
        & $Python tools/run_tests.py
        if ($LASTEXITCODE) { throw 'The launcher tests failed.' }
        & $Python tools/build_native.py $stage
        if ($LASTEXITCODE) { throw 'The native Club controllers did not build. The build requires Cython 3 and MSVC x64.' }
        & $Python -m PyInstaller --noconfirm --clean --distpath $stage --workpath (Join-Path $stage 'work') (Join-Path $PSScriptRoot 'backend.spec')
        if ($LASTEXITCODE) { throw 'The local service did not build.' }
        $hostSource = Join-Path $PSScriptRoot 'desktop\Host.cs'
        $resource = & $Python tools/protect_interface.py $stage
        if ($LASTEXITCODE) { throw 'The protected desktop interface did not build.' }
        & $csc /nologo /target:winexe /platform:x64 /optimize+ "/out:$stage\GTA 6 Club.exe" /win32icon:ui\assets\launcher.ico /win32manifest:desktop\app.manifest /r:System.dll /r:System.Core.dll /r:System.Drawing.dll /r:System.Windows.Forms.dll /r:System.Web.Extensions.dll /r:System.IO.Compression.dll "/r:$env:WINDIR\Microsoft.NET\Framework64\v4.0.30319\WPF\PresentationFramework.dll" "/r:$env:WINDIR\Microsoft.NET\Framework64\v4.0.30319\WPF\WindowsBase.dll" /r:desktop\Microsoft.Web.WebView2.Core.dll /r:desktop\Microsoft.Web.WebView2.WinForms.dll "/resource:$stage\interface.bin,$resource" "$stage\InterfaceKey.cs" desktop\PackedInterface.cs $hostSource
        if ($LASTEXITCODE) { throw 'The desktop window did not build.' }
        [IO.File]::Copy((Join-Path $stage 'backend.exe'), (Join-Path $PSScriptRoot 'desktop\backend.exe'), $true)
        [IO.File]::Copy((Join-Path $stage 'GTA 6 Club.exe'), (Join-Path $PSScriptRoot 'GTA 6 Club.exe'), $true)
    } finally {
        $full = [IO.Path]::GetFullPath($stage)
        if ([IO.Path]::GetDirectoryName($full).TrimEnd('\') -eq [IO.Path]::GetTempPath().TrimEnd('\') -and [IO.Path]::GetFileName($full) -like 'gta6club-build-*') {
            Remove-Item -LiteralPath $full -Recurse -Force
        }
    }
} finally { Pop-Location }


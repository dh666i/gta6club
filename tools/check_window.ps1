# Run in Windows PowerShell after build.ps1. Use the real window frame without
# starting the launcher, its backend or a game. The panel stands in for WebView2.
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Windows.Forms
$hostPath = Join-Path (Split-Path -Parent $PSScriptRoot) 'GTA 6 Club.exe'
$frame = [Reflection.Assembly]::LoadFrom($hostPath).GetType('GTA6Club.ClubWindow', $true)
$window = [Activator]::CreateInstance($frame, [object[]]@(760, 540))
try {
    $window.Opacity = 0
    $window.ShowInTaskbar = $false
    $window.StartPosition = 'CenterScreen'
    $window.Size = [Drawing.Size]::new(1240, 840)
    $view = [Windows.Forms.Panel]::new()
    $view.Dock = 'Fill'
    $window.Controls.Add($view)
    $window.Show()
    [Windows.Forms.Application]::DoEvents()
    $original = $window.Bounds
    foreach ($state in 'Normal','Normal','Maximized','Normal') {
        $window.WindowState = $state
        [Windows.Forms.Application]::DoEvents()
        $before = $window.Bounds
        $viewport = $view.Size
        if ($state -eq 'Normal' -and $before -ne $original) {
            throw "Window grew after restore. Expected $original, got $before"
        }
        $window.WindowState = 'Minimized'
        [Windows.Forms.Application]::DoEvents()
        if ($view.Size -ne $viewport) {
            throw "Minimize resized the viewport from $viewport to $($view.Size)"
        }
        $window.WindowState = $state
        [Windows.Forms.Application]::DoEvents()
        if ($window.Bounds -ne $before -or $view.Size -ne $viewport) {
            throw "Restore changed the window from $before to $($window.Bounds)"
        }
    }
    Write-Output "Window restore checks passed. Normal bounds $original"
} finally {
    $window.Dispose()
}

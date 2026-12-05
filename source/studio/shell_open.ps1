# Paths arrive as JSON data, never interpolated commands.
$ErrorActionPreference = 'Stop'
$config = $env:MINIMAX_SHELL_OPEN | ConvertFrom-Json
$target = [IO.Path]::GetFullPath($config.path)
$folder = if ($config.select) { [IO.Path]::GetDirectoryName($target) } else { $target }
if (-not [IO.Directory]::Exists($folder)) { throw 'Directory does not exist.' }
if ($config.select -and -not [IO.File]::Exists($target)) { throw 'File does not exist.' }
Add-Type -Path (Join-Path $PSScriptRoot 'native_dialog.cs')
$owners = @()
foreach ($browser in (Get-CimInstance Win32_Process -Filter "Name='chrome.exe' OR Name='msedge.exe'")) {
    if ($browser.CommandLine -and [StudioNativeDialog]::MatchesProfile($browser.CommandLine, $config.root)) {
        $owners += [int]$browser.ProcessId
    }
}
$owner = [StudioNativeDialog]::FindOwner([int[]]$owners)
$shell = New-Object -ComObject Shell.Application
function Find-FolderWindow {
    foreach ($candidate in @($shell.Windows())) {
        try {
            $path = $candidate.Document.Folder.Self.Path
            if ($path -and [String]::Equals($path.TrimEnd('\'), $folder.TrimEnd('\'), [StringComparison]::OrdinalIgnoreCase)) { return $candidate }
        } catch { } # A user may close a shell window while it is enumerated.
    }
}
$window = Find-FolderWindow
if (-not $window) {
    $shell.ShellExecute($folder, '', '', 'open', 4) # SW_SHOWNOACTIVATE; Raise handles Studio activation.
    $deadline = [DateTime]::UtcNow.AddSeconds(10)
    do {
        Start-Sleep -Milliseconds 100
        $window = Find-FolderWindow
    } while (-not $window -and [DateTime]::UtcNow -lt $deadline)
}
if (-not $window) { throw 'Explorer did not expose the requested folder.' }
if ($config.select) {
    $item = $window.Document.Folder.ParseName([IO.Path]::GetFileName($target))
    if (-not $item) { throw 'Explorer did not expose the requested file.' }
    $window.Document.SelectItem($item, 29) # select, deselect others, ensure visible, focus
}
if (-not [StudioNativeDialog]::Raise([IntPtr]::new([long]$window.HWND), $owner)) {
    throw 'Explorer could not be activated.'
}

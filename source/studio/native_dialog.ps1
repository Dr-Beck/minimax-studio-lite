# Parameters are JSON data, never interpolated shell source.
$ErrorActionPreference = 'Stop'
$config = $env:MINIMAX_NATIVE_DIALOG | ConvertFrom-Json
Add-Type -Path (Join-Path $PSScriptRoot 'native_dialog.cs')
$owners = @()
if ($config.root) {
    foreach ($browser in (Get-CimInstance Win32_Process -Filter "Name='chrome.exe' OR Name='msedge.exe'")) {
        if ($browser.CommandLine -and [StudioNativeDialog]::MatchesProfile($browser.CommandLine, $config.root)) {
            $owners += [int]$browser.ProcessId
        }
    }
}
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
if ($config.filters) {
    $names = @($config.filters | ForEach-Object { $_.name })
    $patterns = @($config.filters | ForEach-Object { $_.pattern })
    $selected = [StudioNativeDialog]::ChoosePaths($config.title, $config.initial_path, $false,
        [bool]$config.multiple, [string[]]$names, [string[]]$patterns, [int[]]$owners)
    [Console]::Write((ConvertTo-Json -InputObject @($selected) -Compress))
} else {
    [Console]::Write([StudioNativeDialog]::Choose($config.title, $config.initial_path, [bool]$config.folder, [int[]]$owners))
}

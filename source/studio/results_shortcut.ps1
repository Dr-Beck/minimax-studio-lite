$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
$item = $env:MINIMAX_RESULT_SHORTCUT | ConvertFrom-Json
$shell = New-Object -ComObject WScript.Shell
if ($item.inspect) {
    $existing = $shell.CreateShortcut([string]$item.inspect)
    [Console]::Out.Write($existing.TargetPath)
    exit 0
}
$link = $shell.CreateShortcut([string]$item.target)
$link.TargetPath = [string]$item.source
$link.Save()

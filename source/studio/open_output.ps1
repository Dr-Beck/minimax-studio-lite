# Compatibility entry point for cumulative updates and old encoded callers.
# Resolve from the supplied Output path: an encoded invocation has no PSScriptRoot.
$ErrorActionPreference = 'Stop'
$folder = [IO.Path]::GetFullPath($env:MINIMAX_OUTPUT_FOLDER).TrimEnd('\')
$root = [IO.Path]::GetDirectoryName($folder)
$env:MINIMAX_SHELL_OPEN = @{path=$folder; select=$false; root=$root} | ConvertTo-Json -Compress
& ([IO.Path]::Combine($root, 'studio', 'shell_open.ps1'))

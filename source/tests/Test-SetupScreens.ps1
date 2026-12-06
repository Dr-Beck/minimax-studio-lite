# Run on Windows with the .NET Framework C# compiler.
$ErrorActionPreference = 'Stop'
$source = Split-Path $PSScriptRoot
$ui = Join-Path $source 'integrations\release-installer'
$csc = Join-Path $env:WINDIR 'Microsoft.NET\Framework64\v4.0.30319\csc.exe'
$out = Join-Path $PSScriptRoot ("SetupScreens-" + [Guid]::NewGuid().ToString('N') + '.exe')
try {
    $resources = foreach ($name in 'kawaii.png','kawaii-folder.png','kawaii-finish.png') {
        "/resource:$ui\$name,$name"
    }
    & $csc /nologo /codepage:65001 "/out:$out" @resources "/resource:$source\frontend\studio-icon.png,studio-icon.png" "$ui\ComponentTerms.cs" "$PSScriptRoot\SetupScreens.cs"
    if ($LASTEXITCODE) { throw 'Setup screen test failed to compile.' }
    & $out
    if ($LASTEXITCODE) { throw "Setup screen test failed ($LASTEXITCODE)." }
} finally {
    if (Test-Path -LiteralPath $out) { Remove-Item -LiteralPath $out }
}

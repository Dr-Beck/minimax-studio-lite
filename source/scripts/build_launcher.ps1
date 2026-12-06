param([string]$OutputPath = "")
$ErrorActionPreference = 'Stop'
$studioRoot = Split-Path -Parent $PSScriptRoot
$compiler = Join-Path $env:WINDIR 'Microsoft.NET\Framework64\v4.0.30319\csc.exe'
if (-not (Test-Path -LiteralPath $compiler)) { throw 'C# compiler is not installed.' }
if (-not $OutputPath) { $OutputPath = Join-Path $studioRoot 'runtime\build\MiniMax Studio.exe' }
$OutputPath = [IO.Path]::GetFullPath($OutputPath)
$workspacePrefix = [IO.Path]::GetFullPath($studioRoot).TrimEnd('\') + '\'
if (-not $OutputPath.StartsWith($workspacePrefix, [StringComparison]::OrdinalIgnoreCase)) {
    throw 'Launcher output must stay inside Studio.'
}
New-Item -ItemType Directory -Path (Split-Path -Parent $OutputPath) -Force | Out-Null
& $compiler /nologo /codepage:65001 /target:winexe /platform:anycpu /optimize+ `
    /reference:System.Drawing.dll /reference:System.Windows.Forms.dll /reference:System.Management.dll /reference:System.Web.Extensions.dll `
    ("/win32icon:" + (Join-Path $studioRoot 'frontend\favicon.ico')) `
    ("/out:" + $OutputPath) (Join-Path $studioRoot 'scripts\Launcher.cs') `
    (Join-Path $studioRoot 'scripts\UpdateWindow.cs') (Join-Path $studioRoot 'scripts\LauncherAssemblyInfo.cs')
if ($LASTEXITCODE -ne 0) { throw 'Launcher build failed.' }
Write-Output $OutputPath

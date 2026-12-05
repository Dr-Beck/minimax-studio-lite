param(
    [Parameter(Mandatory = $true)]
    [string]$JobPath
)

$ErrorActionPreference = "Stop"
[Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false)
$OutputEncoding = [Console]::OutputEncoding
$workspace = [IO.Path]::GetFullPath((Split-Path -Parent $PSScriptRoot))
$jobFile = [IO.Path]::GetFullPath($JobPath)

function Assert-WorkspacePath([string]$Path, [string]$Label) {
    $full = [IO.Path]::GetFullPath($Path)
    if (-not $full.StartsWith($workspace.TrimEnd('\') + '\', [StringComparison]::OrdinalIgnoreCase)) {
        throw "$Label must stay inside MiniMax Studio: $full"
    }
    return $full
}

if (-not (Test-Path -LiteralPath $jobFile -PathType Leaf)) {
    throw "Master job does not exist: $jobFile"
}

$job = Get-Content -LiteralPath $jobFile -Raw -Encoding UTF8 | ConvertFrom-Json
if (-not $job.inputs -or $job.inputs.Count -lt 1) { throw "Master job requires a non-empty inputs array." }
if (-not $job.filter_graph) { throw "Master job requires filter_graph." }
if (-not $job.output) { throw "Master job requires output." }

$inputs = @()
foreach ($inputPath in $job.inputs) {
    $full = Assert-WorkspacePath ([string]$inputPath) "Input"
    if (-not (Test-Path -LiteralPath $full -PathType Leaf)) { throw "Input does not exist: $full" }
    $inputs += $full
}

$filterPath = Assert-WorkspacePath ([string]$job.filter_graph) "Filter graph"
if (-not (Test-Path -LiteralPath $filterPath -PathType Leaf)) { throw "Filter graph does not exist: $filterPath" }
$filterGraph = [IO.File]::ReadAllText($filterPath).Trim()
if (-not $filterGraph) { throw "Filter graph is empty: $filterPath" }

$output = Assert-WorkspacePath ([string]$job.output) "Output"
$outputDirectory = Split-Path -Parent $output
New-Item -ItemType Directory -Path $outputDirectory -Force | Out-Null
$temporary = Join-Path $outputDirectory (".{0}.rendering{1}" -f [IO.Path]::GetFileNameWithoutExtension($output), [IO.Path]::GetExtension($output))
$temporary = Assert-WorkspacePath $temporary "Temporary output"
if (Test-Path -LiteralPath $temporary) { Remove-Item -LiteralPath $temporary -Force }

$ffmpeg = Join-Path $workspace 'runtime\bin\ffmpeg.exe'
$ffprobe = Join-Path $workspace 'runtime\bin\ffprobe.exe'
$videoMap = if ($job.video_map) { [string]$job.video_map } else { "[vout]" }
$audioMap = if ($job.audio_map) { [string]$job.audio_map } else { "[aout]" }
$width = if ($job.expected.width) { [int]$job.expected.width } else { 1080 }
$height = if ($job.expected.height) { [int]$job.expected.height } else { 1920 }
$fps = if ($job.expected.fps) { [int]$job.expected.fps } else { 60 }
$sampleRate = if ($job.expected.sample_rate) { [int]$job.expected.sample_rate } else { 48000 }
$channels = if ($job.expected.channels) { [int]$job.expected.channels } else { 2 }
$expectedFrames = if ($job.expected.frames) { [int]$job.expected.frames } else { 0 }

$arguments = @("-hide_banner", "-y")
foreach ($inputPath in $inputs) { $arguments += @("-i", $inputPath) }
$arguments += @(
    "-filter_complex", $filterGraph,
    "-map", $videoMap,
    "-map", $audioMap,
    "-c:v", "libx264",
    "-preset", "fast",
    "-crf", "18",
    "-profile:v", "high",
    "-level", "4.2",
    "-pix_fmt", "yuv420p",
    "-r", [string]$fps,
    "-c:a", "aac",
    "-b:a", "256k",
    "-ar", [string]$sampleRate,
    "-ac", [string]$channels,
    "-movflags", "+faststart",
    $temporary
)

try {
    & $ffmpeg @arguments
    if ($LASTEXITCODE -ne 0) { throw "FFmpeg master render failed with exit code $LASTEXITCODE." }

    $probeText = & $ffprobe -v error -count_frames -show_entries "format=duration:stream=index,codec_type,width,height,r_frame_rate,sample_rate,channels,nb_read_frames" -of json -- $temporary
    if ($LASTEXITCODE -ne 0) { throw "FFprobe failed for rendered master." }
    $probe = $probeText | ConvertFrom-Json
    $video = $probe.streams | Where-Object codec_type -eq "video" | Select-Object -First 1
    $audio = $probe.streams | Where-Object codec_type -eq "audio" | Select-Object -First 1
    if (-not $video -or -not $audio) { throw "Rendered master must contain both video and audio." }
    if ([int]$video.width -ne $width -or [int]$video.height -ne $height) {
        throw "Rendered size is $($video.width)x$($video.height), expected ${width}x${height}."
    }
    if ([string]$video.r_frame_rate -ne "${fps}/1") {
        throw "Rendered frame rate is $($video.r_frame_rate), expected ${fps}/1."
    }
    if ($expectedFrames -gt 0 -and [int]$video.nb_read_frames -ne $expectedFrames) {
        throw "Rendered frame count is $($video.nb_read_frames), expected $expectedFrames."
    }
    if ([int]$audio.sample_rate -ne $sampleRate -or [int]$audio.channels -ne $channels) {
        throw "Rendered audio is $($audio.sample_rate) Hz / $($audio.channels) channels, expected $sampleRate Hz / $channels channels."
    }

    & $ffmpeg -v error -i $temporary -map 0:v:0 -map 0:a:0 -f null -
    if ($LASTEXITCODE -ne 0) { throw "Rendered master failed the mandatory full decode check." }

    Move-Item -LiteralPath $temporary -Destination $output -Force
    [pscustomobject]@{
        status = "PASS"
        output = $output
        duration = [double]$probe.format.duration
        video = "${width}x${height} ${fps}fps"
        frames = [int]$video.nb_read_frames
        audio = "$sampleRate Hz ${channels}ch"
        full_decode = $true
    } | ConvertTo-Json -Depth 5
}
catch {
    if (Test-Path -LiteralPath $temporary) { Remove-Item -LiteralPath $temporary -Force }
    throw
}

#requires -Version 7.2
# Run -StartupOnly once on a new GPU or after a removal. Stop on failure.
[CmdletBinding()]
param(
    [Parameter(Mandatory)][ValidateSet('Local','Stream')][string]$Product,
    [Parameter(Mandatory)][ValidatePattern('^[0-9a-f]{64}$')][string]$ProbeSha256,
    [Parameter(Mandatory)][ValidatePattern('^[0-9a-f]{64}$')][string]$MotionSha256,
    [Parameter(Mandatory)][string]$OutputDirectory,
    [switch]$CheckAvailability,
    [switch]$StartupOnly,
    [switch]$TimelineOnly,
    [switch]$DebugLayer
)
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
if ($DebugLayer -and !$StartupOnly) { throw 'DebugLayer is for the one-shot startup test only' }
if ($TimelineOnly -and ($StartupOnly -or $CheckAvailability)) { throw 'TimelineOnly uses only the two independent MF readers' }
$kind = if ($TimelineOnly) { 'timeline' } elseif ($StartupOnly) { if ($CheckAvailability) { 'startup-ci' } else { 'startup' } } else { 'hardware' }
$logFile = if ($TimelineOnly) { 'native-timeline.log' } elseif ($StartupOnly) { 'native-startup.log' } else { 'native-video.log' }
. (Join-Path $PSScriptRoot 'login-storage.ps1')
$dist = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '../../dist')).Path
$binary = "BloodCue${Product}Probe.exe"
$state = if ($Product -eq 'Stream') { 'BloodCueStream' } else { 'NiconeonBlood' }
if (Test-Path -LiteralPath $OutputDirectory) { throw 'Choose a fresh output folder' }
$dest = (New-Item -ItemType Directory -Path $OutputDirectory).FullName
$trial = Join-Path ([IO.Path]::GetTempPath()) ('BloodCue-HD-' + [guid]::NewGuid().ToString('N'))
[void][IO.Directory]::CreateDirectory($trial)
try {
    $exe = Join-Path $trial $binary
    $clip = Join-Path $trial 'sync.mp4'
    Copy-Item -LiteralPath (Join-Path $dist $binary) -Destination $exe
    Copy-Item -LiteralPath (Join-Path $dist 'daily-motion.mp4') -Destination $clip
    if ((Get-FileHash -Algorithm SHA256 -LiteralPath $exe).Hash -ne $ProbeSha256 -or
        (Get-FileHash -Algorithm SHA256 -LiteralPath $clip).Hash -ne $MotionSha256) {
        throw 'The probe or moving clip differs from the CI build'
    }
    $profile = Join-Path $trial "BloodCue${Product}Probe-Hardware"
    $start = [Diagnostics.ProcessStartInfo]::new()
    $start.FileName = $exe
    $start.WorkingDirectory = $trial
    $start.UseShellExecute = $false
    $start.RedirectStandardOutput = $true
    $start.RedirectStandardError = $true
    foreach ($name in @($start.Environment.Keys)) {
        if ($name -match '^BLOOD(CUE)?_') { [void]$start.Environment.Remove($name) }
    }
    foreach ($arg in '--profile-dir',$profile,'--demo') { $start.ArgumentList.Add($arg) }
    $start.Environment['BLOOD_TRACE'] = '1'
    $start.Environment['BLOODCUE_CONTRACT'] = '1'
    $start.Environment['BLOODCUE_RENDER_STEP'] = $kind
    if ($DebugLayer) { $start.Environment['BLOODCUE_DEBUG_LAYER'] = '1' }
    if (!$StartupOnly -and !$TimelineOnly) { $start.Environment['BLOODCUE_SAVE_FRAMES'] = '1' }
    $p = [Diagnostics.Process]::Start($start)
    try {
        $stdout = $p.StandardOutput.ReadToEndAsync()
        $stderr = $p.StandardError.ReadToEndAsync()
        $timeout = if ($StartupOnly) { 45000 } else { 100000 }
        $timedOut = !$p.WaitForExit($timeout)
        if ($timedOut) { $p.Kill($true); $p.WaitForExit() }
        $trace = $stdout.GetAwaiter().GetResult()
        $lines = @($trace -split '\r?\n' | Where-Object { $_ -cmatch '^(renderer|display|pipeline|event|h264|error|contract|probe|recovery|candidate|support|texture|dred|debug)=' })
        $lines | Set-Content -LiteralPath (Join-Path $dest $logFile) -Encoding utf8
        $lines | Where-Object { $_ -cmatch '^(renderer|pipeline|error|contract|h264|probe|candidate|support|texture|dred|debug)=' } | Write-Output
        $code = $p.ExitCode
        if ($timedOut) { throw "Probe timed out. Do not retry. See $logFile." }
    } finally {
        if (!$p.HasExited) { $p.Kill($true); $p.WaitForExit() }
        $p.Dispose()
    }
    $folder = Join-Path $profile $state
    Assert-LoginStorage $folder
    $devices = @($lines | Where-Object { $_ -cmatch '^renderer=' })
    if ($TimelineOnly) {
        # Only the pinned local MP4 is accepted. Keep this separate from
        # a native graphics pass even when running on a capable machine.
        $edges = @($lines -cmatch '^probe=avc-range-')
        if ($code -ne 0 -or $devices.Count -or $lines -cmatch '^(candidate|h264|texture|pipeline|display|error)=' -or
            $lines -cnotcontains 'contract=renderer-avc-boundaries' -or
            $lines -cnotcontains 'contract=renderer-mp4-timeline' -or $edges.Count -ne 11 -or
            !($edges -cmatch '^probe=avc-range-19999999-request-19833333-raw-\d+-shift-\d+-poc-238-start-19833333-next-20000000$') -or
            !($edges -cmatch '^probe=avc-range-20000000-request-20000000-raw-\d+-shift-\d+-poc-0-start-20000000-next-20166667$') -or
            !($edges -cmatch '^probe=avc-range-20166667-request-20166667-raw-\d+-shift-\d+-poc-2-start-20166667-next-20333333$') -or
            @($lines -cmatch '^probe=ordinal-\d+-raw-\d+-bytes-3110400-crc-(\d+)-expected-\1$').Count -ne 8) {
            throw "Compressed timeline or independent NV12 reference failed, exit $code. See native-timeline.log."
        }
        Write-Output 'verified=mf-timeline-and-reference-only'
        return
    }
    if ($StartupOnly) {
        $first = @($lines -cmatch '^probe=startup-frame index=1 fence=1 presented=[1-9]\d* draws=1 glyphs=[1-9]\d* uploaded=0 nv12=0$')
        $second = @($lines -cmatch '^probe=startup-frame index=2 fence=(?:[2-9]|[1-9]\d+) presented=(?:[2-9]|[1-9]\d+) draws=(?:[2-9]|[1-9]\d+) glyphs=[1-9]\d* uploaded=0 nv12=0$')
        $submits = @($lines -cmatch '^probe=startup-submit draws=[1-9]\d* shapes=[1-9]\d* nv12=0 glyphs=[1-9]\d* photos=\d+$')
        if ($code -ne 0 -or $devices.Count -ne 1 -or
            $devices[0] -cnotmatch '^renderer=D3D12Native requested=D3D12Native fallback=false reason=startup .* compose=D3D12 present=D3D12 d3d11_device=false d2d_target=false$' -or
            (!$CheckAvailability -and $devices[0] -cnotmatch 'warp=false adapter=hardware vendor_id=(?!5140 |0 )\d+ ') -or
            $lines -cnotcontains "contract=renderer-$kind" -or
            $lines -cnotcontains 'probe=startup-edges pixels=13 atlas_bytes=33554432 photos_held=2 released=2' -or
            !($lines -cmatch '^candidate=D3D12 .* same_adapter=true$') -or !($lines -cmatch '^dred=(enabled|unavailable) ') -or
            $lines -cmatch '^(h264=|debug=message severity=[01] |debug=validation .* errors=[1-9]|error=|dred=device )' -or
            $first.Count -ne 1 -or $second.Count -ne 1 -or $submits.Count -lt 3) {
            throw "Startup failed, probe exit $code. Stop without repeating. See native-startup.log."
        }
        if ($CheckAvailability) { Write-Output 'verified=ci-startup-graphics-only' }
        else { Write-Output 'verified=hardware-startup-graphics-only' }
        return
    }
    if ($CheckAvailability -and $code -eq 94 -and $devices.Count -eq 1 -and
        $devices[0] -cmatch '^renderer=D3D11 requested=D3D12Native fallback=true reason=init ' -and
        $lines -ccontains 'error=no-D3D12-H264-adapter' -and $lines -ccontains 'probe=hardware-selection-failed') {
        Write-Warning 'D3D12 Video unavailable. Only D3D11 fallback was observed.'
        return
    }
    $accepted = @($lines | Where-Object { $_ -cmatch '^h264=accepted .* same_adapter=true same_device=true .* output_format=NV12 output_w=1920 output_h=1088 .* visible_x=0 visible_y=0 visible_w=1920 visible_h=1080 .* decoded_cpu_transfer=false gpu_copy=false ' })
    $planes = @($lines | Where-Object { $_ -cmatch '^probe=nv12-pts-\d+-bytes-3110400-changed-0-peak-0-crc-\d+$' })
    $landings = @($lines | Where-Object { $_ -cmatch '^probe=landing-' } | ForEach-Object { ($_ -split '-serial-')[0] })
    $identities = @($lines -cmatch '^probe=aperture-(\d+)-observed-\1-y-0-uv-0-crc-(\d+)-expected-\2$')
    $details = @($lines -cmatch '^probe=landing_detail .* same_output=true$')
    $clocks = @($lines | Where-Object { $_ -cmatch '^display=D3D12Native .* voice=true .* decode_completed=[1-9]\d* decode_status=0 .* same_output=true underruns=0$' })
    if ($code -ne 0 -or $devices.Count -ne 1 -or
        $devices[0] -cnotmatch '^renderer=D3D12Native requested=D3D12Native fallback=false reason=startup warp=false adapter=hardware vendor_id=(?!5140 |0 )\d+ .* d3d11_device=false d2d_target=false$' -or
        $lines -cnotcontains 'pipeline=D3D12Native decode=D3D12Video convert=D3D12 compose=D3D12 present=D3D12 fallback=false' -or
        $lines -cnotcontains 'contract=renderer-hardware-pixels' -or $lines -cnotcontains 'contract=renderer-hardware' -or
        ($landings -join ',') -cne 'probe=landing-120-IDR,probe=landing-373-B,probe=landing-65-B,probe=landing-300-P' -or
        $accepted.Count -ne 1 -or $planes.Count -ne 4 -or $identities.Count -ne 4 -or $details.Count -ne 4 -or
        !($details -cmatch '^probe=landing_detail frame=120 target=20000000 requested=20000000 raw_pts=\d+ shift=\d+ pts=20000000 next_pts=20166667 poc=0 ') -or
        $clocks.Count -lt 2 -or $lines -cmatch '\bunderruns=[1-9]') {
        throw "Hardware pixels, audio or device evidence missing. Probe exit $code. See native-video.log."
    }
    & (Join-Path $PSScriptRoot 'save-synthetic-frames.ps1') -Source $folder -Destination $dest -Prefix native
    Write-Output 'verified=hardware-video-pixels'
} finally {
    Remove-Item -LiteralPath $trial -Recurse -Force
}

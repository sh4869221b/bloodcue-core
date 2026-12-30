#requires -Version 7.2
# Optional hardware-only probe. Test the packaged ZIP with renderer.py first.
[CmdletBinding()]
param(
    [Parameter(Mandatory)][ValidateSet('Local','Stream')][string]$Product,
    [Parameter(Mandatory)][ValidatePattern('^[0-9a-f]{64}$')][string]$ProbeSha256,
    [Parameter(Mandatory)][ValidatePattern('^[0-9a-f]{64}$')][string]$MotionSha256,
    [Parameter(Mandatory)][string]$OutputDirectory,
    [switch]$CheckAvailability
)
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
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
    $start.Environment['BLOODCUE_RENDER_STEP'] = 'hardware'
    $start.Environment['BLOODCUE_SAVE_FRAMES'] = '1'
    $p = [Diagnostics.Process]::Start($start)
    try {
        $stdout = $p.StandardOutput.ReadToEndAsync()
        $stderr = $p.StandardError.ReadToEndAsync()
        if (!$p.WaitForExit(100000)) { throw 'Hardware probe timed out' }
        $trace = $stdout.GetAwaiter().GetResult()
        $lines = @($trace -split '\r?\n' | Where-Object { $_ -cmatch '^(renderer|display|pipeline|event|h264|error|contract|probe|recovery|candidate|support|texture)=' })
        $lines | Set-Content -LiteralPath (Join-Path $dest 'native-video.log') -Encoding utf8
        $lines | Where-Object { $_ -cmatch '^(renderer|pipeline|error|contract|h264|probe|candidate|support|texture)=' } | Write-Output
        $code = $p.ExitCode
    } finally {
        if (!$p.HasExited) { $p.Kill($true); $p.WaitForExit() }
        $p.Dispose()
    }
    $folder = Join-Path $profile $state
    Assert-LoginStorage $folder
    $devices = @($lines | Where-Object { $_ -cmatch '^renderer=' })
    if ($CheckAvailability -and $code -eq 94 -and $devices.Count -eq 1 -and
        $devices[0] -cmatch '^renderer=D3D11 requested=D3D12Native fallback=true reason=init ' -and
        $lines -ccontains 'error=no-D3D12-H264-adapter' -and $lines -ccontains 'probe=hardware-selection-failed') {
        Write-Warning 'D3D12 Video unavailable. Only D3D11 fallback was observed.'
        return
    }
    $accepted = @($lines | Where-Object { $_ -cmatch '^h264=accepted .* same_adapter=true same_device=true .* output_format=NV12 output_w=1920 output_h=1088 .* visible_x=0 visible_y=0 visible_w=1920 visible_h=1080 .* decoded_cpu_transfer=false gpu_copy=false ' })
    $planes = @($lines | Where-Object { $_ -cmatch '^probe=nv12-pts-\d+-bytes-3110400-changed-0-peak-0-crc-\d+$' })
    $landings = @($lines | Where-Object { $_ -cmatch '^probe=landing-' } | ForEach-Object { ($_ -split '-serial-')[0] })
    $clocks = @($lines | Where-Object { $_ -cmatch '^display=D3D12Native .* voice=true .* decode_completed=[1-9]\d* decode_status=0 .* same_output=true underruns=0$' })
    if ($code -ne 0 -or $devices.Count -ne 1 -or
        $devices[0] -cnotmatch '^renderer=D3D12Native requested=D3D12Native fallback=false reason=startup warp=false adapter=hardware vendor_id=(?!5140 |0 )\d+ .* d3d11_device=false d2d_target=false$' -or
        $lines -cnotcontains 'pipeline=D3D12Native decode=D3D12Video convert=D3D12 compose=D3D12 present=D3D12 fallback=false' -or
        $lines -cnotcontains 'contract=renderer-hardware-pixels' -or $lines -cnotcontains 'contract=renderer-hardware' -or
        ($landings -join ',') -cne 'probe=landing-120-IDR,probe=landing-373-B,probe=landing-65-B,probe=landing-300-P' -or
        $accepted.Count -ne 1 -or $planes.Count -ne 4 -or $clocks.Count -lt 2 -or $lines -cmatch '\bunderruns=[1-9]') {
        throw "Hardware pixels, audio or device evidence missing. Probe exit $code. See native-video.log."
    }
    & (Join-Path $PSScriptRoot 'save-synthetic-frames.ps1') -Source $folder -Destination $dest -Prefix native
    Write-Output 'verified=hardware-video-pixels'
} finally {
    Remove-Item -LiteralPath $trial -Recurse -Force
}

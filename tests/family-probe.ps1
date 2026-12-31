#requires -Version 7.2
# Only synthetic media and signed API fixtures are used. Every process
# must prove it completed the expected scenario, including on exit 0.
[CmdletBinding()]
param(
    [Parameter(Mandatory)][ValidateSet('Local','Stream')][string]$Product,
    [Parameter(Mandatory)][ValidatePattern('^[0-9a-f]{64}$')][string]$Sha256,
    [switch]$RequireVoice,
    [ValidateSet('history','resume','gain','combined','disabled','profile-order','account','main-drag','read-audio','read-video','read-empty','read-shallow')]
    [string]$StallCase,
    [ValidateSet(0,300,700,1100,1400,3000)][int]$DelayMs = 0,
    [ValidateSet(1,2)][int]$Rate = 1,
    [string]$LongClip
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'login-storage.ps1')
$root = (Resolve-Path (Join-Path $PSScriptRoot '../..')).Path
$trial = Join-Path ([IO.Path]::GetTempPath()) ('BloodCue-' + [guid]::NewGuid().ToString('N'))
[void][IO.Directory]::CreateDirectory($trial)
$state = if ($Product -eq 'Stream') { 'BloodCueStream' } else { 'NiconeonBlood' }
$file = "BloodCue${Product}Probe.exe"
$exe = Join-Path $trial $file
Copy-Item -LiteralPath (Join-Path $root "dist/$file") -Destination $exe
if ((Get-FileHash -LiteralPath $exe -Algorithm SHA256).Hash -ne $Sha256) { throw "$Product probe mismatch" }
$clip = if ($StallCase -and $LongClip) { $LongClip } else { Join-Path $PSScriptRoot '../testdata/sync.mp4' }
Copy-Item -LiteralPath $clip -Destination (Join-Path $trial 'sync.mp4')

function Invoke-ContractTrial {
    param([string]$Step, [string]$Identity, [string[]]$Markers)
    $profile = Join-Path $trial "BloodCue${Product}Probe-$Identity"
    $start = [Diagnostics.ProcessStartInfo]::new()
    $start.FileName = $exe
    $start.WorkingDirectory = $trial
    $start.UseShellExecute = $false
    $start.RedirectStandardOutput = $true
    $start.RedirectStandardError = $true
    foreach ($argument in '--profile-dir',$profile,'--demo') { $start.ArgumentList.Add($argument) }
    # Never inherit a diagnostic selector or an opt-in network flag.
    foreach ($key in @($start.Environment.Keys)) {
        if ($key -match '^BLOOD(CUE)?_') { [void]$start.Environment.Remove($key) }
    }
    $start.Environment['BLOOD_TRACE'] = '1'
    if ($Step -in 'contract','scene','stall') {
        $start.Environment['BLOODCUE_CONTRACT'] = '1'
        if ($Step -eq 'scene') { $start.Environment['BLOODCUE_RENDER_STEP'] = 'scene' }
        if ($Step -eq 'stall') {
            $start.Environment['BLOODCUE_STALL_CASE'] = $StallCase
            $start.Environment['BLOODCUE_STALL_MS'] = "$DelayMs"
            $start.Environment['BLOOD_POC_SPEED'] = "$Rate"
            if ($StallCase -eq 'read-video') { $start.Environment['BLOOD_SOFTWARE'] = '1' }
            if ($LongClip) { $start.Environment['BLOODCUE_STALL_SECONDS'] = '65' }
        }
    } else {
        $start.Environment['BLOODCUE_PROFILE_STEP'] = $Step
        if ($Step -eq 'panels-save') {
            # Exercise the real delayed-replacement race instead of sleeping
            # until it is safe to assume the worker probably finished.
            $start.Environment['BLOODCUE_STALL_CASE'] = 'gain'
            $start.Environment['BLOODCUE_STALL_MS'] = '300'
        }
    }
    $p = [Diagnostics.Process]::Start($start)
    $out = $p.StandardOutput.ReadToEndAsync()
    $err = $p.StandardError.ReadToEndAsync()
    try {
        $timeout = if ($Step -eq 'stall' -and $LongClip) { 95000 } else { 70000 }
        if (-not $p.WaitForExit($timeout)) { throw "$Product $Step timed out" }
        $trace = $out.GetAwaiter().GetResult()
        $lines = @($trace -split '\r?\n' | Where-Object { $_ -cmatch '^(?:contract|probe)=[A-Za-z0-9_-]+$' })
        foreach ($line in $lines) { Write-Host "$Product $line" }
        foreach ($line in $trace -split '\r?\n') {
            if ($line -cmatch '^(?:cost=(?:frame|save|write|document|storage|stored|history|account|reader|decoder)|event=main_drag) (?:[a-z_]+=(?:\d+|true|false) ?)+$') {
                Write-Host "$Product $line"
            }
        }
        if ($p.ExitCode -ne 0) { throw "$Product $Step failed, exit $($p.ExitCode)" }
        foreach ($marker in $Markers) {
            if ($lines -cnotcontains $marker) { throw "$Product $Step missing $marker" }
        }
        if ($Step -eq 'scene') {
            $sceneLog = @($trace -split '\r?\n')
            if (!($sceneLog -cmatch '^dred=device hr=-\d+$') -or
                !($sceneLog -cmatch '^dred=(?:breadcrumbs hr=|unavailable reason=device)')) {
                throw 'Missing removal diagnostics for the D3D12 scene'
            }
        }
        if ($Step -eq 'contract' -and $env:RUNNER_ENVIRONMENT -ceq 'github-hosted') {
            $drags = @($trace -split '\r?\n' | Where-Object { $_ -cmatch '^event=dialog_drag ' })
            if ($drags.Count -ne 2) { throw 'Missing system move or resize loop' }
            foreach ($line in $drags) {
                if ($line -cnotmatch '^event=dialog_drag frames=(\d+) presents=(\d+) from_ms=(\d+) to_ms=(\d+) from_pts=(\d+) to_pts=(\d+) from_cue=(\d+) to_cue=(\d+)$' -or
                    [int]$Matches[1] -lt 6 -or [int]$Matches[2] -lt 6 -or
                    [int]$Matches[4] - [int]$Matches[3] -lt 300 -or [int]$Matches[6] - [int]$Matches[5] -lt 300 -or
                    [int]$Matches[8] - [int]$Matches[7] -lt 300 -or
                    [Math]::Abs([int]$Matches[4] - [int]$Matches[6]) -gt 150 -or
                    [Math]::Abs([int]$Matches[4] - [int]$Matches[8]) -gt 120) {
                    throw "$Product lost frames, cue sync or presentation during a drag"
                }
            }
        }
        if ($Step -eq 'panels-save') {
            $writes = [regex]::Matches($trace, '(?m)^cost=write kind=3 ui=false at_us=\d+ flush_us=(\d+) ')
            if ($writes.Count -lt 2 -or [long]$writes[-1].Groups[1].Value -lt 250000) {
                throw 'Missing delayed preference replacement'
            }
        }
        if ($Step -in 'contract','stall' -and $lines -cnotcontains 'contract=voice-active') {
            if ($RequireVoice -or $lines -cnotcontains 'contract=voice-unavailable') { throw 'Missing voice result' }
            Write-Warning 'No active output endpoint. The PCM clock is synthetic.'
        }
        Assert-LoginStorage (Join-Path $profile $state)
        if ($Step -ceq 'panels-reopen-login') {
            Assert-LoginStorage (Join-Path $profile 'Login' $state) -SyntheticLogin
        }
    } finally {
        if (-not $p.HasExited) { $p.Kill($true); $p.WaitForExit() }
        $p.Dispose()
    }
}

# Keep the existing single-case local measurement command separate from CI.
if ($StallCase) {
    Invoke-ContractTrial 'stall' 'Playback' @('contract=stall-passed')
    return
}
Invoke-ContractTrial 'contract' 'Controls' @('probe=renderer-files-ok','probe=pcm-ring-reuse-ok',
    'contract=live-region-notification-and-release','contract=last-window-resumes-video-audio-cues','contract=passed')
Copy-Item -LiteralPath (Join-Path $PSScriptRoot '../testdata/hd60.mp4') -Destination $trial
Invoke-ContractTrial 'scene' 'Render' @('contract=renderer-avc-mf','probe=nv12-source-software',
    'contract=renderer-scene-pixels','contract=renderer-scene-windows','probe=scene-intentional-device-removal',
    'contract=renderer-scene-recovery','contract=renderer-scene')
Invoke-ContractTrial 'panels-save' 'Reading' @('probe=parked-windows-saved','probe=profile-panels-save-ok')
Invoke-ContractTrial 'panels-reopen-login' 'Reading' @('probe=passive-restore-preserved-player-focus',
    'probe=profile-panels-reopen-ok','probe=visible-only-login-cancel-timeout-callback-offline',
    'probe=unavailable-webview-native-playback-and-list','probe=profile-interactive-ok')

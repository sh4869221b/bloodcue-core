#requires -Version 7.2
# Only synthetic media and signed API fixtures are used. Every process
# must prove it completed the expected scenario, including on exit 0.
[CmdletBinding()]
param(
    [Parameter(Mandatory)][ValidateSet('Local','Stream')][string]$Product,
    [Parameter(Mandatory)][ValidatePattern('^[0-9a-f]{64}$')][string]$Sha256,
    [switch]$RequireVoice,
    [switch]$SaveRendererFrames,
    [ValidateRange(0,100)][int]$ResizeTrials = 0,
    [ValidateSet('history','resume','gain','combined','disabled','profile-order','account','main-drag','read-audio','read-video','read-empty','read-shallow')]
    [string]$StallCase,
    [ValidateSet(0,300,700,1100,1400,3000)][int]$DelayMs = 0,
    [ValidateSet(1,2)][int]$Rate = 1,
    [string]$LongClip,
    [ValidateSet('All','Playback','Session')][string]$Suite = 'All'
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
if ($Suite -ne 'All' -and ($StallCase -or $ResizeTrials -gt 0)) {
    throw 'A single-case diagnostic cannot replace a CI suite.'
}
. (Join-Path $PSScriptRoot 'login-storage.ps1')
$root = (Resolve-Path (Join-Path $PSScriptRoot '../..')).Path
$dist = Join-Path $root 'dist'
$trial = Join-Path ([IO.Path]::GetTempPath()) ('BloodCue-' + [guid]::NewGuid().ToString('N'))
[void][IO.Directory]::CreateDirectory($trial)
$clip = if ($StallCase -and $LongClip) { $LongClip } else { Join-Path $root 'bloodcue-core/testdata/sync.mp4' }
Copy-Item -LiteralPath $clip -Destination (Join-Path $trial 'sync.mp4')
Copy-Item -LiteralPath (Join-Path $root 'bloodcue-core/testdata/hd60.mp4') -Destination $trial
$motion = Join-Path $dist 'daily-motion.mp4'
if (Test-Path -LiteralPath $motion) { Copy-Item -LiteralPath $motion -Destination $trial }
$nonflat = Join-Path $dist 'nonflat.mp4'
if (Test-Path -LiteralPath $nonflat) { Copy-Item -LiteralPath $nonflat -Destination $trial }
Copy-Item -LiteralPath (Join-Path $trial 'sync.mp4') -Destination (Join-Path $trial 'replacement.mp4')

$renderSteps = @('baseline','select-native','missing-runtime','unsupported-native','nonflat','resume-recovery','scene','restore')
function Invoke-ContractTrial {
    param([string]$Exe, [string]$Name, [string]$Step, [string]$Identity, [string[]]$Markers,
          [string]$CaseName = $StallCase, [int]$WaitMs = $DelayMs)
    $profile = Join-Path $trial "BloodCue${Name}Probe-$Identity"
    $state = if ($Name -eq 'Stream') { 'BloodCueStream' } else { 'NiconeonBlood' }
    $start = [Diagnostics.ProcessStartInfo]::new()
    $start.FileName = $Exe
    $start.WorkingDirectory = $trial
    $start.UseShellExecute = $false
    $start.RedirectStandardOutput = $true
    $start.RedirectStandardError = $true
    foreach ($argument in '--profile-dir',$profile,'--demo') { $start.ArgumentList.Add($argument) }
    $start.Environment['BLOOD_TRACE'] = '1'
    if ($Step -in $renderSteps) {
        $start.Environment['BLOODCUE_CONTRACT'] = '1'
        $start.Environment['BLOODCUE_RENDER_STEP'] = $Step
        if ($Step -eq 'scene' -and (Test-Path -LiteralPath $motion)) { $start.Environment['BLOODCUE_TEST_MOTION'] = '1' }
        if ($Step -in 'baseline','scene' -and $SaveRendererFrames) { $start.Environment['BLOODCUE_SAVE_FRAMES'] = '1' }
    } elseif ($Step -eq 'stall') {
        $start.Environment['BLOODCUE_CONTRACT'] = '1'
        $start.Environment['BLOODCUE_STALL_CASE'] = $CaseName
        $start.Environment['BLOODCUE_STALL_MS'] = "$WaitMs"
        $start.Environment['BLOOD_POC_SPEED'] = "$Rate"
        if ($CaseName -eq 'read-video') { $start.Environment['BLOOD_SOFTWARE'] = '1' }
        if ($LongClip) { $start.Environment['BLOODCUE_STALL_SECONDS'] = '65' }
    } elseif ($Step -in 'contract','resize') {
        $start.Environment['BLOODCUE_CONTRACT'] = '1'
        $start.Environment['BLOODCUE_RESIZE_ONLY'] = if ($Step -eq 'resize') { '1' } else { '0' }
    } elseif ($Step -eq 'catalog') {
        $start.Environment['BLOODCUE_CATALOG'] = '1'
    } else {
        $start.Environment['BLOODCUE_PROFILE_STEP'] = $Step
        if ($Step -eq 'panels-save' -and $CaseName -eq 'gain') {
            # The gain probe delays replacements of player-preferences.json.
            $start.Environment['BLOODCUE_STALL_CASE'] = $CaseName
            $start.Environment['BLOODCUE_STALL_MS'] = "$WaitMs"
        }
    }
    $p = [Diagnostics.Process]::Start($start)
    $out = $p.StandardOutput.ReadToEndAsync()
    $err = $p.StandardError.ReadToEndAsync()
    try {
        $timeout = if ($Step -eq 'stall' -and $LongClip) { 95000 } else { 70000 }
        if (-not $p.WaitForExit($timeout)) { throw "$Name $Step timed out" }
        $trace = $out.GetAwaiter().GetResult()
        $lines = @($trace -split '\r?\n' | Where-Object { $_ -cmatch '^(?:contract|probe)=[A-Za-z0-9_-]+$' })
        foreach ($line in $lines) { Write-Host "$Name $line" }
        foreach ($line in $trace -split '\r?\n') {
            if ($line -cmatch '^(?:cost=(?:frame|save|write|document|storage|stored|history|account|reader|decoder)|event=main_drag) (?:[a-z_]+=(?:\d+|true|false) ?)+$') {
                Write-Host "$Name $line"
            }
        }
        if ($Step -in $renderSteps -or $Step -eq 'resize') {
            foreach ($line in $trace -split '\r?\n') {
                if ($line -cmatch '^(renderer=|display=|error=|candidate=|support=|texture=|h264=|recovery=|dred=)') { Write-Host "$Name $line" }
                if ($line -cmatch '^event=tick ') {
                    $clock = $line.Split(' ') | Where-Object { $_ -cmatch '^(?:rate_pct|media_ms|audio_ms|played|submitted_out|queued|underruns)=\d+$' }
                    Write-Host "$Name audio_sample $clock"
                }
            }
            if ($Step -eq 'scene') {
                # Only the synthetic recovery test explicitly removes its device.
                # The startup-only hardware probe must never manufacture a loss.
                $sceneLog = @($trace -split '\r?\n')
                if ($sceneLog -cnotcontains 'probe=scene-intentional-device-removal' -or
                    !($sceneLog -cmatch '^dred=device hr=-\d+$') -or
                    !($sceneLog -cmatch '^dred=(?:breadcrumbs hr=|unavailable reason=device)')) {
                    throw 'Missing removal diagnostics for the synthetic D3D12 scene'
                }
            }
            if ($Step -eq 'resume-recovery') {
                $linesAll = @($trace -split '\r?\n')
                if (-not ($linesAll -cmatch '^renderer=D3D11 requested=D3D12Native fallback=true reason=seek ') -or
                    -not ($linesAll -cmatch '^recovery=ready media_ms=5000 ') -or
                    $linesAll -cnotcontains 'probe=resume-silent-until-present') {
                    throw 'The saved-position voice did not wait for the restored D3D11 picture'
                }
            }
            if ($Step -eq 'nonflat') {
                $linesAll = @($trace -split '\r?\n')
                if (-not ($linesAll -cmatch '^error=H264-(sequence-header|parameters) issue=unsupported$') -or
                    -not ($linesAll -cmatch '^renderer=D3D11 requested=D3D12Native fallback=true reason=format ') -or
                    ($linesAll -cmatch '^h264=accepted')) { throw 'Invalid fallback for non-flat H.264 PPS' }
            }
            if ($Step -in 'resize','baseline','select-native','restore','missing-runtime','unsupported-native') {
                $devices = @($trace -split '\r?\n' | Where-Object { $_ -cmatch '^renderer=' })
                $expected = if ($Step -in 'missing-runtime','unsupported-native') {
                    $reason = if ($Step -eq 'missing-runtime') { 'error=no-D3D12-runtime' } else { 'error=no-D3D12-H264-adapter' }
                    if (($trace -split '\r?\n') -cnotcontains $reason) { throw "Missing $reason" }
                    '^renderer=D3D11 requested=D3D12Native fallback=true reason=init '
                } else {
                    '^renderer=D3D11 requested=D3D11 fallback=false reason=startup '
                }
                if ($devices.Count -ne 1 -or $devices[0] -cnotmatch $expected) {
                    throw "Unexpected renderer in $Step"
                }
            }
        }
        if ($Step -in 'contract','resize','baseline') {
            $drags = @($trace -split '\r?\n' | Where-Object { $_ -cmatch '^event=dialog_drag ' })
            foreach ($line in $drags) { Write-Host "$Name $line" }
            if ($env:RUNNER_ENVIRONMENT -ceq 'github-hosted' -and $p.ExitCode -eq 0) {
                $expected = if ($Step -eq 'resize') { 2 } else { 4 }
                if ($drags.Count -ne $expected) { throw "$Name did not enter all $expected system move/size loops" }
                foreach ($line in $drags) {
                    if ($line -cnotmatch '^event=dialog_drag frames=(\d+) presents=(\d+) from_ms=(\d+) to_ms=(\d+) from_pts=(\d+) to_pts=(\d+) from_cue=(\d+) to_cue=(\d+)$' -or
                        [int]$Matches[1] -lt 6 -or [int]$Matches[2] -lt 6 -or
                        [int]$Matches[4] - [int]$Matches[3] -lt 300 -or [int]$Matches[6] - [int]$Matches[5] -lt 300 -or
                        [int]$Matches[8] - [int]$Matches[7] -lt 300 -or
                        [Math]::Abs([int]$Matches[4] - [int]$Matches[6]) -gt 150 -or
                        [Math]::Abs([int]$Matches[4] - [int]$Matches[8]) -gt 120) {
                        throw "$Name lost frames, cue sync or presentation during a drag"
                    }
                }
            }
        }
        if ($p.ExitCode -ne 0) { throw "$Name $Step failed, exit $($p.ExitCode)" }
        foreach ($marker in $Markers) {
            if ($lines -cnotcontains $marker) { throw "$Name $Step missing $marker" }
        }
        if ($Step -eq 'panels-save' -and $CaseName -eq 'gain') {
            $writes = [regex]::Matches($trace, '(?m)^cost=write kind=3 ui=false at_us=\d+ flush_us=(\d+) ')
            if ($writes.Count -lt 2 -or [long]$writes[-1].Groups[1].Value -lt 250000) {
                throw "$Name missing delayed preference replacement"
            }
        }
        if ($Step -eq 'related') {
            foreach ($request in 'probe=tree-first-public-get','probe=tree-rate-limit') {
                if (@($lines -ceq $request).Count -ne 1) { throw "$Name repeated or missed $request" }
            }
        }
        Assert-LoginStorage (Join-Path $profile $state) -SyntheticLogin:($Step -ceq 'interactive')
        if ($Step -in 'baseline','scene' -and $SaveRendererFrames) {
            $prefix = if ($Step -eq 'scene') { 'native' } else { 'renderer' }
            & (Join-Path $PSScriptRoot 'save-synthetic-frames.ps1') -Source (Join-Path $profile $state) `
                -Destination (Join-Path $dist 'frames') -Prefix $prefix
        }
        if ($Step -in 'resize','stall' -and $RequireVoice -and $lines -cnotcontains 'contract=voice-active') {
            throw "$Name audio output unavailable"
        }
        if ($Step -eq 'contract') {
            if ($lines -ccontains 'contract=voice-active') { return $true }
            if ($RequireVoice -or $lines -cnotcontains 'contract=voice-unavailable') {
                throw "$Name audio output unavailable"
            }
            Write-Warning "$Name has no active audio output. Live voice playback remains unverified here."
            return $false
        }
    } finally {
        if (-not $p.HasExited) { $p.Kill($true); $p.WaitForExit() }
        $p.Dispose()
    }
}

$contract = @(
    'probe=pcm-ring-reuse-ok',
    'contract=live-region-notification-and-release', 'contract=transport-focus-rate-volume-fullscreen',
    'contract=overview-fullscreen-restore-no-browser',
    'contract=windows-video-pixels-clock-overlay','contract=last-window-resumes-video-audio-cues',
    'contract=manual-pause-and-external-focus','contract=shared-ng-list-density-overlay',
    'contract=dialog-switch-and-stop-no-resume',
    'contract=audio-rollback','contract=follow-manual-current-resume-seek',
    'contract=read-long-body-return-no-seek','contract=scoped-ng-context-list-density-overlay',
    'contract=pin-lookup-undo-history-privacy','contract=clipped-preferences-and-volume-edit','contract=watch-state-display-setting','contract=passed'
)
function Test-Renderers([string]$exe, [string]$label) {
    foreach ($step in $renderSteps) {
        if ($step -eq 'nonflat' -and !(Test-Path -LiteralPath $nonflat)) { continue }
        $markers = @("contract=renderer-$step")
        if ($step -eq 'baseline') { $markers += 'contract=renderer-d3d11-pixels' }
        if ($step -eq 'scene') {
            $markers += @('contract=renderer-avc-mf','contract=renderer-scene-pixels','contract=renderer-scene-windows',
                          'contract=renderer-scene-recovery','probe=nv12-source-software')
            if (Test-Path -LiteralPath $motion) { $markers += 'contract=renderer-scene-scaling' }
        }
        Invoke-ContractTrial $exe $label $step 'Render' $markers
    }
}

function Test-Stalls([string]$exe, [string]$label) {
    # Keep each timed operation isolated. A deliberately depleted reader
    # must still service input, report buffering and recover when data returns.
    $cases = @('history','gain','account','read-audio','read-video','read-shallow','profile-order')
    if ($label -eq 'Stream') { $cases += 'resume' }
    if ($env:RUNNER_ENVIRONMENT -ceq 'github-hosted') { $cases += 'main-drag' }
    foreach ($case in $cases) {
        $delay = if ($case -eq 'main-drag') { 0 } else { 300 }
        Write-Host "$label timing case=$case delay=$delay"
        Invoke-ContractTrial $exe $label 'stall' "Timing-$case" @('contract=stall-passed') $case $delay
    }
    foreach ($delay in 700,1400,3000) {
        Write-Host "$label timing case=read-empty delay=$delay"
        Invoke-ContractTrial $exe $label 'stall' "Empty-$delay" @('contract=stall-passed') 'read-empty' $delay
    }
}

function Test-Profiles([string]$exe, [string]$label) {
    Invoke-ContractTrial $exe $label 'related' 'Related' @('probe=tree-tab-keyboard-paging',
        'probe=tree-source-action','probe=tree-empty-offline-stale-rate-limit','probe=profile-related-ok')
    foreach ($step in 'history-seed','history-reopen','history-purged') {
        Invoke-ContractTrial $exe $label $step 'History' @("probe=profile-$step-ok")
    }
    foreach ($step in 'panels-save','panels-reopen','panels-clear') {
        $required = @("probe=profile-$step-ok")
        if ($step -eq 'panels-save') { $required += 'probe=parked-windows-saved' }
        if ($step -eq 'panels-reopen') { $required += 'probe=passive-restore-preserved-player-focus' }
        Invoke-ContractTrial $exe $label $step 'Reading' $required
    }
    Write-Host "$label timing case=panels-save delay=300"
    Invoke-ContractTrial $exe $label 'panels-save' 'SlowReading' @('probe=parked-windows-saved','probe=profile-panels-save-ok') 'gain' 300
    Invoke-ContractTrial $exe $label 'expired-seed' 'Dormant' @('probe=sealed-dormant-session','probe=profile-expired-seed-ok')
    Invoke-ContractTrial $exe $label 'expired-restart' 'Dormant' @('probe=stored-expiry-no-browser-or-check','probe=profile-expired-restart-ok')
    foreach ($step in 'seed','verify','isolated','transient','logout','cleared','interactive','comments') {
        $shared = if ($step -in 'isolated','transient','interactive','comments') { $step } else { 'Session' }
        $required = @("probe=profile-$step-ok")
        if ($step -eq 'cleared') { $required += @('probe=account-order-and-clear-retry','probe=expired-and-offline-switch-restored-previous-login') }
        if ($step -eq 'comments') { $required += @('probe=signed-comments-no-cache','probe=thread-rejection-kept-login','probe=watch-unauthorized-cleared-signed-comments','probe=timeline-guest-fetch-without-overlay') }
        if ($step -eq 'interactive') { $required += @('probe=visible-only-login-cancel-timeout-callback-offline','probe=unavailable-webview-native-playback-and-list') }
        if ($step -eq 'seed') { $required += @('probe=window-layout-saved','probe=remembered-sound-saved') }
        if ($step -eq 'verify') { $required += @('probe=lease-release-and-cooldown-ok','probe=account-retained-after-transient-errors','probe=rejected-switch-retained-verified-session','probe=window-layout-restored','probe=remembered-sound-and-fixed-default','probe=interval-shared-ng-dialog-pause-restored') }
        if ($label -eq 'Stream' -and $step -eq 'verify') { $required += 'probe=signed-search-lists-watch-native-grant' }
        Invoke-ContractTrial $exe $label $step $shared $required
    }
}

function Test-Product([string]$label, [string]$sha) {
    $binary = "BloodCue${label}Probe.exe"
    $exe = Join-Path $trial $binary
    Copy-Item -LiteralPath (Join-Path $dist $binary) -Destination $exe
    if ((Get-FileHash -LiteralPath $exe -Algorithm SHA256).Hash -ne $sha) { throw "$label probe hash mismatch" }
    if ($StallCase) {
        Invoke-ContractTrial $exe $label 'stall' 'Playback' @('contract=stall-passed')
        return
    }
    if ($ResizeTrials -gt 0) {
        # Each sample owns the foreground and a fresh profile. Record the entire
        # distribution even when an individual sample misses the 220 ms gate.
        $failures = 0
        foreach ($i in 1..$ResizeTrials) {
            Write-Host "$label resize_trial=$i"
            try {
                Invoke-ContractTrial $exe $label 'resize' "Resize-$i" @('contract=settings-resize')
            } catch {
                if ($_.Exception.Message -ne "$label resize failed, exit 46") { throw }
                Write-Warning $_.Exception.Message
                $failures++
            }
        }
        if ($failures) { throw "$failures of $ResizeTrials resize trials failed" }
        return
    }

    # Each group has its own profiles. Keep the voice decision and HLS
    # playback on the same machine, and all renderer transitions together.
    $playback = $Suite -in 'All','Playback'
    $session = $Suite -in 'All','Session'
    if ($playback) { Test-Renderers $exe $label }
    if ($session) { $voice = Invoke-ContractTrial $exe $label 'contract' 'Controls' $contract }
    if ($playback) { Test-Stalls $exe $label }
    if ($session) { Test-Profiles $exe $label }
    if ($playback) {
        & python (Join-Path $PSScriptRoot 'comment_loopback.py') --exe $exe --product $label
        if ($LASTEXITCODE -ne 0) { throw "$label automatic comments failed" }
    }
    if ($session -and $label -eq 'Stream') {
        Invoke-ContractTrial $exe $label 'expiry' 'Expiry' @(
            'probe=public-401-private-403-retained','probe=expiry-rejected-stale-list',
            'probe=explicit-login-required-no-browser','probe=profile-expiry-ok'
        )
        Invoke-ContractTrial $exe $label 'catalog' 'Catalog' @(
            'probe=catalog-search-tags-sort','probe=catalog-owner-filter-back-forward',
            'probe=catalog-series-lists-detail-tag','probe=catalog-timed-playback-no-browser','probe=catalog-reselect-kept-time-from-zero-restarted'
        )
        $probe = @((Join-Path $root 'tests/hls_probe.py'),'--fixture',(Join-Path $dist 'mock-hls'),'--exe',$exe)
        & python @probe
        if ($LASTEXITCODE -ne 0) { throw 'Loopback delivery failed.' }
        & python @probe --split
        if ($LASTEXITCODE -ne 0) { throw 'Separate audio and video delivery failed.' }
        foreach ($delay in 300,700) {
            foreach ($mode in '--decode','--journey') {
                & python @probe --split $mode --stall-ms $delay
                if ($LASTEXITCODE -ne 0) { throw "Delayed HLS trial failed for $mode and $delay ms." }
            }
        }
        if ($voice) {
            & python @probe --engine
            if ($LASTEXITCODE -ne 0) { throw 'Native HLS playback failed.' }
            & python @probe --journey --split
            if ($LASTEXITCODE -ne 0) { throw 'Signed search, playback and quality change failed.' }
        } else {
            Write-Warning 'No audio endpoint for HLS playback. Testing real video and PCM readers plus seek without a voice.'
            & python @probe --decode
            if ($LASTEXITCODE -ne 0) { throw 'Media Foundation did not decode and seek HLS.' }
            & python @probe --decode --split
            if ($LASTEXITCODE -ne 0) { throw 'Media Foundation did not decode and seek separate HLS streams.' }
        }
    }
}

Test-Product $Product $Sha256

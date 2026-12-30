#requires -Version 7.2
[CmdletBinding()]
param([Parameter(Mandatory)][ValidatePattern('^[0-9a-f]{64}$')][string]$Sha256, [switch]$Stream)

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
. (Join-Path $PSScriptRoot 'login-storage.ps1')
$root = (Resolve-Path (Join-Path $PSScriptRoot '../..')).Path
$label = if ($Stream) { 'Stream' } else { 'Local' }
$state = if ($Stream) { 'BloodCueStream' } else { 'NiconeonBlood' }
$sourceDir = 'source'
$dist = 'dist'
$archive = Join-Path $root "$dist/BloodCue-$label-win-x64.zip"
if ((Get-FileHash -Algorithm SHA256 -LiteralPath $archive).Hash -ne $Sha256) {
    throw 'The ZIP does not match the Linux build.'
}
$trial = Join-Path ([IO.Path]::GetTempPath()) ('BloodCue-' + [guid]::NewGuid().ToString('N'))
$dest = Join-Path $trial 'portable'
Expand-Archive -LiteralPath $archive -DestinationPath $dest
foreach ($line in Get-Content -LiteralPath (Join-Path $dest 'SHA256SUMS.txt')) {
    if ($line -cnotmatch '^([0-9a-f]{64})  ((?:notices/|docs/|docs/screenshots/)?[A-Za-z0-9_.-]+)$') { throw 'Invalid manifest entry' }
    $hash = $Matches[1]
    $name = $Matches[2]
    if ((Get-FileHash -LiteralPath (Join-Path $dest $name) -Algorithm SHA256).Hash -ne $hash) {
        throw "File changed $name"
    }
}
$coreSHA = (git -C $root rev-parse HEAD:bloodcue-core)
if ($LASTEXITCODE -ne 0 -or $coreSHA -cnotmatch '^[0-9a-f]{40}$' -or
    (Get-Content -Raw (Join-Path $dest 'CORE_COMMIT.txt')).Trim() -cne $coreSHA -or
    (git -C (Join-Path $root 'bloodcue-core') rev-parse HEAD) -cne $coreSHA) {
    throw 'The tested Core checkout does not match the ZIP and application pin.'
}
if ((Get-Content -Raw (Join-Path $dest 'COMMIT.txt')).Trim() -ne (git -C $root rev-parse HEAD)) {
    throw 'Tests and EXE are from different commits.'
}

$binary = Join-Path $dest "BloodCue$label.exe"
$version = [Diagnostics.FileVersionInfo]::GetVersionInfo($binary)
$source = Get-Content -LiteralPath (Join-Path $root "$sourceDir/version.blood") -Raw
if ($source -cnotmatch '(?m)^priv const PROJECT_VERSION:str="([^"]+)"\r?$') {
    throw 'Missing application version.'
}
$expectedVersion = $Matches[1]
if ($version.ProductName -cne "BloodCue $label" -or $version.OriginalFilename -cne "BloodCue$label.exe" -or
    $version.FileVersion -cne $expectedVersion -or $version.IsPreRelease -ne $expectedVersion.Contains('-') -or
    $version.ProductVersion -cne ($version.FileVersion + '+' + (git -C $root rev-parse HEAD))) {
    throw 'The Windows version resource does not identify this build.'
}
$icon = [Drawing.Icon]::ExtractAssociatedIcon($binary)
if (-not $icon) { throw 'Explorer could not load the application icon.' }
try {
    $pixels = $icon.ToBitmap()
    try {
        $ruby = 0
        $white = 0
        foreach ($x in 0..($pixels.Width-1)) {
            foreach ($y in 0..($pixels.Height-1)) {
                $c = $pixels.GetPixel($x, $y)
                if ($c.A -gt 200 -and $c.R -gt 183) {
                    if ($c.G -gt 225 -and $c.B -gt 220) { $white++ }
                    if ($c.G -lt 55 -and $c.B -lt 90) { $ruby++ }
                }
            }
        }
        if ($ruby -lt $pixels.Width*$pixels.Height/6 -or $white -lt 4) {
            throw 'The Explorer icon does not show the application artwork.'
        }
    } finally { $pixels.Dispose() }
} finally { $icon.Dispose() }
Write-Output 'probe=packaged-icon-and-version-ok'

function Invoke-PlayerTrial {
    param([string]$Movie, [string]$Speed, [int]$ExpectedCues, [string]$Name,
          [ValidateSet('Default','Legacy','Reopen','Locked','Future')][string]$Preference = 'Default')
    $profile = Join-Path $trial $Name
    $folder = Join-Path $profile $state
    $renderer = Join-Path $folder 'renderer.json'
    $old = '{"version":1,"renderer":"D3D12"}'
    $future = '{"version":2,"renderer":"D3D12Native"}'
    if ($Preference -in 'Legacy','Locked','Future') {
        [void][IO.Directory]::CreateDirectory($folder)
        $seed = if ($Preference -eq 'Future') { $future } else { $old }
        [IO.File]::WriteAllText($renderer, $seed)
        if ($Preference -eq 'Locked') { [IO.File]::WriteAllText("$renderer.lock", 'busy') }
    }
    $start = [Diagnostics.ProcessStartInfo]::new()
    $start.FileName = Join-Path $dest "BloodCue$label.exe"
    $start.WorkingDirectory = $dest
    $start.UseShellExecute = $false
    $start.RedirectStandardOutput = $true
    $start.RedirectStandardError = $true
    if ($Name.StartsWith('demo')) {
        $start.ArgumentList.Add("--profile-dir=$profile")
        $start.ArgumentList.Add('--demo')
    } else {
        $start.ArgumentList.Add('--profile-dir')
        $start.ArgumentList.Add($profile)
        $start.ArgumentList.Add($Movie)
    }
    $start.Environment['BLOOD_TRACE'] = '1'
    $start.Environment['BLOOD_POC_SPEED'] = $Speed
    $start.Environment['BLOOD_POC_SECONDS'] = '4'
    $p = [Diagnostics.Process]::Start($start)
    $std = $p.StandardOutput.ReadToEndAsync()
    $err = $p.StandardError.ReadToEndAsync()
    try {
        if (-not $p.WaitForExit(45000)) { throw "Player timeout $Name" }
        $trace = $std.GetAwaiter().GetResult()
        if ($p.ExitCode -ne 0 -or $trace -notmatch '(?m)^event=start ' -or $trace -notmatch '(?m)^event=close ') {
            Write-Output $trace
            throw "Player failed $Name, exit code $($p.ExitCode)"
        }
        $backends = @($trace -split '\r?\n' | Where-Object { $_ -cmatch '^renderer=' })
        $display = @($trace -split '\r?\n' | Where-Object { $_ -cmatch '^display=' })
        foreach ($line in $backends) { Write-Output "$Name $line" }
        if ($backends.Count -ne 1 -or $backends[0] -cnotmatch '^renderer=D3D11 requested=D3D11 fallback=false reason=startup ' -or
            $display.Count -lt 2 -or $display[-1] -cnotmatch "^display=D3D11 dxgi_ok=true dxgi_presents=(\d+) dx12_completed=(\d+) " -or
            [long]$Matches[1] -lt 3 -or [long]$Matches[2] -ne 0) {
            Write-Output $trace
            throw "Missing actual D3D11 rendering or DXGI progress in $Name"
        }
        $migrations = @($trace -split '\r?\n' | Where-Object { $_ -cmatch '^renderer_migration=' })
        if ($Preference -in 'Legacy','Locked') {
            $saved = if ($Preference -eq 'Legacy') { 'true' } else { 'false' }
            if ($migrations.Count -ne 1 -or $migrations[0] -cne "renderer_migration=legacy selected=D3D11 saved=$saved") {
                throw "Incorrect migration result for $Name"
            }
        } elseif ($migrations.Count) { throw "Unexpected renderer migration for $Name" }
        if ($Preference -in 'Legacy','Reopen') {
            $prefs = [IO.File]::ReadAllText($renderer) | ConvertFrom-Json
            if ($prefs.version -ne 1 -or $prefs.renderer -cne 'D3D11') { throw 'Legacy preference was not reset' }
        } elseif ($Preference -eq 'Locked') {
            if ([IO.File]::ReadAllText($renderer) -cne $old -or [IO.File]::ReadAllText("$renderer.lock") -cne 'busy') {
                throw 'Changed a locked renderer preference'
            }
        } elseif ($Preference -eq 'Future' -and [IO.File]::ReadAllText($renderer) -cne $future) {
            throw 'Changed a newer renderer preference'
        }
        if ($Preference -ne 'Default') { Write-Output "probe=renderer-preference-$Preference-D3D11" }
        Write-Output "$Name $($display[-1])"
        $rows = @($trace -split '\r?\n' | Where-Object { $_ -match '^event=tick ' })
        if ($rows.Count -lt 2) { throw "No presentation ticks $Name" }
        $values = @{}
        foreach ($field in $rows[-1].Split(' ')) {
            $key, $value = $field.Split('=', 2)
            $values[$key] = $value
        }
        if ([int]$values.cues -ne $ExpectedCues -or [int]$values.media_ms -lt 900 -or
            [int]$values.presents -lt 3 -or [int]$values.uploaded -lt 3 -or [int]$values.length_ms -ne 16000 -or
            [int]$values.rate_pct -ne ([int]$Speed * 100)) {
            Write-Output $trace
            throw "Presentation, decoding, speed or cue assertion failed $Name"
        }
        if ($ExpectedCues -gt 0 -and ([int]$values.visible_max -eq 0 -or [int]$values.comment_frames -lt 3)) {
            throw "Overlay was never published $Name"
        }
        if ($trace -match '765432109876|sm900900900|fixture-privacy-check') { throw 'A trace leaked input data.' }
        Assert-LoginStorage (Join-Path $profile $state)
        if (-not $Stream) {
            $panel = Get-Content -Raw -LiteralPath (Join-Path $profile "$state/file-panel.json") | ConvertFrom-Json
            if ($panel.last_path -ne $Movie) { throw 'Unexpected selected media path.' }
        } elseif ($trace -notmatch '(?m)^catalog=ready rows=1\r?$') {
            throw 'The synthetic catalog did not appear.'
        }
        Write-Output "$Name $($rows[-1])"
        if ($values.audio_master -ne 'true' -and $Name -eq 'with-audio') {
            Write-Output '::notice::No active XAudio2 voice. Real audio and pitch are verified separately on a machine with an output endpoint.'
        }
    } finally {
        if (-not $p.HasExited) { $p.Kill($true); $p.WaitForExit() }
        $p.Dispose()
    }
}

foreach ($case in 'Legacy','Reopen','Locked','Future') {
    $name = if ($case -eq 'Reopen') { 'demo-Legacy' } else { "demo-$case" }
    Invoke-PlayerTrial -Movie '' -Speed '1' -ExpectedCues 12 -Name $name -Preference $case
}
& python (Join-Path $PSScriptRoot 'packaged_dialogs.py') --exe $binary --product $label
if ($LASTEXITCODE -ne 0) { throw 'Shipped window playback check failed.' }

# Exercise the default renderer in the exact candidate ZIP, including fresh PTS
# and comment clocks after real arrow-key seeks on 1080p60 input.
& python (Join-Path $PSScriptRoot 'renderer.py') $label $archive $Sha256
if ($LASTEXITCODE -ne 0) { throw 'Renderer playback or post-seek progress failed.' }

if ($Stream) {
    Invoke-PlayerTrial -Movie '' -Speed '1' -ExpectedCues 12 -Name 'demo-normal'
    Invoke-PlayerTrial -Movie '' -Speed '2' -ExpectedCues 12 -Name 'demo-fast'
    return
}
$movie = Join-Path $trial '試験 A｜長い名前｜区切り.mp4'
Copy-Item -LiteralPath (Join-Path $root 'testdata/silent.mp4') -Destination $movie
$sidecar = [IO.Path]::ChangeExtension($movie, '.comments.json')
@'
[{"body":"fixture-privacy-check","commands":["ue","yellow"],"vposMs":0,"userId":"765432109876"},
 {"body":"下固定","commands":["shita","small"],"vposMs":500},
 {"body":"右から左","commands":["cyan","big"],"vposMs":2400}]
'@ | Set-Content -LiteralPath $sidecar -Encoding utf8BOM
Invoke-PlayerTrial -Movie $movie -Speed '1' -ExpectedCues 3 -Name 'silent'
$ngRoot = Join-Path $trial "scored/$state"
[void][IO.Directory]::CreateDirectory($ngRoot)
'{"version":1,"offline":true,"shared_ng":2}' | Set-Content -LiteralPath (Join-Path $ngRoot 'settings.json') -Encoding utf8
@'
[{"body":"fixture-privacy-check","score":-4800,"vposMs":0},
 {"body":"境界の上","score":-4799,"vposMs":100},
 {"body":"評価なし","vposMs":600}]
'@ | Set-Content -LiteralPath $sidecar -Encoding utf8
Invoke-PlayerTrial -Movie $movie -Speed '1' -ExpectedCues 2 -Name 'scored'
'{"body":' | Set-Content -LiteralPath $sidecar -Encoding utf8
Invoke-PlayerTrial -Movie $movie -Speed '2' -ExpectedCues 0 -Name 'broken'
Invoke-PlayerTrial -Movie (Join-Path $dest 'sync.mp4') -Speed '2' -ExpectedCues 0 -Name 'with-audio'
Invoke-PlayerTrial -Movie '' -Speed '2' -ExpectedCues 12 -Name 'demo'

# Run the optional diagnostic command shipped in the ZIP. Its offline
# profile must be separate from every other test and the user's profile.
$metrics = Join-Path $trial 'measurements'
& (Join-Path $dest 'Measure.ps1') -Video (Join-Path $root 'testdata/silent.mp4') -Speed 1.25 -CommentFPS 30 -Seconds 5 -NoComments -OutDir $metrics
$trace = Get-Content -Raw -LiteralPath (Get-ChildItem -LiteralPath $metrics -Filter '*.log').FullName
if ($trace -notmatch '(?m)^event=tick .* rate_pct=125 .* cues=0 ' -or $trace -notmatch '(?m)^event=close ') {
    throw 'Bundled measurement script failed'
}
$report = Get-Content -Raw -LiteralPath (Get-ChildItem -LiteralPath $metrics -Filter '*.json').FullName | ConvertFrom-Json
if ($report.schema_version -ne 1 -or $report.commit -cne (git -C $root rev-parse HEAD) -or $report.input_kind -cne 'file' -or
    $report.configured_fps -ne 30 -or $report.rate_pct -ne 125 -or $report.audio_active -or $report.end_reached -or
    $report.video -notin 'CPU','GPU' -or $report.width -ne 480 -or $report.height -ne 270 -or
    $report.media_ms -le 0 -or $report.observed_speed -ne [math]::Round($report.media_ms / $report.elapsed_ms,4)) {
    throw 'Incomplete summary of the silent offline file.'
}

# Test Windows PowerShell 5.1, the default shell on the target device.
$demoDir = Join-Path $dest 'measurements'
& powershell.exe -NoProfile -NonInteractive -File (Join-Path $dest 'Measure.ps1') -Demo -Speed 2 -CommentFPS 120 -Seconds 11
if ($LASTEXITCODE -ne 0) { throw 'Windows PowerShell bundled demo measurement failed.' }
$report = Get-Content -Raw -LiteralPath (Get-ChildItem -LiteralPath $demoDir -Filter '*.json').FullName | ConvertFrom-Json
if ($report.input_kind -cne 'demo' -or $report.configured_fps -ne 120 -or $report.rate_pct -ne 200 -or
    $report.cues -ne 12 -or $report.visible_max -lt 1 -or $report.comment_frames -lt 3 -or
    -not $report.end_reached -or $report.media_ms -ne 16000 -or $report.elapsed_ms -ge 11000 -or
    $report.observed_speed -ne [math]::Round(16000 / $report.elapsed_ms,4)) {
    throw 'Demo report did not use the first end time or the expected synthetic overlay.'
}
Write-Output 'probe=packaged-demo-summary-ok'

# Exercise the shipped switch, not only the test build's settings window.
$wave = 1..96 | ForEach-Object {
    @{body="混雑テスト $_"; commands=@('ue','big'); vposMs=750}
}
$wave | ConvertTo-Json -Depth 4 -Compress | Set-Content -LiteralPath $sidecar -Encoding utf8
$readable = Join-Path $trial 'readable'
& (Join-Path $dest 'Measure.ps1') -Video $movie -AvoidOverlap -CommentFPS 60 -Seconds 5 -OutDir $readable
$trace = Get-Content -Raw -LiteralPath (Get-ChildItem -LiteralPath $readable -Filter '*-readable.log').FullName
if ($trace -notmatch '(?m)^event=tick .* cues=96 .* visible=[1-9][0-9]* .* avoid_overlap=true overlaps_skipped=[1-9][0-9]*' -or
    $trace -notmatch '(?m)^event=close ') {
    $trace -split "`n" | Where-Object { $_ -match '^event=(tick|close) ' } | Write-Output
    throw 'The packaged overlap setting lost rows or failed to suppress a collision.'
}
Write-Output 'probe=packaged-readability-ok'
$safe = Get-Content -Raw -LiteralPath (Get-ChildItem -LiteralPath $readable -Filter '*-readable.json').FullName
if ($safe -cmatch '試験|長い名前|混雑|\\|/|: *"[^"]*(?:mp4|json|log)' -or ($safe | ConvertFrom-Json).cues -ne 96) {
    throw 'The shareable metrics included a path, file name, or local comment text.'
}

$strict = Join-Path $trial 'require-audio'
$refused = $false
try {
    & (Join-Path $dest 'Measure.ps1') -Video $movie -Seconds 5 -RequireAudio -OutDir $strict
} catch {
    if ($_.Exception.Message -notlike 'Expected active sound*') { throw }
    $refused = $true
}
if (-not $refused -or (Get-Content -Raw -LiteralPath (Get-ChildItem -LiteralPath $strict -Filter '*.json').FullName | ConvertFrom-Json).audio_active) {
    throw 'Required audio did not reject silent playback or no diagnostic report was left.'
}
Write-Output 'probe=packaged-silent-audio-rejected-ok'

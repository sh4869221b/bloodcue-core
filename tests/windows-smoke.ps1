#requires -Version 7.2
[CmdletBinding()]
param([Parameter(Mandatory)][ValidatePattern('^[0-9a-f]{64}$')][string]$Sha256, [switch]$Stream)

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
. (Join-Path $PSScriptRoot 'login-storage.ps1')
. (Join-Path $PSScriptRoot 'probe-trial.ps1')
$root = (Resolve-Path (Join-Path $PSScriptRoot '../..')).Path
$label = if ($Stream) { 'Stream' } else { 'Local' }
$state = if ($Stream) { 'BloodCueStream' } else { 'NiconeonBlood' }
$sourceDir = 'source'
$dist = 'dist'
$archive = Join-Path $root "$dist/BloodCue-$label-win-x64.zip"
if ((Get-FileHash -Algorithm SHA256 -LiteralPath $archive).Hash -ne $Sha256) {
    throw 'The ZIP does not match the Linux build.'
}

Invoke-ProbeTrial {
    param($trial)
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

    $profile = Join-Path $trial 'profile'
    & python (Join-Path $PSScriptRoot 'packaged_player.py') --exe $binary --product $label --profile $profile
    if ($LASTEXITCODE -ne 0) { throw 'Packaged playback or post-seek presentation failed.' }
    Assert-LoginStorage (Join-Path $profile $state)
}

#requires -Version 7.2
$ErrorActionPreference = 'Stop'
foreach ($file in Get-ChildItem -LiteralPath $PSScriptRoot -Filter *.ps1) {
    $tokens = $null
    $errors = $null
    $null = [Management.Automation.Language.Parser]::ParseFile($file.FullName,[ref]$tokens,[ref]$errors)
    if ($errors) { throw ($errors -join [Environment]::NewLine) }
}
& (Join-Path $PSScriptRoot 'login-storage.test.ps1')

foreach ($bad in 700,1100,1400,3000) {
    try {
        & (Join-Path $PSScriptRoot 'family-probe.ps1') -Product Stream -StallCase gain -DelayMs $bad -Sha256 ('0' * 64)
        throw "Accepted an unsupported save delay ($bad ms)"
    } catch {
        if ($_.Exception.Message -notlike 'Unsupported write delay.*') { throw }
    }
}

try {
    & (Join-Path $PSScriptRoot 'family-probe.ps1') -Product local -StallCase Profile-Order -DelayMs 0 -Sha256 ('0' * 64)
    throw 'Accepted an undelayed profile-order race'
} catch {
    if ($_.Exception.Message -notlike 'The profile-order race requires*') { throw }
}

. (Join-Path $PSScriptRoot 'probe-trial.ps1')
$finished = Invoke-ProbeTrial {
    param($outside)
    $keep = Join-Path $outside 'keep.txt'
    [IO.File]::WriteAllText($keep, 'unrelated')
    $record = @{}
    try {
        Invoke-ProbeTrial -LocalProbe {
            param($trial)
            $record.path = $trial
            $shared = New-Item -ItemType HardLink -Path (Join-Path $trial 'shared.txt') -Target $keep
            $kind = if ($IsWindows) { 'Junction' } else { 'SymbolicLink' }
            $inner = [IO.Directory]::CreateDirectory((Join-Path $trial 'guard/sub'))
            $link = New-Item -ItemType $kind -Path (Join-Path $inner.FullName 'hidden') -Target $outside
            if ($IsWindows) { $inner.Attributes = $inner.Attributes -bor [IO.FileAttributes]::Hidden }
            if ($shared.LinkType -ne 'HardLink' -or $link.LinkType -ne $kind) { throw 'Missing test link.' }
            throw 'Synthetic probe failure'
        }
        throw 'The probe failure was lost.'
    } catch {
        if ($_.Exception.Message -cne 'Synthetic probe failure') { throw }
    }
    if ((Test-Path -LiteralPath $record.path) -or [IO.File]::ReadAllText($keep) -cne 'unrelated') {
        throw 'Failed to isolate cleanup of the failed probe.'
    }
    return $outside
}
if (Test-Path -LiteralPath $finished) { throw 'Probe folder remained after return.' }

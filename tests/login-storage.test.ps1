#requires -Version 7.2
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
. (Join-Path $PSScriptRoot 'login-storage.ps1')

function Assert-Rejected([scriptblock]$Action) {
    try { & $Action } catch { return }
    throw 'A disallowed browser storage layout passed the check.'
}

$root = Join-Path ([IO.Path]::GetTempPath()) ('BloodCueStorage-' + [guid]::NewGuid().ToString('N'))
$login = Join-Path $root 'BloodCueLogin'
$legacy = Join-Path $root 'WebView2'
try {
    [void][IO.Directory]::CreateDirectory($root)
    Assert-LoginStorage $root
    Assert-Rejected { Assert-LoginStorage $root -SyntheticLogin }
    [void][IO.Directory]::CreateDirectory($login)
    Assert-LoginStorage $root -SyntheticLogin
    Assert-Rejected { Assert-LoginStorage $root }
    [IO.File]::WriteAllText((Join-Path $login '.hidden'), 'fixture')
    Assert-Rejected { Assert-LoginStorage $root -SyntheticLogin }
    [IO.File]::Delete((Join-Path $login '.hidden'))
    [void][IO.Directory]::CreateDirectory($legacy)
    Assert-Rejected { Assert-LoginStorage $root -SyntheticLogin }
    [IO.Directory]::Delete($login)
    Assert-Rejected { Assert-LoginStorage $root }
    [IO.Directory]::Delete($legacy)
    [IO.File]::WriteAllText($login, 'fixture')
    Assert-Rejected { Assert-LoginStorage $root -SyntheticLogin }
    Assert-LoginStorage (Join-Path $root 'unused')
    Write-Host 'Login directory allowed only when empty and explicitly requested.'
} finally {
    if ([IO.Directory]::Exists($root)) { [IO.Directory]::Delete($root, $true) }
}

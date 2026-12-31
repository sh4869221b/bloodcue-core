#requires -Version 7.2
function New-ProbeStartInfo {
    param([string]$Executable, [string]$Profile, [string]$InputArgument)
    $start = [Diagnostics.ProcessStartInfo]::new()
    $start.FileName = $Executable
    $start.UseShellExecute = $false
    $start.RedirectStandardOutput = $true
    $start.RedirectStandardError = $true
    # Never inherit another diagnostic selector or an opt-in network flag.
    foreach ($key in @($start.Environment.Keys)) {
        if ($key -match '^BLOOD(CUE)?_') { [void]$start.Environment.Remove($key) }
    }
    foreach ($arg in '--profile-dir',$Profile,$InputArgument) { $start.ArgumentList.Add($arg) }
    return $start
}

function Invoke-ProbeTrial {
    param([Parameter(Mandatory)][scriptblock]$Run, [switch]$LocalProbe)
    $prefix = if ($LocalProbe) { 'BloodCueLocalProbe-' } else { 'BloodCue-' }
    $leaf = $prefix + [guid]::NewGuid().ToString('N')
    $created = New-Item -ItemType Directory -Path (Join-Path ([IO.Path]::GetTempPath()) $leaf) -ErrorAction Stop
    try {
        & $Run $created.FullName
    } finally {
        # Directory.Delete unlinks directory reparse points without visiting
        # their targets. The Local probe intentionally creates a junction.
        [IO.Directory]::Delete($created.FullName, $true)
    }
}

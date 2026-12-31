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

function Remove-ProbeFolder {
    param([IO.DirectoryInfo]$Folder)
    # Recursive Directory.Delete treats a Windows junction as a volume
    # mount. Unlink each reparse point directly, never enumerate its target.
    $Folder.Refresh()
    if (!($Folder.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
        foreach ($entry in $Folder.EnumerateFileSystemInfos()) {
            if ($entry -is [IO.DirectoryInfo]) { Remove-ProbeFolder $entry }
            else { $entry.Delete() }
        }
    }
    $Folder.Delete()
}

function Invoke-ProbeTrial {
    param([Parameter(Mandatory)][scriptblock]$Run, [switch]$LocalProbe)
    $prefix = if ($LocalProbe) { 'BloodCueLocalProbe-' } else { 'BloodCue-' }
    $leaf = $prefix + [guid]::NewGuid().ToString('N')
    $created = New-Item -ItemType Directory -Path (Join-Path ([IO.Path]::GetTempPath()) $leaf) -ErrorAction Stop
    try {
        & $Run $created.FullName
    } finally {
        Remove-ProbeFolder $created
    }
}

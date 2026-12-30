#requires -Version 7.2
# Read only the two fixed synthetic probe buffers, never the desktop.
[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$Source,
    [Parameter(Mandatory)][string]$Destination,
    [Parameter(Mandatory)][ValidateSet('windows','renderer','native')][string]$Prefix
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Drawing
[void][IO.Directory]::CreateDirectory($Destination)
$format = [Drawing.Imaging.PixelFormat]::Format32bppRgb
$base = if ($Prefix -eq 'native') { 'native' } else { 'frame' }
foreach ($scale in 100,150) {
    $frames = @(Get-ChildItem -LiteralPath $Source -Filter "$base-$scale-*.bgra" -File)
    if ($frames.Count -ne 1 -or $frames[0].Name -cnotmatch "^$base-$scale-([1-9][0-9]{1,3})x([1-9][0-9]{1,3})\.bgra$") {
        throw 'Missing or invalid test frame'
    }
    $w = [int]$Matches[1]
    $h = [int]$Matches[2]
    if ($w -gt 4096 -or $h -gt 2160 -or $frames[0].Length -ne 4 * $w * $h) {
        throw 'Unexpected dimensions for synthetic player frame'
    }
    $bytes = [IO.File]::ReadAllBytes($frames[0].FullName)
    $image = [Drawing.Bitmap]::new($w, $h, $format)
    try {
        $rect = [Drawing.Rectangle]::new(0,0,$w,$h)
        $lock = $image.LockBits($rect, [Drawing.Imaging.ImageLockMode]::WriteOnly, $format)
        try {
            if ($lock.Stride -ne 4 * $w) { throw 'Unexpected stride' }
            [Runtime.InteropServices.Marshal]::Copy($bytes, 0, $lock.Scan0, $bytes.Length)
        } finally { $image.UnlockBits($lock) }
        $image.Save((Join-Path $Destination "$Prefix-$scale.png"), [Drawing.Imaging.ImageFormat]::Png)
    } finally { $image.Dispose() }
    Write-Output "probe=$Prefix-frame-$scale-$($w)x$h"
}

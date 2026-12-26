# The interactive probe installs a synthetic environment callback, never
# a real WebView. The visible login window pins an empty directory before
# invoking that callback. Every other probe must leave both paths absent.
function Assert-LoginStorage {
    param(
        [Parameter(Mandatory)][string]$StateDirectory,
        [switch]$SyntheticLogin
    )
    $legacy = Join-Path $StateDirectory 'WebView2'
    $login = Join-Path $StateDirectory 'BloodCueLogin'
    if (Test-Path -LiteralPath $legacy) { throw 'The probe touched legacy WebView2 storage.' }
    if (!$SyntheticLogin) {
        if (Test-Path -LiteralPath $login) { throw 'A non-login operation created login storage.' }
        return
    }
    $folder = Get-Item -Force -LiteralPath $login -ErrorAction Stop
    if (!$folder.PSIsContainer -or ($folder.Attributes -band [IO.FileAttributes]::ReparsePoint) -or
        @(Get-ChildItem -LiteralPath $login -Force -ErrorAction Stop).Count -ne 0) {
        throw 'The synthetic login should only reserve an empty directory.'
    }
}

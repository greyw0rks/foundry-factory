param(
    [Parameter(Mandatory=$true)][string]$Output,
    [ValidateRange(3,14400)][int]$Seconds = 1800,
    [string]$WindowTitle = 'Band'
)
$ErrorActionPreference = 'Stop'
$band = Get-Process -Name 'band-desktop' -ErrorAction Stop |
    Where-Object { $_.MainWindowTitle -eq $WindowTitle -and $_.MainWindowHandle -ne 0 }
if (@($band).Count -ne 1) { throw 'Open the evaluated room in one identifiable BAND window' }
$ffmpeg = Get-Command ffmpeg.exe -ErrorAction SilentlyContinue
if (!$ffmpeg) {
    $ffmpeg = Get-ChildItem "$env:LOCALAPPDATA\Microsoft\WinGet\Packages" -Directory |
        Where-Object Name -like 'Gyan.FFmpeg_*' |
        Get-ChildItem -Recurse -Filter ffmpeg.exe | Select-Object -First 1
}
if (!$ffmpeg) { throw 'FFmpeg with gdigrab is required for BAND window capture' }
$executable = if ($ffmpeg.Source) { $ffmpeg.Source } else { $ffmpeg.FullName }
$target = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($Output)
if ([IO.Path]::GetExtension($target) -ne '.mkv') { throw 'Record to a Matroska (.mkv) file' }
& $executable -hide_banner -loglevel warning -n -f gdigrab -framerate 8 -i "title=$WindowTitle" -t $Seconds -an -vf 'scale=trunc(iw/2)*2:trunc(ih/2)*2' -c:v libx264 -preset veryfast -crf 21 -pix_fmt yuv420p $target
if ($LASTEXITCODE -ne 0) { throw 'BAND recording failed' }

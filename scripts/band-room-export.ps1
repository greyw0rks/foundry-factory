param(
    [Parameter(Mandatory=$true)][guid]$Room,
    [Parameter(Mandatory=$true)][string]$Output
)
$ErrorActionPreference = 'Stop'
$band = Join-Path $env:LOCALAPPDATA 'Band\band.exe'
if (!(Test-Path -LiteralPath $band)) { throw 'BAND CLI is required' }
$pages = [System.Collections.Generic.List[object]]::new()
$seen = [System.Collections.Generic.HashSet[string]]::new()
$cursor = $null
do {
    $query = @('room','messages',$Room.ToString(),'--json')
    if ($cursor) { $query += @('--cursor',$cursor) }
    $raw = & $band @query
    if ($LASTEXITCODE -ne 0) { throw 'BAND room read failed' }
    $page = $raw | ConvertFrom-Json
    $pages.Add($page)
    $cursor = $page.next_cursor
    if ($cursor -and !$seen.Add([string]$cursor)) { throw 'BAND returned a repeated pagination cursor' }
    if ($pages.Count -ge 1000 -and $cursor) { throw 'Export exceeded 1000 room pages' }
} while ($cursor)
$result = @{
    room_id = $Room.ToString()
    source = 'band-room-messages'
    captured_at = [DateTimeOffset]::UtcNow.ToString('o')
    pages = $pages.ToArray()
}
$target = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($Output)
[IO.File]::WriteAllText($target, ($result | ConvertTo-Json -Depth 100))
Write-Output 'Saved BAND CLI room messages. Preserve the full transcript downloaded from BAND Desktop separately.'

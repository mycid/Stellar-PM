<#
  outlook_upcoming.ps1  -  used by Stellar PM reminders (stellar_reminders.pyw).

  Reads the meetings in your Outlook (classic) calendar that start in the next few hours, plus meeting invitations
  still in your Inbox that you have not answered yet, and prints them as JSON. It only READS: it never sends,
  accepts, declines or changes anything. It does not start Outlook: if Outlook is closed it prints {"outlook": false}
  and the reminders use your calendar link and mail invitations instead.

  Run by hand to test:
    powershell -NoProfile -ExecutionPolicy Bypass -File outlook_upcoming.ps1 -HoursAhead 8
  Open one item in Outlook:
    powershell -NoProfile -ExecutionPolicy Bypass -File outlook_upcoming.ps1 -Open <EntryID>
#>
param(
    [double]$HoursAhead = 6,
    [double]$MinutesBack = 30,
    [string]$Open = ''
)
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = New-Object Text.UTF8Encoding($false)

$ol = $null
try { $ol = [Runtime.InteropServices.Marshal]::GetActiveObject('Outlook.Application') } catch {}
if (-not $ol) { '{"outlook": false, "items": []}'; exit 0 }
$ns = $ol.GetNamespace('MAPI')

if ($Open) {
    try { $ns.GetItemFromID($Open).Display() } catch { Write-Output ('{"opened": false, "error": ' + (ConvertTo-Json $_.Exception.Message) + '}'); exit 0 }
    '{"opened": true}'; exit 0
}

$Inv = [Globalization.CultureInfo]::InvariantCulture
$now = Get-Date
$from = $now.AddMinutes(-$MinutesBack); $to = $now.AddHours($HoursAhead)
$resp = @{ 0 = 'none'; 1 = 'organizer'; 2 = 'tentative'; 3 = 'accepted'; 4 = 'declined'; 5 = 'not-responded' }
$busy = @{ 0 = 'free'; 1 = 'tentative'; 2 = 'busy'; 3 = 'out-of-office'; 4 = 'working-elsewhere' }
$teamsRx = 'https://teams\.microsoft\.com/l/meetup-join/[^\s"<>]+|https://teams\.live\.com/meet/[^\s"<>]+|https://[a-z0-9.-]*zoom\.us/[jw]/[^\s"<>]+'

function Get-Link($it) {
    foreach ($t in @($it.Location, $(try { $it.Body } catch { '' }))) {
        if ($t) { $m = [regex]::Match([string]$t, $teamsRx); if ($m.Success) { return $m.Value.TrimEnd('>', ')', '.', ',') } }
    }
    return ''
}
function Item($it, $source) {
    $private = ($it.Sensitivity -eq 2)
    [ordered]@{
        id         = $it.EntryID + '|' + $it.Start.ToString('yyyyMMddHHmm', $Inv)
        entry_id   = $it.EntryID
        start      = $it.Start.ToString('yyyy-MM-ddTHH:mm', $Inv)
        end        = $it.End.ToString('yyyy-MM-ddTHH:mm', $Inv)
        all_day    = [bool]$it.AllDayEvent
        subject    = [string]$it.Subject
        location   = [string]$it.Location
        organizer  = [string]$it.Organizer
        private    = $private
        busy       = $busy[[int]$it.BusyStatus]
        response   = $resp[[int]$it.ResponseStatus]
        meeting    = ($it.MeetingStatus -ne 0)
        cancelled  = ($it.MeetingStatus -in 5, 7)
        attendees  = $(try { $it.Recipients.Count } catch { 0 })
        categories = [string]$it.Categories
        recurring  = $(try { [bool]$it.IsRecurring } catch { $false })
        link       = Get-Link $it
        source     = $source
    }
}

$out = New-Object System.Collections.Generic.List[object]
$seen = @{}
# 1. calendar
$cal = $ns.GetDefaultFolder(9)
$items = $cal.Items; $items.IncludeRecurrences = $true; $items.Sort('[Start]')
$filter = "[Start] < '{0}' AND [End] > '{1}'" -f $to.ToString('g'), $from.ToString('g')
foreach ($it in $items.Restrict($filter)) {
    try {
        if ($it.Start -lt $from -or $it.Start -gt $to) { continue }
        $o = Item $it 'calendar'; $seen[$o.id] = $true; $out.Add($o)
    } catch {}
}
# 2. invitations in the Inbox not answered yet (they may not be on the calendar)
try {
    $inbox = $ns.GetDefaultFolder(6)
    $req = $inbox.Items.Restrict("[MessageClass] = 'IPM.Schedule.Meeting.Request' AND [ReceivedTime] >= '" + $now.AddDays(-30).ToString('g') + "'")
    foreach ($m in $req) {
        try {
            $a = $m.GetAssociatedAppointment($false)
            if (-not $a) { continue }
            if ($a.IsRecurring) {
                # next occurrence inside the window
                $pat = $a.GetRecurrencePattern()
                $d = $from.Date
                while ($d -le $to) {
                    try { $occ = $pat.GetOccurrence($d.Add($a.Start.TimeOfDay)) } catch { $occ = $null }
                    if ($occ -and $occ.Start -ge $from -and $occ.Start -le $to) {
                        $o = Item $occ 'invitation'; if (-not $seen[$o.id]) { $seen[$o.id] = $true; $out.Add($o) }
                    }
                    $d = $d.AddDays(1)
                }
            } elseif ($a.Start -ge $from -and $a.Start -le $to) {
                $o = Item $a 'invitation'; if (-not $seen[$o.id]) { $seen[$o.id] = $true; $out.Add($o) }
            }
        } catch {}
    }
} catch {}

$json = [ordered]@{ outlook = $true; read = $now.ToString('s'); items = $out }
$json | ConvertTo-Json -Depth 4 -Compress

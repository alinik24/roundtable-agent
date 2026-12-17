[CmdletBinding()]
param(
    [ValidateRange(1024,65533)][int]$Port=8766,
    [ValidateRange(2,60)][int]$TimeoutSeconds=15,
    [Parameter(DontShow)][switch]$ConsoleHelper
)
$ErrorActionPreference='Stop'
$Root=Split-Path -Parent $PSScriptRoot
# Console attachment changes process-wide handles. Keep it in a short-lived
# helper so the caller can immediately launch Python or keep using its terminal.
if(-not $ConsoleHelper){
    $Logs=Join-Path $Root 'state\logs'
    New-Item -ItemType Directory -Force $Logs|Out-Null
    $Stamp=Get-Date -Format 'yyyyMMdd-HHmmss-fff'
    $OutputLog=Join-Path $Logs "stop-$Stamp.out.log"
    $ErrorLog=Join-Path $Logs "stop-$Stamp.err.log"
    $Shell=(Get-Process -Id $PID).Path
    $Arguments=@('-NoProfile','-NonInteractive','-File',('"'+$PSCommandPath+'"'),
        '-Port',"$Port",'-TimeoutSeconds',"$TimeoutSeconds",'-ConsoleHelper')
    $Helper=Start-Process -FilePath $Shell -ArgumentList $Arguments -WindowStyle Hidden -Wait -PassThru `
        -RedirectStandardOutput $OutputLog -RedirectStandardError $ErrorLog
    if($Helper.ExitCode -ne 0){throw "Graceful shutdown refused or failed. No forced termination performed. Details: $ErrorLog"}
    Get-Content -LiteralPath $OutputLog
    return
}
$Health=Invoke-RestMethod "http://127.0.0.1:$Port/health" -TimeoutSec 3
if($Health.ok -ne $true -or $Health.mode -ne 'single_user_local_starter'){throw 'This port is not Meeting Stack.'}
if($Health.active_captures -gt 0 -or @(Get-NetTCPConnection -State Established -LocalPort 8000 -ErrorAction SilentlyContinue).Count){throw 'Recording is active. Stop and flush recording first.'}
$Meetings=Invoke-RestMethod "http://127.0.0.1:$Port/api/meetings" -TimeoutSec 5
foreach($Meeting in $Meetings){
    $State=Invoke-RestMethod "http://127.0.0.1:$Port/api/meetings/$($Meeting.id)" -TimeoutSec 10
    if(@($State.objects|Where-Object {$_.kind -eq 'job' -and $_.status -in @('queued','running')}).Count){throw 'A meeting task is active. Wait or cancel it first.'}
}
$Listeners=@(Get-NetTCPConnection -State Listen -LocalPort $Port -ErrorAction Stop)
if(@($Listeners.OwningProcess|Sort-Object -Unique).Count -ne 1 -or @($Listeners|Where-Object {$_.LocalAddress -notin @('127.0.0.1','::1')}).Count){throw 'Unexpected listener ownership.'}
$TargetId=[int]$Listeners[0].OwningProcess
$Owner=Get-CimInstance Win32_Process -Filter "ProcessId=$TargetId"
$Allowed=@($TargetId)
$RootOwned=$false
for($Depth=0;$Owner -and $Depth -lt 3;$Depth++){
    $Command=[string]$Owner.CommandLine
    if($Command -notlike '*meeting_stack.app:create_app*'){break}
    $Allowed+=[int]$Owner.ProcessId
    if($Command.IndexOf($Root,[StringComparison]::OrdinalIgnoreCase) -ge 0){$RootOwned=$true;break}
    $Owner=Get-CimInstance Win32_Process -Filter "ProcessId=$($Owner.ParentProcessId)"
}
if(-not $RootOwned){throw 'Backend cannot be attributed to this repository. No signal sent.'}
if(-not ('MeetingStackConsoleStop' -as [type])){
    Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
public static class MeetingStackConsoleStop {
 public delegate bool Handler(uint signal);
 static Handler ignore = signal => true;
 [DllImport("kernel32.dll")] public static extern bool FreeConsole();
 [DllImport("kernel32.dll",SetLastError=true)] public static extern bool AttachConsole(uint pid);
 [DllImport("kernel32.dll")] public static extern uint GetConsoleProcessList(uint[] ids,uint size);
 [DllImport("kernel32.dll")] public static extern bool GenerateConsoleCtrlEvent(uint signal,uint group);
 [DllImport("kernel32.dll")] static extern bool SetConsoleCtrlHandler(Handler handler,bool add);
 public static bool ProtectSelf() { return SetConsoleCtrlHandler(ignore,true); }
}
'@
}
[MeetingStackConsoleStop]::FreeConsole()|Out-Null
if(-not [MeetingStackConsoleStop]::AttachConsole($TargetId)){throw 'No attachable backend console; no forced termination performed.'}
try{
    if(-not [MeetingStackConsoleStop]::ProtectSelf()){throw 'Cannot protect the stop helper.'}
    $Ids=New-Object uint[] 64
    $Count=[MeetingStackConsoleStop]::GetConsoleProcessList($Ids,64)
    if($Count -eq 0 -or $Count -gt 64){throw 'Cannot verify console ownership.'}
    $Unexpected=@($Ids|Select-Object -First $Count|Where-Object {$_ -ne $PID -and $_ -notin $Allowed})
    if($Unexpected.Count){throw 'Other processes share this console. No signal sent.'}
    if(-not [MeetingStackConsoleStop]::GenerateConsoleCtrlEvent(1,0)){throw 'Could not send graceful shutdown.'}
    $Deadline=(Get-Date).AddSeconds($TimeoutSeconds)
    while((Get-Date) -lt $Deadline -and (Get-Process -Id $TargetId -ErrorAction SilentlyContinue)){
        Start-Sleep -Milliseconds 200
    }
    if(Get-Process -Id $TargetId -ErrorAction SilentlyContinue){throw 'Graceful shutdown timed out; no forced termination performed.'}
}finally{[MeetingStackConsoleStop]::FreeConsole()|Out-Null}
Write-Output "Meeting Stack on port $Port stopped gracefully. Speech service and meeting data retained."

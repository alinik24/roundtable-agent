[CmdletBinding()]
param(
    [string]$KeysFile,
    [string]$Model='large-v3-turbo',
    [string]$Language='auto',
    [string]$StateDirectory,
    [ValidateRange(1024,65533)][int]$Port=8765,
    [ValidateRange(10,600)][int]$StartupTimeoutSeconds=240,
    [switch]$Diarization,
    [switch]$NoBrowser
)
$ErrorActionPreference='Stop'
$Root=Split-Path -Parent $PSScriptRoot
$BridgePython=Join-Path $Root '.venv\Scripts\python.exe'
$AsrPython=Join-Path $Root '.venv-asr\Scripts\python.exe'
$AsrEntry=Join-Path $PSScriptRoot 'start_asr.py'
if(-not $KeysFile){
    $KeysFile=if($env:MEETING_KEYS_FILE){$env:MEETING_KEYS_FILE}else{Join-Path $Root '.env'}
}
foreach($RequiredPath in @($BridgePython,$AsrPython,$AsrEntry)){
    if(-not (Test-Path -LiteralPath $RequiredPath -PathType Leaf)){throw "Required runtime is missing: $RequiredPath. Consult Bootstrap.ps1 / Setup-ASR.ps1; nothing was installed."}
}
if(-not $StateDirectory){
    $StateDirectory=if($env:MEETING_STATE_DIR){$env:MEETING_STATE_DIR}else{Join-Path $Root 'state'}
}
$StateDirectory=[IO.Path]::GetFullPath($StateDirectory)
if((Test-Path -LiteralPath $StateDirectory) -and ((Get-Item -LiteralPath $StateDirectory -Force).Attributes -band [IO.FileAttributes]::ReparsePoint)){throw 'Meeting state directory cannot be a link or junction.'}
$ExplicitState=$PSBoundParameters.ContainsKey('StateDirectory')
$Deadline=(Get-Date).AddSeconds($StartupTimeoutSeconds)

function Test-ServiceHealth([string]$Kind,[int]$ServicePort){
    try{
        $Result=Invoke-RestMethod -Uri "http://127.0.0.1:$ServicePort/health" -TimeoutSec 2
        if($Kind -eq 'asr'){return ($Result.status -eq 'ok' -and $Result.ready -eq $true)}
        return ($Result.ok -eq $true -and $Result.mode -eq 'single_user_local_starter')
    }catch{return $false}
}
function Get-ListenerState([string]$Kind,[int]$ServicePort){
    $Listeners=@(Get-NetTCPConnection -State Listen -LocalPort $ServicePort -ErrorAction SilentlyContinue)
    if(-not $Listeners.Count){return 'free'}
    foreach($Listener in $Listeners){
        if($Listener.LocalAddress -notin @('127.0.0.1','::1')){return 'foreign'}
        $Owner=Get-CimInstance Win32_Process -Filter "ProcessId=$($Listener.OwningProcess)" -ErrorAction Stop
        $Command=[string]$Owner.CommandLine
        $Expected=if($Kind -eq 'asr'){'start_asr.py'}else{'meeting_stack.app:create_app'}
        if($Command -notlike "*$Expected*"){return 'foreign'}
        $RootOwned=$Command.IndexOf($Root,[StringComparison]::OrdinalIgnoreCase) -ge 0
        # Windows venv launchers spawn the base interpreter; inspect its parent.
        for($Depth=0; -not $RootOwned -and $Depth -lt 2 -and $Owner.ParentProcessId; $Depth++){
            $Owner=Get-CimInstance Win32_Process -Filter "ProcessId=$($Owner.ParentProcessId)" -ErrorAction Stop
            $ParentCommand=[string]$Owner.CommandLine
            $RootOwned=$ParentCommand.IndexOf($Root,[StringComparison]::OrdinalIgnoreCase) -ge 0 -and $ParentCommand -like "*$Expected*"
        }
        if(-not $RootOwned){return 'foreign'}
    }
    if(Test-ServiceHealth $Kind $ServicePort){return 'healthy'}
    return 'unhealthy'
}
function Wait-Service([string]$Kind,[int]$ServicePort,[int]$ServiceId){
    while((Get-Date) -lt $Deadline){
        if(-not (Get-Process -Id $ServiceId -ErrorAction SilentlyContinue)){throw "The $Kind service exited. Inspect logs in $LogDirectory."}
        if(Test-ServiceHealth $Kind $ServicePort){return}
        Start-Sleep -Milliseconds 500
    }
    throw "Startup exceeded $StartupTimeoutSeconds seconds. Services remain intact; inspect logs in $LogDirectory."
}
function Assert-Modules([string]$Python,[string]$Modules){
    & $Python -c "import importlib.util,sys; missing=[m for m in sys.argv[1].split(',') if importlib.util.find_spec(m) is None]; sys.exit('Missing installed modules: '+', '.join(missing) if missing else 0)" $Modules
    if($LASTEXITCODE -ne 0){throw "Required installed dependencies are unavailable in $Python. Nothing was installed."}
}

$PreviousKeys=$env:MEETING_KEYS_FILE
$PreviousState=$env:MEETING_STATE_DIR
$PreviousProgress=$ProgressPreference
try{
    $ProgressPreference='SilentlyContinue'
    $AsrState=Get-ListenerState 'asr' 8000
    if($AsrState -notin @('free','healthy')){throw 'Port 8000 is occupied by an unrecognized or unhealthy service. No service was stopped.'}
    $ChosenPort=$null
    # Prefer an already running app before selecting a vacant alternative.
    $Candidates=@($Port,($Port+1),($Port+2))
    $States=@{}
    foreach($Candidate in $Candidates){
        $States[$Candidate]=Get-ListenerState 'bridge' $Candidate
        if($States[$Candidate] -eq 'unhealthy'){throw "The existing TurnCite on port $Candidate is unhealthy; inspect its logs. No service was stopped."}
        if($States[$Candidate] -eq 'healthy'){$ChosenPort=$Candidate;break}
    }
    if(-not $ChosenPort){foreach($Candidate in $Candidates){if($States[$Candidate] -eq 'free'){$ChosenPort=$Candidate;break}}}
    if(-not $ChosenPort){throw "Ports $($Candidates -join ', ') are occupied. No service was stopped."}
    $BridgeReady=$States[$ChosenPort] -eq 'healthy'
    if($BridgeReady -and $ExplicitState){throw 'The app is already running; an explicit StateDirectory cannot be applied until that app is closed deliberately.'}
    if($AsrState -eq 'free'){Assert-Modules $AsrPython 'whisperlivekit,faster_whisper,ctranslate2'}
    if(-not $BridgeReady){Assert-Modules $BridgePython 'fastapi,uvicorn,dotenv,httpx,websockets'}
    New-Item -ItemType Directory -Force -Path $StateDirectory | Out-Null
    $LogDirectory=Join-Path $Root 'state\logs'
    New-Item -ItemType Directory -Force -Path $LogDirectory | Out-Null
    $Stamp=Get-Date -Format 'yyyyMMdd-HHmmss-fff'
    $env:MEETING_KEYS_FILE=$KeysFile
    $env:MEETING_STATE_DIR=$StateDirectory
    if($AsrState -eq 'free'){
        $Arguments=@(('"'+$AsrEntry+'"'),'--host','127.0.0.1','--port','8000','--backend','faster-whisper','--backend-policy','localagreement','--model',$Model,'--language',$Language,'--min-chunk-size','1.5','--buffer_trimming_sec','12','--warmup-file','""')
        if($Diarization){$Arguments+='--diarization'}
        $Process=Start-Process -FilePath $AsrPython -ArgumentList $Arguments -WorkingDirectory $Root -WindowStyle Hidden -RedirectStandardOutput (Join-Path $LogDirectory "asr-$Stamp.out.log") -RedirectStandardError (Join-Path $LogDirectory "asr-$Stamp.err.log") -PassThru
        Write-Host 'Starting local speech service...'
        Wait-Service 'asr' 8000 $Process.Id
    }
    if(-not $BridgeReady){
        $Arguments=@('-m','uvicorn','meeting_stack.app:create_app','--factory','--host','127.0.0.1','--port',"$ChosenPort",'--no-access-log')
        $Process=Start-Process -FilePath $BridgePython -ArgumentList $Arguments -WorkingDirectory $Root -WindowStyle Hidden -RedirectStandardOutput (Join-Path $LogDirectory "bridge-$Stamp.out.log") -RedirectStandardError (Join-Path $LogDirectory "bridge-$Stamp.err.log") -PassThru
        Write-Host 'Opening TurnCite...'
        Wait-Service 'bridge' $ChosenPort $Process.Id
    }
    $Url="http://127.0.0.1:$ChosenPort/"
    $null=Invoke-WebRequest -UseBasicParsing -Uri $Url -TimeoutSec 5
    Write-Host "Ready: $Url"
    if(-not $NoBrowser){
        $Chrome=Join-Path $env:ProgramFiles 'Google\Chrome\Application\chrome.exe'
        if(Test-Path -LiteralPath $Chrome){Start-Process -FilePath $Chrome -ArgumentList ('--app='+$Url),'--new-window'}else{Start-Process $Url}
    }
    [pscustomobject]@{Url=$Url;Port=$ChosenPort;StateDirectory=if($BridgeReady){'Existing app state (unchanged)'}else{$StateDirectory};Logs=$LogDirectory}
}finally{
    $env:MEETING_KEYS_FILE=$PreviousKeys
    $env:MEETING_STATE_DIR=$PreviousState
    $ProgressPreference=$PreviousProgress
}

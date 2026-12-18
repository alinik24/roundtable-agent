param([switch]$Diarization,[switch]$Gpu)
$ErrorActionPreference='Stop'
$Root=Split-Path -Parent $PSScriptRoot
Set-Location $Root
if (-not (Get-Command ffmpeg -ErrorAction SilentlyContinue)) { throw 'Install FFmpeg and expose ffmpeg on PATH before ASR setup. For NeMo/Sortformer prefer WSL2; see docs/SETUP.md.' }
if (-not (Test-Path '.venv-asr\Scripts\python.exe')) {
    & py -3.12 -m venv .venv-asr
    if ($LASTEXITCODE -ne 0) { throw 'Python 3.12 ASR environment creation failed.' }
}
$Package='whisperlivekit==0.2.26'
if ($Diarization) { $Package='whisperlivekit[diarization-sortformer]==0.2.26' }
& .\.venv-asr\Scripts\python.exe -m pip install $Package
if ($LASTEXITCODE -ne 0) { throw 'ASR installation failed. Use the upstream WSL2/Linux instructions; do not alter the bridge or Hermes environment to force compatibility.' }
if ($Gpu) {
    & .\.venv-asr\Scripts\python.exe -m pip install nvidia-cuda-runtime-cu12 nvidia-cublas-cu12 'nvidia-cudnn-cu12>=9,<10'
    if ($LASTEXITCODE -ne 0) { throw 'CUDA runtime installation failed.' }
}
& .\.venv-asr\Scripts\wlk.exe --help
if ($LASTEXITCODE -ne 0) { throw 'WLK CLI did not initialize.' }
Write-Host 'ASR environment installed. Starting WLK may download speech weights. No live audio tested by this script.'

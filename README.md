# TurnCite

[Previously Roundtable Agent](https://github.com/alinik24/turncite/commits/main/) · [Report a reproducible issue](https://github.com/alinik24/turncite/issues)

**Local meeting transcription for Windows with AI notes you can trace back to the conversation.**

Someone proposes an idea. Did anyone agree to it? Ask a recorder, a skeptic and a facilitator to read the same turns. Open a draft and choose **Show in transcript** to inspect the words behind it. If those words change, the panel asks for a fresh review.

[Try the offline demo](docs/demo.html) · [Run locally](#run-locally) · [Speech benchmarks](#speech-benchmarks) · [Contribute](CONTRIBUTING.md) · [Security](SECURITY.md)

![Offline evidence demo showing a proposal, the matching speaker turn and a disputed phrase](docs/preview.png)

Download [demo.html](docs/demo.html) and open it locally. Try a missing quote, a disputed phrase or two identical matches. Paste your own example to test the matching rule. This standalone demo makes no network requests and runs no models.

## What you can do

| During a meeting | How it works |
| --- | --- |
| Record a room, a browser call or both | Choose microphone and shared audio separately beside **Record**. Chrome or Edge controls which sources offer sound. Use headphones to limit echo. |
| Follow speakers | Optional CPU speech recognition pairs Qwen3-ASR with Nemotron Sortformer diarization. Speaker labels are anonymous within a capture. Overlap can hide words. |
| Check a slide or whiteboard | Review a still from a shared window, image or camera. Windows OCR extracts text. A separately enabled vision model can receive the selected frame and up to six recent turns. |
| Review what was said | Search locally, import WebVTT into an empty meeting, compare original and refined wording, or request three draft readings. The panel omits flagged disputed speech. |
| Connect an agent | Grant meeting access through the local Model Context Protocol (MCP) bridge. Search speech by revision, share selected documents and review proposals. Each accessible folder meeting needs its own grant. |

**Developer preview.** You attend the meeting and choose what to capture. There is no autonomous Teams or Zoom joiner, voice impersonation or independent phone participant. A phone works as an input if Windows exposes it as a camera or microphone. Physical hybrid capture, simultaneous translation and speaker accuracy in real rooms still need validation.

## Run locally

Use Windows, Python 3.12, FFmpeg on PATH and Chrome or Edge. In PowerShell, from a fresh clone, run

```powershell
py -3.12 -m venv .venv
$py = ".\.venv\Scripts\python.exe"
& $py -m pip install -r requirements.txt -r requirements-visual.txt
& $py -m uvicorn meeting_stack.app:create_app --factory --host 127.0.0.1 --port 8765
```

Open [the workspace](http://127.0.0.1:8765). For a model-free test, create a meeting, open **Meeting companion**, import a permitted VTT and search for a phrase. Stop the server with Ctrl+C before changing speech backends.

### Local speech and speaker diarization

Review the [Qwen3-ASR export](https://huggingface.co/mccma/sherpa-onnx-qwen3-asr-0.6B-q8-2026-12-11/tree/b1f0cd6f992d8ab43abac98980b0dcee7992e9a1) and [Nemotron export](https://huggingface.co/trishtan/nemotron-3-diarization-onnx/tree/363f3c09898d45cfe3adbded4bf3f09f9ed4383a) licenses and helper code first. The download fetches nine pinned assets, including a Python helper. The launcher checks SHA-256 before use. Keep the directory writable only by trusted users.

```powershell
& $py -m pip install numpy onnxruntime==1.32.0 sherpa-onnx==2.0.4
& $py -m meeting_stack.assets models --download
& $py -m scripts.local_meeting models --port 8766
```

Open [the speech workspace](http://127.0.0.1:8766). Confirm participant agreement, choose sources, record a short exchange and stop. Check the last words before closing. This experimental path processes eight-second windows plus context and inference time. It can miss short turns or repeat words at boundaries.

For the separate [WhisperLiveKit](https://github.com/QuentinFuxa/WhisperLiveKit) path, run `.\scripts\Setup-ASR.ps1` then `.\scripts\Start-MeetingStack.ps1 -Model base`. This uses a separate environment and downloads model weights. Splitting microphone and shared sound alone does not identify speakers.

### NVIDIA streaming preview on Windows x64

This separate option uses [NeMo-Speech.cpp v0.3.1](https://github.com/NVIDIA/NeMo-Speech.cpp/releases/tag/v0.3.1), [Nemotron 3.5 streaming ASR](https://huggingface.co/nvidia/nemotron-3.5-asr-streaming-0.6b) and [Nemotron 3 Diarization](https://huggingface.co/nvidia/Nemotron-3-Diarization). Review the upstream licenses before downloading. From the same PowerShell session after installing the base requirements, run

```powershell
& $py -m scripts.nemotron models/nvidia --download
& $py -m scripts.nemotron models/nvidia --port 8766
```

Open [the workspace](http://127.0.0.1:8766). The launcher checks the pinned archive and model hashes and runs one CPU speech server on a temporary loopback port. Stop with Ctrl+C. Each audio source gets its own streaming connection. Partial text is provisional. Final words carry timing, anonymous speaker labels where available and model revision. Eight possible labels do not imply eight people. Avoid this backend for Persian.

This is an experiment for supervised tests. The CPU can lag behind audio, the system can miss quiet voices and the current app cannot independently attend a call. Keep the primary recording when accuracy matters.

### Local language and vision models

Serve an installed model in Ollama on port 11434 or llama.cpp on port 8080. Replace `MODEL_ID` with its exact served name. Use `llamacpp` in place of `ollama` for that server. Append `--vision` only for an image-capable model.

```powershell
& $py -m meeting_stack.setup_local ollama MODEL_ID
```

Restart the workspace. Seven synthetic tasks check structured chat replies. Vision adds two generated images. Refresh qualification after 24 hours. Open **Meeting companion** and select **Ask recorder, skeptic & facilitator**. These are three sequential calls to one chat model. They cannot browse, send messages or run shell commands. Other tasks need separate qualification.

The public registry starts with loopback endpoints and no model selected. The hosted OpenAI-compatible chat adapter has simulated tests for authorization, redirects, failures and timeouts. No commercial endpoint is enabled or certified here. Check your local server's own network settings.

## Speech benchmarks

We used the full [MIT OpenCourseWare brainstorming workshop](https://ocw.mit.edu/courses/res-3-003-learn-to-build-your-own-videogame-with-the-unity-game-engine-and-microsoft-kinect-january-iap-2017/resources/collaboration-ideation-and-brainstorming/) as a development recording. Recognition ran **without captions**. The scorer used the publisher's English WebVTT afterward. Lower word error rate (WER) is better.

| Experiment | Duration | WER |
| --- | --- | ---: |
| Earlier best preprocessing on the short excerpt | 45 s | 66.7% |
| Timed large-v3 on a later WebRTC excerpt | 45 s | 23.3% |
| Single large-v3 offline pass with level adjustment | 28 min 49 s | 19.99% |
| Five offline passes aligned by word edits | 28 min 49 s | 19.40% |
| NVIDIA CPU streaming CLI, Nemotron 3.5 + Nemotron 3 Diarization | 28 min 49 s | 28.32% |
| Windows CPU WebSocket replay, Qwen3-ASR + Nemotron | 28 min 49 s | 35.45% |
| Five offline passes plus Windows transcript | 28 min 49 s | **19.10%** |
| [Pandemonium](https://github.com/BUTSpeechFIT/Pandemonium) joint transcription and diarization, best of four settings | 28 min 49 s | 35.69% |


NVIDIA processed the full WebM audio converted to mono 16 kHz PCM in 1,778 seconds on a shared eight-thread Windows CPU. It made 343 substitutions, 289 deletions and 409 insertions. The live app separately flushed a 47-second sample with 13 partial updates but missed the audience proposal. The AMI ES2004a mixed-headset trial timed out after 40 minutes. No AMI WER, speaker accuracy or overlap result is available. See [reproduction steps](CONTRIBUTING.md#reproduce-the-streaming-comparison).

The Windows replay flushed 217 windows in 1,356 seconds and stored 403 turns. It recovered the head-controlled game proposal but missed the following phrase. It made 355 substitutions, 121 deletions and 827 insertions. The run used one system lane on a development build before the storage optimization.

The six-pass offline vote made 184 substitutions, 160 deletions and 358 insertions across 3,676 reference words. We excluded 32 whole reference cues marked inaudible, which can count audible output as insertions. Five passes share a model. These results are specific to one recording and do not establish live latency or a sub-15% result.

In a separate controlled mixture the detector flagged 34 of 76 overlapping frames at the default threshold. In an offline note experiment, 53 of 61 candidate notes had one exact text match. A match proves that words occur in the transcript. It cannot prove a decision, interpretation or complete idea coverage. See [earlier transport evidence](REPLAY_EVIDENCE.json).

### Measure your own recording

Use a permitted WebM with Opus audio. The [replay command](scripts/replay_local.py) runs the app WebSocket and SQLite store in a temporary workspace. It prints aggregate counts and optional English WER. It feeds audio as fast as possible, so elapsed time measures throughput. Omit `--reference` for a capture-only check.

```powershell
& $py -m pip install "jiwer>=4,<5"
& $py -m scripts.replay_local work/sample.webm models --reference work/reference.vtt
```

### Compare offline transcripts

The [optional consensus tool](scripts/consensus.py) uses RapidFuzz word alignment. Put the best full English transcript first. Supply three to nine ASR passes from the same recording as local JSON files with a `text` field. The first transcript sets the positions and wins tied votes when among the leaders. The output drops punctuation and timestamps, may retain repetitions and cannot fill gaps absent from the anchor. It never rewrites the meeting.

To save sensitive text locally, explicitly append `--save-pass work/third.json` to the replay command above. Keep these files private. For three independently obtained passes, run

```powershell
& $py -m pip install "rapidfuzz>=3,<4"
& $py -m scripts.consensus work/vote-1800-0.json work/first.json work/second.json work/third.json
& $py -m scripts.score_session work/reference.vtt work/vote 1800
```

This scoring example expects a single recording up to 1,800 seconds. The reference is used only by the last command.

## How the parts fit

Browser MediaRecorder → per-source WebSocket → FFmpeg → [sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx) and Sortformer → timestamped SQLite turns → search, review and scoped MCP access.

[Freefall](https://github.com/walidboulanouar/freefall/tree/4ddb9ab5ba59b7576f63ae4d8a7423344bd25bee) supplies frame change detection, downscaling, JPEG encoding, frame types and image-message formatting. Its [MIT notice](meeting_stack/freefall/LICENSE) accompanies the source. TurnCite handles device selection, evidence and review. Desktop input automation is excluded. Icons come from [Lucide](static/vendor/lucide/LICENSE).

[Contributors](CONTRIBUTING.md) can start with one reproducible missed turn, an overlap fixture or a failing model contract. Keep raw meetings and credentials private.

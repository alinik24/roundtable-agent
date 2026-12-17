# Roundtable Agent
**A Windows meeting companion for people who want to see what the assistant heard and decide what it shares.**

[Getting started](#getting-started) · [Evidence](#what-we-tested) · [Contributing](#contributing)

> **Developer preview.** This project can help during a call you attend. It cannot independently join a Teams or Zoom meeting. Test your own microphone, source selection and transcription before relying on it.

## One meeting, three inputs

| Input | Workflow | Boundary |
|---|---|---|
| Room | Select a microphone in Meeting companion, then Record | Separate from computer audio |
| Online | Choose shared audio and select a tab with sound | The browser asks you to choose the source |
| Visual | Read a slide, picture or camera frame, then review the still | Windows text recognition stays local. Sending a reviewed image to a model is a separate action |

Use a phone as an input when Windows exposes it as a connected camera or microphone. Independent phone attendance is a planned test. Separate audio tracks indicate sources, not individual speakers.

Search this meeting without a model. With a qualified local model, choose a role, ask a question and review the draft. The assistant can challenge an assumption, facilitate discussion or suggest alternatives. Never treat a transcript as authorization for an external action.

## Getting started

Use Windows, Python 3.12, FFmpeg and Chrome or Edge. From PowerShell in the repository root:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt -r requirements-visual.txt
.\.venv\Scripts\python.exe -m uvicorn meeting_stack.app:create_app --factory --host 127.0.0.1 --port 8765
```

Open [the workspace](http://127.0.0.1:8765). This starts the notes and visual workspace. For speech, stop that instance first and run the following. The separate speech environment downloads upstream dependencies and model weights.

```powershell
.\scripts\Setup-ASR.ps1
.\scripts\Start-MeetingStack.ps1 -Model base
```

### Optional local assistant

Run an OpenAI-compatible local model in Ollama on port 11434 or llama.cpp on port 8080. Replace MODEL_ID with its exact served ID. Add `--vision` for image-capable models. No hosted account is required.

```powershell
.\.venv\Scripts\python.exe -m meeting_stack.setup_local ollama MODEL_ID --vision
```

Restart the workspace after qualification. Seven synthetic questions check chat formatting and content. Two generated images check basic vision. An inconsistent model identity or wrong answer stops setup. Renew the connection check after 24 hours. Other task routes require their own qualification. The public preview has no preconfigured external providers.

### What Freefall contributes

[Freefall](https://github.com/walidboulanouar/freefall/tree/4ddb9ab5ba59b7576f63ae4d8a7423344bd25bee) provides frame change detection, downscaling, JPEG encoding, frame types and image-message formatting. Its [MIT notice](meeting_stack/freefall/LICENSE) travels with the source. Roundtable supplies the browser device controls, speech history, model checks and owner review. Desktop clicks and keyboard injection are excluded. [Lucide](static/vendor/lucide/LICENSE) supplies interface icons.

## Review a recorded meeting

1. Create a new empty meeting. Open **Meeting companion → Import captions** and choose a WebVTT file. Labels from the file are marked as captions. Imported records follow the meeting’s AI settings.
2. Enter a phrase and select **Search this meeting**. This stays local. Granted MCP clients can also call `search_speech` for timestamped, revision-linked matches. Revocation applies to subsequent calls.
3. With a qualified chat model, select **Ask recorder, skeptic & facilitator**. Three sequential calls read the same recent turns independently. Expand a response to inspect its source. Responses remain drafts. These requests have no web, shell or messaging tools.

## What we tested

The [MIT workshop](https://ocw.mit.edu/courses/res-3-003-learn-to-build-your-own-videogame-with-the-unity-game-engine-and-microsoft-kinect-january-iap-2017/resources/collaboration-ideation-and-brainstorming/) played through two local WebRTC peers. We measured received sound in both directions and decoded video. Return speech was a prepared WAV. [Results](REPLAY_EVIDENCE.json) include limitations. This is a transport test. Neither speaker accuracy nor live reasoning latency has been established.

To reproduce, supply a short permitted MP4 and a reviewed WAV. The trial uses an isolated headless Chrome session. It does not open your physical microphone or camera.

```powershell
.\.venv\Scripts\python.exe -m pip install pytest playwright
.\.venv\Scripts\python.exe -m pytest -q
node --test tests/companion.test.cjs
.\.venv\Scripts\python.exe -m scripts.browser_room_trial workshop.mp4 reply.wav
```

### Recognition quality

The 45-second workshop excerpt exposed a serious failure. On a second replay the baseline missed the audience proposal. Word error was 76.7% against 30 audible caption words. The best of six preprocessing and voice-activity configurations still had 66.7% error. The same three-role review found the proposal when supplied with publisher captions. This small, noisy example is a regression fixture, not a population estimate.

For a matched comparison, use a 45-second clip starting at the beginning of the workshop, the corresponding full English caption file and a locally cached faster-whisper base model. The first command saves received audio locally. Run in an empty test directory within the checkout or change the output filename between runs.

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-replay.txt
.\.venv\Scripts\python.exe -m scripts.browser_room_trial workshop.mp4 reply.wav received.webm
.\.venv\Scripts\python.exe -m scripts.score_workshop received.webm workshop.vtt
```

### Audio-only speaker replay

On a fresh WebRTC replay of the same excerpt, leveled audio plus timed large-v3 transcription scored **7 errors in 30 words (23.3%)**. Only the scorer used captions. Two anonymous clusters followed the four reference turns in order. All three reviews recovered the proposed interaction. The last phrase was disputed and withheld from the panel. This is post-capture analysis on a development example. Overlap, live latency and the 15% word error goal remain open.

For a local CPU run, place the [Nemotron export](https://huggingface.co/trishtan/nemotron-3-diarization-onnx/tree/363f3c09898d45cfe3adbded4bf3f09f9ed4383a) model and helper in an external folder as sortformer.onnx and sortformer_stream.py. Use the [Qwen3-ASR export](https://huggingface.co/mccma/sherpa-onnx-qwen3-asr-0.6B-q8-2026-12-11/tree/b1f0cd6f992d8ab43abac98980b0dcee7992e9a1) with its tokenizer directory intact. Review the upstream licenses before use. From the project environment with FFmpeg on PATH, use a private scratch directory outside Git.

```powershell
python -m pip install numpy onnxruntime==1.32.0 sherpa-onnx==2.0.4
ffmpeg -n -i received.webm -ar 16000 -ac 1 room.wav
ffmpeg -n -i room.wav -af "highpass=f=90,dynaudnorm=f=150:g=7:m=30" level.wav
python -m scripts.attribute_replay level.wav frames.json --runtime D:/models/sortformer
python -m scripts.attribute_replay level.wav local.json --frames frames.json --qwen D:/models/qwen
```

Local Qwen alone missed words. The reported 23.3% used a separate timed ASR service with Qwen as a cross-check. If you have an approved non-billed STT model in the registry, explicitly opt in with `--model KEY --send-audio-to PROVIDER --compare local.json` instead of `--qwen D:/models/qwen` and use a new output file. This sends the WAV to that provider. No service is selected automatically.

Append `--meeting ID` to an ASR command to import into an empty, approved meeting. Review the raw wording before acting. Exclusive activity measures speaker dominance, not identity confidence. A lexical agreement filter can miss meaning changes. Only the three-role panel suppresses disputed turns.

## Contributing

Start with a failing test or an anonymized measurement. Current priorities are speaker overlap, natural pause and interruption handling, slide grounding, phone input and reproducible Windows setup. Report your device class, model revision, sample duration and observed errors. Keep recordings, meeting text, credentials and model files outside Git. Obtain consent before testing with other people.

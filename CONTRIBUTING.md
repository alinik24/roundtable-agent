# Contribute to TurnCite

Pick one reproducible meeting failure. A useful issue describes the expected turn, what the app did and the shortest synthetic or redistributable fixture that reproduces it. Leave out personal names, meeting exports, local paths and network details.

## High-value experiments

* **Speech boundaries** — put a short proposal across the eight-second boundary. Measure dropped and duplicated words, including the tail after Stop.
* **Overlap** — alternate two speakers, then overlap them for a known interval. Report false positives and missed frames alongside speaker-attributed errors. Two capture lanes cannot establish diarization accuracy.
* **Grounding** — revise or revoke a source mid-request. A stale answer must never be shown as current.
* **Multilingual meetings** — test names, units and negations in English, German and Persian. The English WER script strips non-ASCII text. Use language-appropriate scoring and human review for other languages.

## Test a change

Follow [setup](README.md#run-locally). From PowerShell with Node.js installed, run

```powershell
& $py -m pip install pytest "jiwer>=4,<5" "rapidfuzz>=3,<4"
& $py -m pytest -q tests
node --test tests/*.cjs
node --check static/app.js
```

With Playwright for Node and Chrome installed, `node scripts/check-demo.cjs` checks the offline demo, verifies it sends no network requests and regenerates the preview screenshot. Review changes before staging it.

For a speech comparison, use [the replay command](README.md#measure-your-own-recording) with identical input, model revisions and hardware. Report the exact commit, fixture duration, processing mode, error counts, elapsed time and limitations. Keep the reference out of inference. Only a paced capture can demonstrate live latency.

## Code map

- [App and WebSocket](meeting_stack/app.py) → [local speech](meeting_stack/live_turns.py) → [SQLite store](meeting_stack/store.py)
- [Panel rules](meeting_stack/panel.py) → [meeting companion](static/companion.js)
- [Model boundaries](meeting_stack/transport.py) and [local qualification](meeting_stack/setup_local.py)
- [MCP tools](scripts/meeting_mcp.py) and [grant checks](meeting_stack/agent_access.py)

Send a small pull request with one failing case, the fix and the test result. Include the upstream license and pinned revision when adopting code or weights. Do not commit generated credentials, model binaries, recordings, local databases or provider configuration.

## Reproduce the streaming comparison

Use an authorized local WAV. Only the scorer reads reference text. The NVIDIA file CLI sends audio in 160 ms chunks as fast as possible. It does not simulate browser pacing, network conditions or microphone quality. Its default endpointing differs from the app. Use [the pinned CLI](https://github.com/NVIDIA/NeMo-Speech.cpp/blob/v0.3.1/docs/cli.md) and verified assets from the NVIDIA setup in the README. Run these commands from the project root using an empty work directory.

```powershell
Expand-Archive models/nvidia/cpu.zip -DestinationPath work/nvidia-runtime
$nv = (Get-ChildItem work/nvidia-runtime -Recurse -Filter nemo-speech.exe | Select-Object -First 1).FullName
& $nv transcribe work/workshop.wav --stream --model models/nvidia/asr.gguf --diar-model models/nvidia/diar.gguf --device cpu --json --output work/workshop-1800-0.json
& $nv transcribe work/ES2004a.wav --stream --model models/nvidia/asr.gguf --diar-model models/nvidia/diar.gguf --device cpu --json --output work/ami.json
& $nv diarize work/ES2004a.wav --model models/nvidia/diar.gguf --device cpu --format rttm --output work/ami.rttm
& $py -m pip install "jiwer>=4,<5" "rapidfuzz>=3,<4" scipy
& $py -m scripts.score_session work/workshop.vtt work/workshop 1800
& $py -m scripts.score_ami work/ami_public_manual_1.6.2.zip work/ami.json --rttm work/ami.rttm
```

Use the [AMI manual annotations](https://groups.inf.ed.ac.uk/ami/AMICorpusAnnotations/ami_public_manual_1.6.2.zip) and the [pinned mixed-headset recording](https://huggingface.co/datasets/FluidInference/ami-corpus-mirror/blob/722d8891643e1e4dc62cfd0d198fa05a1646c3cc/sdm/ES2004a.Mix-Headset.wav). Scoring uses four manual word files, excluding punctuation elements. It lowercases English and splits on non-alphanumerics. WER orders words by start time. cpWER finds the minimum total edit distance over speaker assignments, padding missing groups with empty streams. The optional RTTM comparison uses 10 ms frame centers with simultaneous annotated words as a proxy for overlap. This is not a full diarization error rate. Keep all audio, annotations, RTTM and transcript outputs outside Git.

### Multilingual and speaker-attributed scoring

For a real English/German/Persian conversation with independently annotated word timings, save reference and hypothesis as JSON with `words` entries containing `start` and `end` in seconds, `speaker` and `word`. Use the same audio interval and speaker-label policy for all systems. Unicode scoring retains German and Persian words and standardizes common Arabic/Persian letter variants and Persian half-space forms. English historical measurements retain their original normalization.

```powershell
& $py -m scripts.score_ami work/reference.json work/hypothesis.json --reference-json --multilingual --reference-rttm work/reference.rttm --rttm work/hypothesis.rttm
```

With full reference and hypothesis RTTM speaker intervals, the scorer additionally computes 10 ms frame-center DER with zero collar, including overlap and false alarms during silence. Record this policy with the report. Do not equate annotation-word overlap with true diarization error.


### Controlled hybrid replay

Start the local speech service, configure recently qualified refinement, vision and research routes, then run `python -m scripts.replay_hybrid --microphone public-mic.wav --system public-system.wav --screen first-slide.jpg --screen revised-slide.jpg --camera board.jpg --camera revised-board.jpg --output work/hybrid-report.json --public-fixtures-confirmed`. Use 30–60 second 16 kHz mono PCM16 public or explicitly permitted recordings, and controlled JPEGs. The replay injects audio at the native capture cadence without opening devices. It retains an isolated state and a report containing transcript, per-lane flush, audio provenance, visual observations and research drafts. The gate exits unsuccessfully if the required branches are incomplete. Physical device acceptance requires a separately consented live meeting.

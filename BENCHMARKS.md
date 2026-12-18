# TurnCite speech benchmarks

## The missed-proposal problem

Meeting transcription is an evidence problem. A fluent transcript can omit an entire contribution, and later language-model analysis can then give a confident reading of an incomplete conversation. TurnCite preserves capture lanes, timing and transcript revisions to make those omissions observable.

The development recording is the 28-minute, 49-second MIT OpenCourseWare [Collaboration, Ideation and Brainstorming workshop](https://ocw.mit.edu/courses/res-3-003-learn-to-build-your-own-videogame-with-the-unity-game-engine-and-microsoft-kinect-january-iap-2017/resources/collaboration-ideation-and-brainstorming/). The speech models received audio alone. Publisher captions were used for scoring afterward.

| Pipeline | Audio | WER ↓ | Scope |
|---|---:|---:|---|
| Whisper large-v3, one offline level-adjusted pass | 28:49 | 19.99% | Offline English |
| Five aligned offline passes | 28:49 | 19.40% | Offline English |
| NVIDIA Nemotron 3.5 + Nemotron 3 Diarization, streaming CLI | 28:49 | 28.32% | Windows CPU, single mixed input |
| Qwen3-ASR + Nemotron, application WebSocket replay | 28:49 | 35.45% | Windows CPU, single system lane |
| Six-pass offline consensus | 28:49 | **19.10%** | Offline English |
| Pandemonium joint ASR and diarization, best tested setting | 28:49 | 35.69% | Joint offline experiment |

The NVIDIA streaming CLI ran for 1,778 seconds and made 343 substitutions, 289 deletions and 409 insertions. The application replay of a separate 47-second excerpt flushed with 13 partial updates and missed the audience's proposal. The full Windows replay flushed 217 windows in 1,356 seconds and stored 403 turns. The six-pass consensus made 184 substitutions, 160 deletions and 358 insertions across 3,676 reference words. Thirty-two whole reference cues marked inaudible were excluded. Five of the passes shared a model.

These are previously published development measurements, reproduced in [the public predecessor revision](https://github.com/alinik24/turncite/tree/066923a8a212ba9c01b6606a989a6fe529ea29d7). They measure one English recording. They cannot establish speaker accuracy, latency in a real hybrid meeting or multilingual superiority.

## Next acceptance measurements

| Measurement | Status |
|---|---|
| English, German and Persian code-switched recording, two or more speakers | Pending real-audio corpus and timed reference |
| WER by language and code-switched span | Pending |
| Speaker-attributed WER (cpWER) and diarization error rate (DER) | Pending |
| First partial latency and final segment delay | Pending paced physical/replay trial |
| Native microphone + Windows WASAPI loopback, device-change handling and flush | Pending physical Windows test |
| Rolling audio refinement with a qualified timed ASR endpoint | Pending real-model acceptance |
| AMI overlapping-speaker evaluation | Previous run timed out; no score |

The existing AMI scorer now also accepts timed Unicode word references and computes multilingual WER/cpWER and zero-collar, overlap-inclusive DER from reference and hypothesis RTTM files. Its synthetic scoring cases pass. The existing below-15% WER goal remains open. Use the same audio, reference and segmentation protocol across backends. Report failures and timeouts with scores rather than silently omitting examples.

## Reproduce

Use the [streaming comparison instructions](CONTRIBUTING.md#reproduce-the-streaming-comparison), the [AMI scoring harness](scripts/score_ami.py), the [application replay](scripts/replay_local.py), and the [benchmark source recording](REPLAY_EVIDENCE.json). Keep sensitive recordings, transcripts and model files outside tracked paths. Publish aggregate metrics and share redistributable fixtures where possible.

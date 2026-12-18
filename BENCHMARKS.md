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

## December 18, 2026: real multilingual and overlapping speech

The human-recorded [ASR Code Switch benchmark](https://huggingface.co/datasets/Perle-ai/ASR_Code_Switch) provides mixed-language speech with reference transcripts. A fixed development sample contains rows 0–9 (German/English) and 900–909 (Persian/English), 147.8 seconds and 332 Unicode-normalized reference words. Rows 10–14 and 910–914 form a separate 67.6-second holdout. Audio alone goes to the recognizer. Orthographic normalization preserves the writing systems and does not translate or transliterate English terms.

| System | DE/EN WER | FA/EN WER | Aggregate WER | Scope |
|---|---:|---:|---:|---|
| Whisper large-v3, configured endpoint | 3.11% | 35.97% | 16.87% | Development, no timed segments |
| faster-whisper large-v3, configured endpoint | 3.11% | 35.25% | 16.57% | Development, timed segments |
| faster-whisper with language/script prompt for Persian, DE baseline | 3.11% | 25.90% | 12.65% | Development, known pair |
| Qwen3-ASR 0.6B ONNX Q8 | 15.03% | 85.61% | 44.58% | Development, Windows CPU |
| Qwen3-ASR 1.7B Q8, OpenASR 0.2.4 | 5.70% | 53.96% | 25.90% | Development, Windows CPU, 97.6 s processing |
| faster-whisper generic script prompt | 4.49% | 41.03% | 21.56% | Holdout, no known pair |

English terms written phonetically in Persian were a recurrent source of errors. A constrained span-restoration experiment reached 20.14% FA/EN on development and 32.05% on holdout. Neither the prompted route nor the restoration experiment clears the per-pair 15% gate. These are isolated code-switched utterances, so multilingual overlapping dialogue still needs evaluation. See the [benchmark paper](https://arxiv.org/abs/2605.19069).

The [AMI Meeting Corpus](https://groups.inf.ed.ac.uk/ami/corpus/) provides four-speaker meetings with speaker-attributed words and time intervals. We tested fixed 30-second excerpts of ES2004a from a mixed channel, using word starts within each excerpt for references. DER uses annotated speaker segments, zero collar and includes overlap. Speaker permutation is optimized independently for cpWER. The OpenASR speaker time intervals are native approximate segments.

| System / excerpt | WER | cpWER | DER | Annotated word overlap |
|---|---:|---:|---:|---:|
| Nemotron 3.5 + Nemotron 3, 570–600 s | 40.88% | 48.18% | — | 9.59 s |
| MOSS Transcribe Diarize Q8, 570–600 s | 24.09% | 11.68% | 37.14% | 9.59 s |
| MOSS Transcribe Diarize Q8, 810–840 s | 20.91% | 11.82% | 40.15% | 8.87 s |

The MOSS run used [OpenASR 0.2.4](https://github.com/QuintinShaw/openasr/releases/tag/v0.2.4), released on December 18, and returned four anonymous speaker groups per excerpt in 66.5 seconds combined on a Windows CPU. It returned zero concurrent word intervals in both excerpts. Its cpWER clears 15%, but its ordinary WER and missed overlap remain gating issues. Its English/German pack does not currently list Persian support. [Upstream MOSS model](https://github.com/OpenMOSS/MOSS-Transcribe-Diarize).

Additional candidates screened December 18 include [Dots Scribe](https://github.com/studio-dots-ai/dots.scribe), a joint model with a memory requirement beyond the tested laptops, and [Persian Whisper v6](https://huggingface.co/givia/whisper-large-v3-turbo-persian), published December 13. The latter was checksum-verified and decoded one code-switched sample, still rendering English technical terms phonetically in Persian. The initial trial was stopped under local RAM pressure. When the paired CPU worker recovered sufficient memory, the checksum-pinned model completed all fifteen utterances in 302.7 seconds of recognition work. Its WER was 30.94% on the ten development utterances and 34.62% on the five holdout utterances. It did not improve the code-switch gate. The configured NVIDIA Nano Omni trial accepted public audio, but its two exploratory outputs replaced or mistranscribed technical terms. These partial trials have no published corpus WER and do not qualify for promotion.

The live rolling refinement endpoint returned eight timed alternatives for a separate 45-second real workshop recording, stored with audio provenance. Windows OCR and a qualified vision endpoint interpreted one controlled technical-board image. The automatic researcher combined its OCR text with a stored speech turn, identified the undefined latency measurement methodology, and returned draft questions linked to the source revision. These checks cover model transport, changed-frame processing, and evidence persistence. Physical webcam, screen sharing, mixed-source capture and multilingual speaker overlap in the same live meeting remain open.

## December 18 continuation: language-specific recognition and hybrid replay

On a new ten-utterance Persian–English sample (Perle rows 920–929, 132 reference words), the December [Shenava Rizeh v1.5 ONNX](https://huggingface.co/Reza2kn/Shenava-Rizeh-v1.5-sherpa-onnx) compact Zipformer scored 32.58% WER and faster-whisper with a Persian hint scored 31.06%. Reconciliation of their acoustic hypotheses by an institution-hosted model scored **15.91%** (18 substitutions, 3 deletions), without providing reference text to the model. This result is an experimental draft path and remains above the 15% gate. A tightened reconciliation prompt scored 29.73% on a second untouched ten-utterance sample (rows 930–939), versus 27.03% for Whisper and 27.70% for Shenava. The experiment therefore does not qualify as a general automatic code-switch correction. The benchmark authors report 16.4% Persian–English WER even for their best tested commercial recognizer on the full 300-utterance pair. Their full-corpus result is not directly comparable to our small fixed subsets. [Perle updated benchmark](https://perle.ai/resources/asr-code-switching-revisited-updated-benchmarks-arabic-persian-german/). On a separate ten-utterance FLEURS Persian monolingual sample, the same compact recognizer reached **4.04% WER** (6 substitutions, 5 insertions). On ten English and ten German FLEURS test utterances, faster-whisper reached **6.09%** and **4.33% WER**, respectively. All three monolingual results use test rows 20–29 from the mteb/fleurs mirror. These fixed small samples measure read speech separately from code switching and meetings. The compact model is distributed separately under GPL, with no model weights packaged here. An optional loopback service passed a real speech probe and the existing audio-backed refinement route returned four window alternatives with a persisted audio digest after bounded long-input splitting.

A source-separated comparison reconstructed the two AMI excerpts at their published timings using real individual-headset utterances from the [AMI IHM dataset](https://huggingface.co/datasets/edinburghcstr/ami). Original continuous headset downloads failed, so this is an utterance-aligned simulation with known channel attribution. The Whisper runs obtained 18.25% and 19.09% cpWER and 94.47% and 98.53% overlap recall using coarse ASR segment intervals (46.27% and 31.16% precision). This does not establish mixed-channel separation or word-accurate overlap and the original mixed-channel results above remain the comparison baseline.

A separate controlled two-talker stress test superimposed four real FLEURS English recordings in two pairs with both voices starting together. A 20 MB [Conv-TasNet ONNX](https://huggingface.co/iamdgarcia/ConvTasNet_Libri2Mix_sepnoisy_16k-onnx) separator ran on CPU in 19.88 and 26.94 seconds for 8.58 and 11.44 seconds of input. With the same Whisper endpoint, cpWER fell from 64.10% to 43.59% in pair 1 and from 60.42% to 56.25% in pair 2. Although separating channels recovered some words, these results remain well above the target. This is a controlled mix of independently recorded real speech, not a naturally overlapping meeting.

The paced controlled hybrid replay used two simultaneous 45-second lanes (real German/Persian-English benchmark speech and AMI meeting audio), encoded with the actual native capture path, and two changing controlled screen and camera sequences. Both speech lanes flushed and both final audio-backed refinements were stored. OCR and semantic model drafts were stored from both visual lanes. Initial background research synthesis was blocked by a changed model identity. A fresh seven-case qualification passed at 7/7 and the operator identity was updated. The subsequent steering request succeeded on the saved hybrid meeting, citing two speech revisions and five evidence records. Automatic research first produced visual-only drafts while partial speech revisions were still changing, motivating a follow-up scheduling and response parsing repair. The replay now retains failure evidence in isolated state, and final native windows are refined even if the capture stops before the next regular 45-second window. After those fixes, a full paced repeat passed in **65.219 seconds** with two completed audio lanes, three stored primary turns, two distinct audio-backed refinements, semantic drafts from both screen and camera, and an automatic model draft with a speech revision citation. This is a controlled end-to-end software replay of real recordings and generated frames. A second coherent product-design replay used two actual 45-second AMI excerpts and controlled screen/whiteboard frames showing remote-control usability and price constraints. The combined gate passed in **76.703 seconds** with two complete audio lanes, two primary turns, two refinements, both visual lanes, and two automatic research drafts. A subsequent contextual research request used only separately entered public search terms. The model cited one actual speech revision and one retrieved paper DOI from four paper metadata results. Metadata and drafts still require factual review. Physical capture with participants and mixed-channel overlap accuracy remain unverified.

## Reproduce

Use the [streaming comparison instructions](CONTRIBUTING.md#reproduce-the-streaming-comparison), the [AMI scoring harness](scripts/score_ami.py), the [application replay](scripts/replay_local.py), and the [benchmark source recording](REPLAY_EVIDENCE.json). Keep sensitive recordings, transcripts and model files outside tracked paths. Publish aggregate metrics and share redistributable fixtures where possible.

Run the code-switch comparison with `python -m scripts.benchmark_code_switch --model PROVIDER::MODEL --directory work/code-switch --offset 0 --offset 900 --count 10`. Use a separate output directory, offsets 10 and 910, and count 5 for holdout. Results retain the audio SHA-256, timing availability, reference and error counts locally.

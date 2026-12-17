# Contribute to Roundtable Agent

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

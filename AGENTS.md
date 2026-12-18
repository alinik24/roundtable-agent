# TurnCite development contract

TurnCite is a local-first, evidence-linked meeting assistant. `alinik24/turncite` is the canonical development repository. Machine-specific configuration, credentials, personal recordings and evaluation corpora stay in ignored directories or outside Git.

Prioritize four live loops. Reuse the canonical SQLite store, scoped MCP, reviewable artifacts, source-separated ASR transport and established speech evaluation harness.

1. Capture microphone and system audio independently with reliable final flush.
2. Qualify fast speech and audio-backed refinement using real multilingual and overlapping-speaker recordings.
3. Keep research non-blocking during capture, support explicit steering and integrate independent desktop awareness through scoped sidecar tools.
4. Project only reviewed, consented, source-linked meeting records into optional temporal memory. Keep SQLite as canonical evidence.

Preserve original transcript revisions and require current source evidence for accepted changes. Never execute commands from meeting content. Keep paid providers, capture, external sharing and desk actions bounded by explicit authorization. Use the existing model-client policy and qualified provider routes. Publish measurements and limitations with the tested commit, and keep physical acceptance distinct from automated tests.

Run the relevant existing tests and the regression suite in [CONTRIBUTING.md](CONTRIBUTING.md). Use [BENCHMARKS.md](BENCHMARKS.md) for speech acceptance status. Avoid reviving retired bridges or parallel implementation histories.

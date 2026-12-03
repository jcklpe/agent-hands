---
attention: historical
status: closed
implementation: first-path
reviewed: 2026-12-03
---
# Local transcription and model storage
Historical record. Closed 2026-12-03. Stable slug: `local-transcription`. Current procedures live in [setup-transcription](../../setup-transcription/SKILL.md) and [transcribe-media](../../transcribe-media/SKILL.md).

[Implementation and handoff tasks](local-transcription.todo.md). The user approved proceeding with the agreed design on 2026-11-26 and requested a handoff before implementation. Codex prepared these records; Claude took over the same day and built the first setup, transcription and cleanup path with short local validation. No full-length recording run, cloud upload or publication is part of this work. No private recordings or correspondence belong in this repository.

## Direction agreed in discussion
Provide one portable Agent Hands interface with hardware-appropriate engines. Accuracy and practical performance take precedence over using one engine everywhere. Support macOS, Linux and Windows; distinguish native Windows from WSL. Inspect existing CLIs and MCPs before building adapters. Use JSON5 for human-edited settings. Keep temporary media in private per-run directories beneath the configurable Agent Hands root, with explicit lifecycle handling. Default final transcripts beside the source recording with an output override. The consumer, not Agent Hands, owns archival placement and interpretation.

## Selected implementation direction
Build a small Agent Hands orchestration layer over upstream inference engines rather than adopting any of the three inspected application wrappers wholesale. This reuses model execution and decoding; it does not implement speech recognition. Candidate backends: MLX Whisper for Apple Silicon, faster-whisper/CTranslate2 for NVIDIA or CPU, and whisper.cpp as a portable native alternative. Start with one working backend, then verify the common contract on a second before claiming portability. Do not implement all three speculatively. Benchmark before selecting the Mac default.

The conclusion concerns interface and lifecycle fit, not comparative transcription quality. Public sources were cloned for read-only inspection; their code was not executed, dependencies were not installed, and no performance tests were run. Licenses below are package declarations, not a complete dependency-license audit.

## What is built
- [setup-transcription](../../setup-transcription/SKILL.md) owns the shared runtime: `doctor`, `engine`, `model`, `configure`, `runs` and `cleanup-runs`, each previewing before `--execute`. [transcribe-media](../../transcribe-media/SKILL.md) runs one range of a recording with the configured engine and model.
- The first engine is MLX Whisper 0.4.3 on macOS Apple silicon, in a uv-locked environment under `engines/`. The lock leaves out PyTorch, which MLX Whisper declares but imports only for model conversion, and resolves only releases published at least two weeks before locking. The user approved both choices along with the downloads.
- The orchestrator's own environment holds one dependency, `json5`, approved separately, so settings are parsed by a real JSON5 parser.
- The second engine is whisper.cpp 1.9.5, compiled with Metal from the release archive pinned by SHA-256 in `engines/whisper-cpp/source.json`, using a locked cmake that is removed after the build. Version 1.9.6 was three days old, so the two-week rule selected 1.9.5. The user approved the source, cmake and model downloads. A per-run `--engine` override lets the same excerpt run on either engine without changing settings.

## Implementation choices
- **Models download over plain HTTPS, not through huggingface_hub.** Setup reads the revision's file list and hashes from the Hugging Face API, fetches pinned `resolve` URLs into a `.partial` folder with range resume, checks each file's published SHA-256 (or Git blob hash for small files), writes `model.json` and only then renames the folder. No Hugging Face cache is involved.
- **The engine runs as a child process in a minimal environment.** Inherited tokens, cache and proxy variables are dropped, Hugging Face offline mode is forced, and every cache the engine might use points into the run folder. MLX Whisper loads a local model path without network access.
- **A run is live exactly while it holds an OS lock on its folder.** Cleanup removes only folders whose lock it can take itself, and deletes them while holding that lock.
- **A range or `--whole` is required.** This keeps an accidental full-length run from happening on a long recording; it was added during implementation.
- **Publication never overwrites by accident.** Each output is copied beside its destination and hard-linked into place, which fails if a file appeared meanwhile; `--replace` uses an atomic replace instead. A failure part-way reports which files were and were not written.

## Live findings
Tested on 2026-11-26 on an M1 Pro with 16 GB and macOS 15.5.
- Installing the engine took 32 seconds and 452 MB on disk. The tiny model (74 MB) downloaded in 9 seconds and large-v3-turbo (1.6 GB) in 164 seconds, both hash-verified.
- A 13-second clip spoken by the macOS `say` voice took 4.5 seconds end to end with the tiny model: 1.2 seconds to import the engine, 0.1 to load and 2.7 to recognize. Every sentence came back, with small slips such as "draw" for "draws". Repeating the same clip took 0.4 seconds to recognize instead of 2.7, so the first run after installation carries a one-time warm-up cost.
- A 45-second excerpt of a recorded presentation the user supplied took 6.9 seconds with large-v3-turbo: 0.3 to extract audio, 1.4 to import, 0.9 to load and 3.9 to recognize, with 2.5 GB peak GPU memory and 560 MB peak process memory. It produced eight coherent segments with no repetition and no temperature fallback. The model load followed the download, so the file was probably still in memory; a load after a restart was not measured. The transcript stays private and was given to the user for review.
- Comparing the user's cache folders before and after found nothing new outside the transcription folder except uv's package cache and macOS's shared cache of compiled GPU shaders, which macOS manages for every app and which explains the faster second runs.
- Building whisper.cpp failed at first because this Mac's Command Line Tools have an incomplete C++ header folder (11 entries instead of about 180), which breaks any C++ build. Setup now detects that with a one-line probe and compiles against the macOS SDK's complete headers. The user then reinstalled the Command Line Tools (16.4); afterwards C++ compiled without the fallback, and the already-built whisper.cpp kept working.
- An offline test found that a download cut off by the server was treated as complete and then discarded for the wrong size, losing the resumable part. It is now reported as interrupted and kept.

## Engine comparison, 2026-11-26
The same 45-second excerpt, the same large-v3-turbo model at 16-bit precision (MLX and ggml conversions), English, temperature 0 with no fallback, greedy decoding and conditioning on previous text. whisper.cpp ran with its defaults of four CPU threads and flash attention.

| | MLX Whisper 0.4.3 | whisper.cpp 1.9.5 |
| --- | --- | --- |
| Install size | 452 MB (Python environment) | 17 MB (one program plus its source archive) |
| First run after install | 6.4 s engine time, 3.9 s recognition | 19.8 s, of which about 16 s fell outside whisper's own timers while macOS compiled GPU shaders |
| Warm runs | 3.7–5.0 s engine time: about 1 s Python import, 0.3–0.9 s load, 2.2–2.4 s recognition | 3.0–3.3 s: 0.7–0.9 s load, 2.1 s recognition |
| Segments | 8 | 10, splitting two long sentences |
| Wording | Identical apart from one pronoun and the last words before the cut | whisper.cpp kept a short final phrase at the cut that MLX left out |

Timestamps agreed within half a second. Memory is not comparable: MLX reports 2.5 GB of GPU memory plus 0.6–1.8 GB of process memory, while whisper.cpp reports 1.9 GB of process memory that already includes its GPU buffers on unified memory. On this excerpt neither engine is clearly more accurate, and their warm speed is the same. One excerpt is not a quality ranking.

The user chose whisper.cpp with large-v3-turbo as the default on 2026-11-26, following the agent's recommendation: a 17 MB install without Python, and the engine that can later build for Linux and Windows. MLX Whisper stays installed for comparison. A run of the synthetic clip with the new settings took 3.3 seconds.

## Candidate evidence, 2026-11-25
### transcribe-anything
[Repository](https://github.com/zackees/transcribe-anything), inspected revision `3b7a860ac4a7f1e31c4d5d19ef4c678dafa396e3`, package version 4.1.2, BSD-3-Clause. Broad multi-backend CLI, isolated environments and configurable runtime cache are useful existing work. However, the Mac adapter builds a dependency declaration pointing to an unpinned Git repository, directly creates `~/.cache/whisper/mlx_models`, and synthesizes a one-minute subtitle interval when text lacks segments. The API explicitly installs models on first run and carries URL acquisition, static FFmpeg provisioning, optional servers and streaming alongside file transcription. Sources: `pyproject.toml`, `src/transcribe_anything/whisper_mac.py`, `api.py`, `util.py`. Its runtime override does not by itself govern every cache path. Adoption would require constraining or patching these behaviors; pinning the outer package alone would not pin that Git dependency. Do not infer a security vulnerability from these scope mismatches.

### local-transcription-service
[Repository](https://github.com/josetseph/local-transcription-service), inspected revision `f6cff5d927946eaf5a36db73ee29f70faaa0a3ce`, package version 0.1.0, MIT. Closest conceptual match: platform-aware engines, local model paths, configurable model root, shared segment representation, several output formats, cleanup in a finally block. Current Mac defaults also include Phonon, with live-capture and multiple MLX-related dependencies in the base install. Configuration searches ancestor directories for a generic `config.yaml`. Missing or mismatched local model selection can warn and fall back to a downloadable model. Cache environment assignment uses setdefault, so an inherited environment can override the selected root. File processing writes to cwd by default; writers use direct write_text with no existing-output refusal. Sources: `pyproject.toml`, `config.py`, `whisper_engine.py`, `cli.py`, `writers.py`. Useful design reference, but adopting it would import and then override substantial application behavior. The observed test files cover capture and Markdown/summary behavior; that is not proof of inference or cross-platform quality.

### whisper-transcribe-mcp
[Repository](https://github.com/ZahiriNatZuke/whisper-transcribe-mcp), inspected revision `7351410a606887c13d85a11851f693876a03d6c2`, package version 1.1.3, MIT. Small MCP interface with optional local/cloud dependencies and a lockfile. In `whisper_transcribe/server.py`, local WhisperModel construction hard-codes CPU/int8, and presence of OPENAI_API_KEY selects cloud processing. Post-processing is an additional feature. No MLX/hardware selection solves the requested optimization needs here. The MCP transport does not replace runtime/model management. Not selected as the foundation; later MCP exposure can wrap the same bounded local operation without introducing a second execution implementation.

## Agreed capability-owned storage
Co-locate all transcription state under the existing configurable Agent Hands state root, defaulting to `~/.agent-hands/transcription/`. Organize by capability, not abstract categories. Do not create general top-level model or runtime stores for hypothetical future sharing.

```text
transcription/
  config.json5
  engines/<engine-and-version>/
  models/<model-distribution-and-revision>/
  runs/<run-id>/
```

- `engines/` contains inference software and its dependencies: a native executable or isolated, locked Python environment. Avoid a second term or directory called runtimes. Existing compatible external installations may be referenced explicitly rather than copied. Machine-specific environments are recreated, not synced across operating systems; system GPU drivers remain system-owned.
- `models/` contains weights, tokenizer and model configuration. Identify the actual distribution, format and revision: MLX and CTranslate2 conversions of the same base model are distinct files. Do not nest by engine as a generic taxonomy. Preserve a backend's required cache structure within the owned model area where necessary without duplicating weights. A per-model manifest records source, revision, hashes, license and download completion. No central registry or artifacts directory is needed.
- `config.json5` is the human-edited selection of engine, model, device and decoding options. Use a real JSON5 parser, never eval. Preserve comments during edits or preview a complete replacement. There is no need for a config directory containing only one file. Generated exchange data and manifests may use standard JSON.
- `runs/` owns temporary extracted audio, intermediate outputs and small status records, with private permissions appropriate to the platform. Clean successful and handled-cancelled runs. Report crash leftovers and support preview/explicit cleanup only when a lock/liveness check establishes inactivity; age or a bare PID alone is insufficient. Never delete source recordings or final transcripts through run cleanup.

All backend cache paths must be controlled or explicitly documented; inherited environment variables must not silently defeat the configured root. An override supports another disk. This pattern applies to this capability; it is not a migration of other tools or a general model-management framework.

## Output and boundaries
Default `recording.transcript.md` and `recording.transcript.json` beside the supplied file; explicit destination override; optional SRT. Refuse collisions unless replacement is requested. Stage results before publication, report partial publication if multiple outputs cannot be completed, and never present interrupted output as complete. Preserve source media. Record model/engine identity, processing settings, timestamps and coverage; retain raw recognition separately from later edited prose. Do not invent timestamps or speaker identities when unavailable. The skill should describe limitations without turning a transcript into an assessment of continuous delivery.

Setup downloads and verifies the selected runtime and weights explicitly. Ordinary runs should use prepared local paths, avoid network fetches and never switch to cloud because credentials happen to exist. Capture each backend's hidden caches during integration verification. Native Windows needs a native launcher and path/process/permission tests, not a Bash-only entrypoint marketed as native support.

## Acceptance and remaining choices
Compare the same audio and equivalent model/settings on available engines; assess technical vocabulary, omissions, repetitions, silence behavior and timestamps alongside elapsed time and peak memory. Different model variants and decoding settings are separate comparisons, not evidence of backend speed alone. A Python interface is not inherently slow: faster-whisper runs computation in CTranslate2. Verify failure/cancellation, output collisions, offline execution, model download interruption and cleanup independently of model accuracy. The installation method is a uv-locked environment per engine; hardware-specific defaults for other platforms and the default model remain unresolved. Follow [existing runtime storage conventions](../runtime-files.md) and [captured provisioning gaps](../scratch/agent-hands-cli-tool-provisioning.md).

## Bounded first delivery
The capabilities are `setup-transcription` and `transcribe-media`, following the setup/use conventions and skill-authoring requirements. Keep one normalized operation contract with direct engine adapters. Do not adopt the previously reviewed application wrappers wholesale or add an MCP server, daemon, live recording, diarization, translation or summarization in this slice. Engine selection should be persisted after setup, never silently substituted during transcription. Discover hardware and available memory before choosing a model; M1 is the initial validation target, not evidence that other platforms work.

Ordinary runs must accept an explicit time range, retain its offset in output provenance, and state whether timestamps refer to the source or excerpt. Final outputs use source-relative timestamps and record the excerpt's start and end; the engine's raw recognition keeps excerpt-relative times, labeled as such. Extract the bounded audio directly from the original video; do not decode or transcribe the entire source and then trim its text. Stage and publish normalized Markdown/JSON results with optional SRT. If timestamps are missing, report the limitation rather than inventing them.

## Short validation budget
The user specifically rejected waiting for a full presentation to test development. First use a public or synthetic 10–20 second fixture for plumbing, then an authorized 30–60 second speech excerpt for actual recognition. Keep any initial inference attempt bounded to roughly two minutes of wall time; this is a proposed development budget, not a production timeout. Cancel a stalled or unexpectedly slow test and inspect acceleration/model settings rather than letting it run indefinitely. Report model download, cold startup and inference times separately. Avoid downloading multiple large models simply to compare engines. A small model is acceptable for smoke testing when labeled as such; it must not become the quality default without review.

Only after the first path works should the receiver compare a second backend on the same short excerpt and comparable model/settings. Record recognition errors, omissions, repetition, timestamps, elapsed time and measured memory where available. A short test does not establish long-recording reliability or a quality ranking. A later 2–3 minute integration test can be proposed if needed; processing the full private recording requires a separate go-ahead. Keep meaningful development updates visible during installations and tests.

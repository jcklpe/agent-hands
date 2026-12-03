---
attention: historical
status: closed
implementation: first-path
reviewed: 2026-12-03
---
# Local transcription implementation handoff
Historical record. Closed 2026-12-03. Stable slug: `local-transcription`. Current procedures live in [setup-transcription](../../setup-transcription/SKILL.md) and [transcribe-media](../../transcribe-media/SKILL.md).

[Agreed design and inspected sources](local-transcription.md). Slug: `local-transcription`. Receiving agent: the user intends to hand this work to Claude. Read repository AGENTS.md, declared policies and project workflow instructions before changing code. This is continuation of this workstream, not permission to operate on other agents' changes.

## Start here
1. Read the concept document fully. The capability-owned storage layout and JSON5 settings are settled; exact backend/version/model choices need implementation evidence.
2. Inspect current Git status. At handoff there are unrelated Microsoft Files and Word changes. Do not stage, revert, format or commit those. Recheck rather than relying on this dated inventory.
3. Follow applicable skill-authoring and setup/use procedures. Use selected, locked dependencies; do not install every backend or globally install Python ML packages.
4. Build one small end-to-end path, including explicit model preparation, offline inference, bounded excerpts, normalized output and cleanup. Prefer MLX Whisper as the first Mac candidate if its current API fits; compare whisper.cpp later. This preference is not a measured winner.
5. Use short tests and keep the user informed. Never use a full-length presentation as the default smoke test.

## Authority and boundaries
The user approved moving toward implementation and asked Codex to prepare the spike for a different agent to take over; Claude took it over on 2026-11-26. The receiving agent should proceed within the selected scope when the user invokes this handoff; do not ask again about settled layout or whether to build the capability. Existing tool approval controls still apply. No cloud service, media upload, system driver change, public push, broad standing-policy change or full-recording run is authorized here. Skill registration should follow the selected installation workflow and be reported separately from code working in its checkout.

Private input location belongs in the user's receiving prompt or private context, not in this public repository. The currently discussed input is a long local video; use a 30–60 second range. If no private input is supplied, start with a public/synthetic fixture and ask only for that missing input when needed. Never commit private audio, frames, transcripts or revealing command logs.

## Done
- [x] Inspect three upstream application wrappers, dependency declarations and relevant execution/storage paths. Exact revisions and limitations are in the concept document; no upstream code executed.
- [x] Consolidate the layout proposal and explain model files, runtime installations, editable settings and temporary runs. Remove speculative central registry and artifacts indirection.
- [x] Record JSON5 settings, per-run cleanup, adjacent output defaults and platform-specific engine preferences from discussion.

- [x] Record the November 26 storage decisions and short-test constraint; promote the pair to active-spikes and repair the index.
- [x] Inspect host architecture, RAM and acceleration; select and pin the first engine and model distribution, checking licenses and download sizes.
  - 2026-11-26: M1 Pro, 16 GB, macOS 15.5, Metal available, 19–22 GB free disk. First engine MLX Whisper 0.4.3 (MIT), locked without PyTorch and to releases at least two weeks old, about 172 MB to download. Models pinned by full revision: whisper-tiny-mlx (74 MB, smoke only) and whisper-large-v3-turbo (1.6 GB); their model cards declare no licence, and OpenAI's original weights are MIT. The user approved these downloads and the 35 KB json5 parser.
- [x] Add setup/use skills and native commands with selected installation, dependency diagnosis, local model paths, JSON5 settings and explicit model preparation. Keep native Windows versus WSL limitations clear.
  - 2026-11-26: `setup-transcription` (doctor, engine, model, configure, runs, cleanup-runs) and `transcribe-media`, run through `uv run`. The skill pages state that only macOS on Apple silicon has an engine; Linux, WSL and native Windows code paths exist but are unverified, and no Bash-only entrypoint is involved.
- [x] Implement owned engine/model/run directories and overrides. Verify hidden backend downloads/caches do not escape the selected locations.
  - 2026-11-26: owner-only `engines/`, `models/`, `runs/` and `config.json5` under the state root, with `AGENT_HANDS_STATE_DIR` and `AGENT_HANDS_TRANSCRIPTION_DIR` overrides. A before/after comparison of the user's cache folders found nothing new outside the transcription folder except uv's package cache, which setup documents.
- [x] Implement local offline inference with bounded input ranges and explicit timestamp offset semantics. Fail clearly for missing model or unavailable selected hardware rather than silently switching engines/models/cloud.
  - 2026-11-26: the range is cut from the original file with ffmpeg before recognition; outputs use source times and record the excerpt. Missing engine or model, a changed lock file or an unsupported platform each refuse with a reason; there is no fallback or cloud path.
- [x] Produce normalized timestamped JSON/Markdown, optional SRT, provenance and honest partial-coverage reporting. Default beside source, with explicit override and collision refusal.
  - 2026-11-26: Markdown, JSON with provenance, timings, memory, limitations and raw excerpt-relative recognition, and optional SRT. Defaults beside the source, `--out-dir` overrides, and existing files are refused unless `--replace`.
- [x] Implement progress, cancellation, private temporary files and inactive-run cleanup. Preserve source media and final outputs; handle failed multi-file publication honestly.
  - 2026-11-26: progress goes to standard error; Ctrl-C or SIGTERM stops the engine, removes the run and exits 130. Run folders are owner-only and locked by the OS for their life; cleanup previews and removes only folders whose lock it can take. Publication reports which files were written if one fails.
- [x] Test orchestration using synthetic data: unavailable models, collisions, partial writes, interrupted download, cancellation, live-run cleanup refusal and offline behavior.
  - 2026-11-26: 13 offline tests with a stand-in engine, synthetic sine audio and a local HTTP server, all passing. The interrupted-download test found that a cut-off response was treated as complete and then discarded; it is now kept and reported as resumable.
- [x] Run 10–20 second smoke fixture, then 30–60 second authorized excerpt with a short inference timeout. Record download/startup/inference costs separately; inspect recognition rather than treating a zero exit as quality proof.
  - 2026-11-26: a 13-second `say` clip with the tiny model took 4.5 seconds end to end and kept every sentence, with small slips. A 45-second excerpt of the user's supplied presentation with large-v3-turbo took 6.9 seconds: 0.9 s model load, 3.9 s recognition, 2.5 GB peak GPU memory; download times were 9 s and 164 s. The recognition read coherently with no repetition; its accuracy against the audio needs the user's review.
- [x] Update runtime inventory, capability discovery/setup docs and installation links through their owning procedures. Avoid unrelated migrations or full model-manager framework.
  - 2026-11-26: README rows, a runtime storage row and an optional `link-skills.py` entrypoint for both skills. The links were previewed only; installing them is the user's choice.
- [x] Report validated platforms, chosen configuration, transcript path, remaining limits and user QA needed. Do not claim Windows/Linux support from Mac tests.
  - 2026-11-26: reported to the user in the conversation: validated only on this M1 Pro, settings still name the tiny smoke-test model, the excerpt transcript is private and awaits review, and the second engine is not compared.
- [x] Compare a second backend only after the first works, with equivalent input/model/settings where possible. Label unmatched configurations rather than claiming an apples-to-apples speed result.
  - 2026-11-26: whisper.cpp 1.9.5 built with Metal and run on the same 45-second excerpt with the equivalent turbo model and settings. Warm runs matched MLX at about 2.1 s of recognition; whisper.cpp's first run spent about 16 s on macOS shader compilation. The transcripts differed in one word and the final phrase at the cut. Install size was 17 MB against 452 MB. Details are in the concept document's engine comparison.
- [x] Unplanned: work around this Mac's incomplete Command Line Tools C++ headers.
  - 2026-11-26: the first whisper.cpp build failed on `#include <array>`. The Command Line Tools' header folder held 11 entries; the SDK's held 183. Setup probes the compiler and, only when the probe fails and the SDK headers work, builds with `-nostdinc++ -isystem <SDK>/usr/include/c++/v1`.
- [x] Unplanned: keep existing engine installs valid when engine definitions gained pinned source files.
  - 2026-11-26: fingerprinting the lock file together with `source.json` changed MLX Whisper's fingerprint and marked it out of date. Engines without pinned source keep the plain lock-file hash.
- [x] Listen to 10:24–10:30 and 10:41–10:45 of the excerpt to settle the two places the engines disagree, then choose the default engine with large-v3-turbo. Settings still name the tiny model from the smoke test.
  - 2026-11-26: the user chose whisper.cpp with large-v3-turbo as the default, as recommended; they did not report listening to the two passages, so which engine heard them correctly is unknown. Settings now name that engine and model.
- [x] Unplanned: the Command Line Tools reinstall.
  - 2026-11-26: the user removed and reinstalled the Command Line Tools after the agent pointed out their incomplete headers, which left git and compilers missing until the reinstall finished. Version 16.4 now compiles C++ without the fallback, and whisper.cpp still runs.

## Implementation tasks
None open.

## Later, outside first delivery
Full private recording transcription; diarization; live recording; cloud backends; MCP exposure; broader hardware benchmarks. These are not prerequisites to a useful first tool.

## Setup review
- [x] Review the setup commands' previews and messages.
  - 2026-12-03: agents run these commands, not the user, so an agent did the review. `doctor` and previews of `engine`, `configure`, `runs` and `cleanup-runs` each returned structured JSON with a clear status and changed nothing; an unknown engine was refused with the supported list. No changes were needed.

## Deferred
Linux, WSL and native Windows engines, including the faster-whisper/CTranslate2 candidate for NVIDIA or CPU, are deferred while the user works only on macOS. The skill pages already state that only macOS on Apple silicon has an engine. If that work is needed, it starts as a new spike; none is open.

## Current state
The first setup → transcription → cleanup path works on an M1 Pro with MLX Whisper 0.4.3 and with whisper.cpp 1.9.5. Both models are prepared locally; no transcript or audio is in the repository. whisper.cpp 1.9.5 is built, compared on the same excerpt, and is the default with large-v3-turbo. The setup review is done and other platforms are deferred.

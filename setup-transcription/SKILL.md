---
name: setup-transcription
description: "Set up local, offline speech transcription: check the computer, install a locked recognition engine, download a pinned model, choose settings, and clean up leftover runs. Owns the runtime used by transcribe-media."
---
# Setup Transcription
Prepare speech recognition that runs on this computer with no account or cloud service. This skill owns the engine environments, downloaded models, settings and temporary run folders that [transcribe-media](../transcribe-media/SKILL.md) uses. It wraps upstream inference engines; it does not implement speech recognition itself.

## Requirements and engines
Python 3.11+, uv, and `ffmpeg`/`ffprobe` on the PATH. uv can supply Python; it does not install ffmpeg. Building whisper.cpp also needs a C++ compiler. When the Command Line Tools' own C++ header folder is incomplete, which breaks every C++ build, setup detects it and compiles against the macOS SDK's copy instead; reinstalling the Command Line Tools is the lasting fix.

| Engine | Platforms | Notes |
| --- | --- | --- |
| `mlx-whisper-0.4.3` | macOS on Apple silicon | Apple's MLX Whisper on the GPU through Metal. Locked in `engines/mlx-whisper/uv.lock`, resolved only from releases at least two weeks old, without PyTorch, which MLX Whisper declares but does not import when transcribing. |
| `whisper-cpp-1.9.5` | macOS on Apple silicon | whisper.cpp's `whisper-cli`, compiled here with Metal from the source archive pinned by hash in `engines/whisper-cpp/source.json`. A locked cmake is installed for the build and removed afterwards; Apple's Command Line Tools supply the compiler. |

No engine is built yet for Linux, WSL or native Windows; `doctor` reports that rather than offering a substitute.

## Storage
Everything lives under one owner-only folder: `~/.agent-hands/transcription/` by default, `transcription/` beneath `AGENT_HANDS_STATE_DIR` when that is set, or exactly `AGENT_HANDS_TRANSCRIPTION_DIR` to use another disk.

```text
transcription/
  config.json5                     settings a person can edit
  engines/<engine>-<version>/      the locked environment and engine.json
  models/<owner>--<name>@<rev>/    weights, config and model.json with hashes
  runs/<run-id>/                   one run's extracted audio and staged output
```

Two caches live outside this folder: uv's package cache, which `doctor` shows, and macOS's shared cache of compiled GPU shaders, which macOS manages for every app. The shader cache is why a first run after installing an engine is slower than later ones. Runs force Hugging Face offline mode and point every cache the engine might use into the run folder. Environments are recreated per machine, not synced between computers.

## Commands
Run from the checkout root. Every change previews first and needs `--execute`.

```sh
uv run --project setup-transcription --locked python setup-transcription/scripts/transcription.py doctor
uv run --project setup-transcription --locked python setup-transcription/scripts/transcription.py engine mlx-whisper
uv run --project setup-transcription --locked python setup-transcription/scripts/transcription.py model mlx-community/whisper-large-v3-turbo --revision main
uv run --project setup-transcription --locked python setup-transcription/scripts/transcription.py configure --engine whisper-cpp-1.9.5 --model ggerganov--whisper.cpp--ggml-large-v3-turbo@5359861c739e --language en
```

- `doctor` reports the chip, memory, free disk, tools, engines, models, settings and runs.
- `engine NAME` lists the locked packages and the approximate download size, plus the pinned source and build flags for a compiled engine. `--execute` creates the environment or compiles the program, starts the engine once, and only then marks it installed.
- `model REPO --revision REV` resolves the revision and shows the files, sizes, hashes and the licence the model card declares. Repositories holding several whisper.cpp models need `--file ggml-NAME.bin`. `--execute` needs the full revision from the preview. Files download into a `.partial` folder, resume after an interruption, and must match their published hashes before the model is marked prepared.
- `configure` shows the complete new settings file, which replaces any comments added by hand. Write it with `--execute --expect CURRENT_SHA256` from the preview, or `--expect none` when no file existed.
- `runs` lists run folders. `cleanup-runs` previews removable ones; `cleanup-runs --run ID --execute` removes named ones.

Downloads need the user's approval. Show the preview's source, size and free space before running `--execute` for an engine or model.

## Models
These have been prepared and run. The user chose whisper.cpp with large-v3-turbo as the default on 2026-11-26: on one compared excerpt both engines were equally fast once warm and nearly identical in wording, and whisper.cpp needs 17 MB without Python and builds beyond macOS.

| Model | Size | Use |
| --- | --- | --- |
| `mlx-community/whisper-tiny-mlx` at `6caf9c55601c` | 74 MB | Checks that the pipeline works. Too rough to read as a real transcript. |
| `ggerganov/whisper.cpp`, file `ggml-large-v3-turbo.bin`, at `5359861c739e` | 1.6 GB | The default, with whisper.cpp. MIT. |
| `mlx-community/whisper-large-v3-turbo` at `a4aaeec0636e` | 1.6 GB | The same model at the same precision for MLX Whisper. |

The MLX conversions declare no licence on their model cards; OpenAI released the original Whisper weights under MIT. `model.json` records what the card says.

## Settings
`config.json5` names one prepared engine and model, an optional device (`gpu` or `cpu`), a language code or `null` to detect, and decoding options: `temperature`, `condition_on_previous_text`, `no_speech_threshold`, `compression_ratio_threshold`, `logprob_threshold`, `hallucination_silence_threshold` and `initial_prompt`. Unknown keys are refused. A run never switches engine or model, downloads anything, or falls back to a cloud service because credentials happen to exist.

## Leftover runs
A run holds an operating-system lock on its folder for its whole life and removes the folder when it succeeds, fails in a handled way, or is cancelled. A crash can leave the folder behind, including extracted audio from the recording. Only folders whose lock no process holds are offered for cleanup; age and process IDs are not used. Removing them deletes private audio, so ask the user first. Source recordings and published transcripts are never inside `runs/`.

## Evidence and limits
On 2026-11-26, on an M1 Pro with 16 GB and macOS 15.5: MLX Whisper installed in 32 seconds (452 MB on disk) and whisper.cpp built in 30 seconds (17 MB, with the SDK header fallback). The tiny model downloaded in 9 seconds and the two turbo models in 164 and 196 seconds. Offline tests in `tests/` use a stand-in engine, synthetic audio and a local download server. They cover settings, refusals, timeouts, cancellation, partial publication, offline environment, resumed downloads and run cleanup:

```sh
uv run --project setup-transcription --locked python -m unittest discover -s setup-transcription/tests
```

Linux, WSL and native Windows are untested. The Windows file lock and paths are written but have never run.

## Optional global discovery
Ask whether this selected capability should be available globally and which supported local clients (Codex, Claude Code, or both) should receive it. Preserve an already stated choice; do not re-ask for granted installation scope. Read the [shared link procedure](../setup-agent-hands/references/global-skill-links.md), inspect existing destinations, and use this owner's entrypoint from the checkout root:
```sh
python3 setup-transcription/scripts/link-skills.py --client codex
```
This previews only; add `--execute` for the authorized selection. It links this skill and transcribe-media. Correct links are unchanged and conflicting user files or links are preserved. Verify filesystem targets and fresh client discovery separately.

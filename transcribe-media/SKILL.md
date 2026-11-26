---
name: transcribe-media
description: "Transcribe a chosen time range, or the whole, of a local audio or video file on this computer, offline, into timestamped Markdown, JSON and optional subtitles. Use for recordings of talks, meetings or classes once setup-transcription has prepared an engine and model."
---
# Transcribe Media
Turn speech in a local recording into text with the engine and model that [setup-transcription](../setup-transcription/SKILL.md) prepared. Nothing is uploaded, and the recording is never changed. Deciding where a transcript is filed, and what it means, belongs to the caller.

## Run
From the checkout root:

```sh
uv run --project setup-transcription --locked python transcribe-media/scripts/transcribe.py RECORDING --start 10:00 --duration 45
```

- Choose a range with `--start` plus `--end` or `--duration`, as seconds or `[hh:]mm:ss`, or pass `--whole`. One of them is required. The range is cut from the original file before recognition, so a short excerpt of a long video stays quick.
- `--out-dir DIR` writes to an existing directory instead of beside the recording. `--srt` adds subtitles. `--replace` overwrites existing transcript files; otherwise they are refused before any work starts.
- `--engine ID` and `--model NAME` use another installed engine or prepared model for this run only; the model must be in that engine's format. `--timeout SECONDS` stops the engine if it runs too long.

Transcribe a long private recording in full only when the user asked for the whole thing. For trying settings or models, use a 30–60 second excerpt.

## Output
Beside `talk.mp4`, a run writes `talk.transcript.md`, `talk.transcript.json` and, with `--srt`, `talk.transcript.srt`. All timestamps are times in the source recording, even for an excerpt, so they line up with the original.

- The Markdown lists coverage, engine, model revision, language and creation time, then one timestamped line per segment.
- The JSON adds the range, settings, timings, peak memory, limitations, and the engine's unedited recognition with times relative to the excerpt.
- Segments without timestamps are marked `[no timestamp]` and left out of subtitles; times are never invented.

The transcript is unedited machine recognition. Speakers are not identified, and nothing is translated or summarized. Read it for errors before quoting it, and do not treat it as a judgment of how well someone spoke.

## Results and exit codes
The command prints JSON. `transcribed` (exit 0) lists the published files, segment count, timings and memory. A refusal (exit 2) names its reason, for example `range_required`, `output_exists`, `model_not_prepared`, `engine_not_installed`, `engine_failed` or `engine_timeout`; none of these writes a transcript. `partially_published` or `not_published` (exit 3) says which files were written and which were not. `cancelled` (exit 130) means Ctrl-C or a termination signal stopped the run before anything was published.

## Evidence and limits
On 2026-11-26, on an M1 Pro with 16 GB, a 13-second synthetic clip took 4.5 seconds with the tiny model. A 45-second excerpt of a real talk took 6.9 seconds with large-v3-turbo: 0.9 seconds to load the model, 3.9 seconds of recognition, and 2.5 GB peak GPU memory. Once warm, the same excerpt took 3.7 seconds with MLX Whisper and 3.0–3.3 seconds with whisper.cpp, both about 2.1 seconds of recognition, and the two transcripts differed by one word and a final phrase at the cut. whisper.cpp's very first run took 20 seconds while macOS compiled its GPU shaders. Loading after a restart was not measured, and one short excerpt establishes neither long-recording behaviour nor a quality ranking.

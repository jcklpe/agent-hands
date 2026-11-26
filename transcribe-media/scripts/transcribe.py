"""Transcribe a chosen range of a local recording offline with the prepared engine and model."""
import argparse
import json
from pathlib import Path
import signal
import sys
import time

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "setup-transcription" / "scripts"))
import transcription_core as core
from transcription_core import Refusal

SCHEMA = 1


class Cancelled(BaseException):
    pass


def on_signal(signum, _frame):
    raise Cancelled(signum)


def destinations(source, out_dir, srt):
    directory = Path(out_dir).expanduser().resolve() if out_dir else source.parent
    if not directory.is_dir():
        raise Refusal("missing_output_directory", "The output directory must already exist.", directory=str(directory))
    names = ["transcript.json", "transcript.md"] + (["transcript.srt"] if srt else [])
    return [(name, directory / f"{source.stem}.{name}") for name in names]


def transcribe(args):
    source = Path(args.source).expanduser().resolve()
    if not source.is_file():
        raise Refusal("missing_source", "The recording does not exist.", source=str(source))
    if args.whole and (args.start or args.end or args.duration):
        raise Refusal("conflicting_range", "Use either --whole or a range, not both.")
    if not args.whole and args.start is None:
        raise Refusal("range_required", "Choose a range with --start and --end or --duration, or pass --whole for the entire recording.")
    settings = core.load_settings()
    if args.engine:
        settings["engine"] = args.engine
    if args.model:
        settings["model"] = args.model
    name, spec, _directory, python, engine_manifest = core.installed_engine(settings["engine"])
    model_path, model_manifest = core.prepared_model(settings["model"], spec)
    duration = core.probe(source)
    start = 0.0 if args.whole else core.seconds(args.start)
    if args.whole:
        end = duration
    elif args.duration is not None:
        end = start + core.seconds(args.duration)
    elif args.end is not None:
        end = core.seconds(args.end)
    else:
        raise Refusal("range_required", "Give --end or --duration with --start.")
    if not 0 <= start < end:
        raise Refusal("invalid_range", "The range must start before it ends.")
    if start >= duration:
        raise Refusal("invalid_range", "The range starts after the recording ends.", duration=round(duration, 3))
    limitations = []
    if end > duration:
        limitations.append(f"The requested end was after the recording, so coverage stops at {core.clock(duration)}.")
        end = duration
    outputs = destinations(source, args.out_dir, args.srt)
    taken = [str(path) for _, path in outputs if path.exists()]
    if taken and not args.replace:
        raise Refusal("output_exists", "Transcript files already exist; pass --replace to overwrite them.", existing=taken)

    previous = {s: signal.signal(s, on_signal) for s in (signal.SIGINT, signal.SIGTERM)}
    run = core.Run("transcribe")
    timing = {}
    try:
        run.save(state="extracting", range=[start, end])
        core.progress(f"Extracting {end - start:.1f} s of audio from {core.clock(start)}")
        began = time.monotonic()
        audio = run.dir / "audio.wav"
        core.extract_audio(source, start, end, audio)
        timing["extract_s"] = round(time.monotonic() - began, 2)
        run.save(state="transcribing")
        core.progress(f"Running {settings['engine']} with {settings['model']}")
        options = {**(settings.get("decoding") or {}), "device": settings.get("device"), "language": settings.get("language")}
        began = time.monotonic()
        recognition = core.run_engine(python, name, audio, model_path, options, args.timeout, run.dir)
        timing["engine_wall_s"] = round(time.monotonic() - began, 2)
        timing.update({"engine_" + k: v for k, v in (recognition.get("timing") or {}).items()})
        segments, missing = core.normalize(recognition, start, end)
        if missing:
            limitations.append(f"{missing} segments came back without timestamps and are marked as such.")
        if not segments:
            limitations.append("The engine recognized no speech in this range.")
        meta = {
            "schema": SCHEMA,
            "created": core.now(),
            "source": {"name": source.name, "bytes": source.stat().st_size, "duration": round(duration, 3)},
            "range": {"start": round(start, 3), "end": round(end, 3), "whole_source": start == 0 and end >= duration, "timestamps": "source"},
            "engine": {"id": settings["engine"], "lock_sha256": engine_manifest["lock_sha256"], "device": recognition.get("device"), "check": engine_manifest.get("check")},
            "model": {"name": settings["model"], "repo": model_manifest["repo"], "revision": model_manifest["revision"], "format": model_manifest["format"], "files": [{k: f[k] for k in ("name", "size", "verified_sha256")} for f in model_manifest["files"]]},
            "settings": {"language": settings.get("language"), "device": settings.get("device"), "decoding": settings.get("decoding") or {}},
            "detected_language": recognition.get("language"),
            "timing": timing,
            "memory": recognition.get("memory"),
            "limitations": limitations,
            "coverage": {"processed": [round(start, 3), round(end, 3)], "complete": True},
        }
        document = {**meta, "segments": segments, "recognition": {"text": recognition.get("text", ""), "segments": recognition["segments"], "timestamps": "excerpt"}}
        staged = run.dir / "out"
        core.private_dir(staged)
        (staged / "transcript.json").write_text(json.dumps(document, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        (staged / "transcript.md").write_text(core.render_markdown(meta, segments), encoding="utf-8")
        if args.srt:
            (staged / "transcript.srt").write_text(core.render_srt(segments), encoding="utf-8")
        run.save(state="publishing")
        published, failed = core.publish(staged, outputs, args.replace)
        result = {"run": run.id, "published": published, "range": meta["range"], "segments": len(segments), "timing": timing, "memory": meta["memory"], "limitations": limitations}
        if failed:
            run.remove()
            return core.emit({"status": "partially_published" if published else "not_published", "failed": failed, **result}, 3)
        run.remove()
        return core.emit({"status": "transcribed", **result})
    except Cancelled:
        run.remove()
        return core.emit({"status": "cancelled", "detail": "Stopped before publishing. Nothing was written beside the recording, and the run's temporary files were removed."}, 130)
    except Refusal:
        run.remove()
        raise
    finally:
        for s, handler in previous.items():
            signal.signal(s, handler)


def main():
    parser = argparse.ArgumentParser(prog="transcribe.py", description=__doc__)
    parser.add_argument("source", help="A local audio or video file.")
    parser.add_argument("--start", help="Range start, as seconds or [hh:]mm:ss.")
    parser.add_argument("--end", help="Range end in source time.")
    parser.add_argument("--duration", help="Range length, instead of --end.")
    parser.add_argument("--whole", action="store_true", help="Transcribe the entire recording.")
    parser.add_argument("--out-dir", help="Existing directory for the transcript files; defaults to the recording's directory.")
    parser.add_argument("--srt", action="store_true", help="Also write subtitles.")
    parser.add_argument("--replace", action="store_true", help="Overwrite existing transcript files.")
    parser.add_argument("--engine", help="A different installed engine for this run only; pair it with a model in that engine's format.")
    parser.add_argument("--model", help="A different prepared model for this run only.")
    parser.add_argument("--timeout", type=float, help="Stop the engine after this many seconds.")
    args = parser.parse_args()
    return core.run_cli(lambda: transcribe(args))


if __name__ == "__main__":
    raise SystemExit(main())

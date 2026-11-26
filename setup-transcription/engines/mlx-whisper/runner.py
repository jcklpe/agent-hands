"""MLX Whisper adapter: runs inside its locked environment and writes normalized recognition JSON."""
import argparse
import json
import os
from pathlib import Path
import resource
import sys
import time
import wave

started = time.monotonic()


def peak_rss_mb():
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return round(peak / 1e6 if sys.platform == "darwin" else peak / 1e3, 1)


def check():
    import importlib.metadata as metadata
    import mlx.core as mx
    import mlx_whisper  # noqa: F401
    print(json.dumps({"mlx_whisper": metadata.version("mlx-whisper"), "mlx": metadata.version("mlx"), "python": sys.version.split()[0], "metal": bool(mx.metal.is_available()), "default_device": str(mx.default_device())}))


def read_wav(path):
    import numpy as np
    with wave.open(str(path), "rb") as stream:
        if stream.getnchannels() != 1 or stream.getsampwidth() != 2 or stream.getframerate() != 16000:
            raise SystemExit("Expected 16 kHz mono 16-bit audio.")
        frames = stream.readframes(stream.getnframes())
    return np.frombuffer(frames, dtype=np.int16).astype(np.float32) / 32768.0


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--engine-dir")
    parser.add_argument("--audio")
    parser.add_argument("--model")
    parser.add_argument("--out")
    parser.add_argument("--options", default="{}")
    args = parser.parse_args()
    if args.check:
        return check()
    options = json.loads(args.options)
    model = Path(args.model)
    if not (model / "config.json").is_file():
        raise SystemExit("The prepared model directory is missing.")
    import mlx.core as mx
    from mlx_whisper.transcribe import ModelHolder, transcribe
    imported = time.monotonic()
    device = options.pop("device", None)
    if device:
        mx.set_default_device(mx.gpu if device == "gpu" else mx.cpu)
    audio = read_wav(args.audio)
    dtype = mx.float16 if options.get("fp16", True) else mx.float32
    # Load once here so loading and inference are timed separately; transcribe reuses this cached model.
    ModelHolder.get_model(str(model), dtype)
    loaded = time.monotonic()
    print(f"model loaded in {loaded - imported:.1f} s; transcribing {len(audio) / 16000:.1f} s of audio", file=sys.stderr, flush=True)
    language = options.pop("language", None)
    decode = {"language": language} if language else {}
    if isinstance(options.get("temperature"), list):
        options["temperature"] = tuple(options["temperature"])
    result = transcribe(audio, path_or_hf_repo=str(model), verbose=None, **options, **decode)
    finished = time.monotonic()
    keys = ("start", "end", "text", "avg_logprob", "no_speech_prob", "compression_ratio", "temperature")
    tidy = lambda v: round(v, 4) if isinstance(v, float) else v
    segments = [{k: tidy(segment.get(k)) for k in keys} for segment in result.get("segments", [])]
    peak = getattr(mx, "get_peak_memory", None) or mx.metal.get_peak_memory
    output = {
        "engine": "mlx-whisper",
        "language": result.get("language"),
        "text": result.get("text", ""),
        "segments": segments,
        "device": str(mx.default_device()),
        "timing": {"import_s": round(imported - started, 2), "load_s": round(loaded - imported, 2), "inference_s": round(finished - loaded, 2)},
        "memory": {"peak_rss_mb": peak_rss_mb(), "peak_mlx_mb": round(peak() / 1e6, 1)},
    }
    temp = Path(args.out).with_suffix(".tmp")
    temp.write_text(json.dumps(output, ensure_ascii=False), encoding="utf-8")
    os.replace(temp, args.out)


if __name__ == "__main__":
    main()

"""whisper.cpp adapter: runs the built whisper-cli on prepared audio and writes normalized recognition JSON."""
import argparse
import json
import os
from pathlib import Path
import re
import resource
import subprocess
import sys
import time

UNSUPPORTED = {"compression_ratio_threshold", "hallucination_silence_threshold"}


def binary(engine_dir):
    path = Path(engine_dir) / "bin" / ("whisper-cli.exe" if os.name == "nt" else "whisper-cli")
    if not path.is_file():
        raise SystemExit("The built whisper-cli is missing from the engine directory.")
    return path


def flags(options):
    """Translate the shared settings into whisper-cli flags, refusing anything without an equivalent."""
    unknown = sorted(k for k in options if k in UNSUPPORTED and options[k] is not None)
    if unknown:
        raise SystemExit("whisper.cpp has no equivalent for: " + ", ".join(unknown))
    args = ["-l", options.get("language") or "auto", "-bs", "1"]
    temperature = options.get("temperature")
    if isinstance(temperature, list):
        steps = {round(b - a, 6) for a, b in zip(temperature, temperature[1:])}
        if len(steps) > 1:
            raise SystemExit("whisper.cpp needs evenly spaced fallback temperatures.")
        args += ["-tp", str(temperature[0])] + (["-tpi", str(steps.pop())] if steps else ["-nf"])
    elif temperature is not None:
        args += ["-tp", str(temperature), "-nf"]
    if options.get("condition_on_previous_text") is False:
        args += ["-mc", "0"]
    for key, flag in (("no_speech_threshold", "-nth"), ("logprob_threshold", "-lpt")):
        if options.get(key) is not None:
            args += [flag, str(options[key])]
    if options.get("initial_prompt"):
        args += ["--prompt", options["initial_prompt"]]
    if options.get("device") == "cpu":
        args += ["-ng"]
    return args


def timings(log):
    found = {}
    for name in ("load", "total"):
        match = re.search(rf"{name} time =\s*([\d.]+) ms", log)
        if match:
            found[name] = float(match.group(1)) / 1000
    return found


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--engine-dir", required=True)
    parser.add_argument("--audio")
    parser.add_argument("--model")
    parser.add_argument("--out")
    parser.add_argument("--options", default="{}")
    args = parser.parse_args()
    cli = binary(args.engine_dir)
    if args.check:
        result = subprocess.run([str(cli), "--help"], capture_output=True, text=True, timeout=60)
        if result.returncode:
            raise SystemExit("whisper-cli did not start.")
        print(json.dumps({"whisper_cli": str(cli.name), "help_ok": True}))
        return
    model = Path(args.model)
    weights = sorted(model.glob("ggml-*.bin"))
    if len(weights) != 1:
        raise SystemExit("The prepared model directory needs exactly one ggml weights file.")
    options = json.loads(args.options)
    prefix = Path(args.out).with_name("whisper-cli")
    command = [str(cli), "-m", str(weights[0]), "-f", args.audio, "-oj", "-of", str(prefix), *flags(options)]
    print("running whisper-cli", file=sys.stderr, flush=True)
    began = time.monotonic()
    result = subprocess.run(command, capture_output=True, text=True)
    wall = time.monotonic() - began
    if result.returncode:
        for line in result.stderr.strip().splitlines()[-3:]:
            print(line, file=sys.stderr)
        raise SystemExit("whisper-cli failed.")
    produced = prefix.with_suffix(".json")
    data = json.loads(produced.read_text(encoding="utf-8", errors="replace"))
    produced.unlink()
    segments = []
    for item in data.get("transcription", []):
        offsets = item.get("offsets") or {}
        start, end = offsets.get("from"), offsets.get("to")
        segments.append({"start": start / 1000 if isinstance(start, (int, float)) else None, "end": end / 1000 if isinstance(end, (int, float)) else None, "text": item.get("text", "")})
    found = timings(result.stderr)
    load = found.get("load")
    total = found.get("total")
    metal = "ggml_metal" in result.stderr or "MTL" in result.stderr
    peak = resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss
    output = {
        "engine": "whisper-cpp",
        "language": (data.get("result") or {}).get("language"),
        "text": "".join(s["text"] for s in segments),
        "segments": segments,
        "device": "cpu" if options.get("device") == "cpu" else ("metal" if metal else "unknown"),
        "timing": {"import_s": 0.0, "load_s": round(load, 2) if load is not None else None, "inference_s": round(total - load, 2) if load is not None and total is not None else round(wall, 2), "process_s": round(wall, 2)},
        "memory": {"peak_rss_mb": round(peak / 1e6 if sys.platform == "darwin" else peak / 1e3, 1), "peak_mlx_mb": None},
        "flags": command[7:],
    }
    temp = Path(args.out).with_suffix(".tmp")
    temp.write_text(json.dumps(output, ensure_ascii=False), encoding="utf-8")
    os.replace(temp, args.out)


if __name__ == "__main__":
    main()

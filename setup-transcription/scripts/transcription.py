"""Set up local transcription: diagnose the host, install a locked engine, prepare a model, choose settings and clean up runs."""
import argparse
import contextlib
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import transcription_core as core
from transcription_core import Refusal


def doctor(_args):
    base = core.root()
    engines = []
    for name, spec in core.ENGINES.items():
        engine_id = f"{name}-{spec['version']}"
        entry = {"id": engine_id, "supported_here": core.supported_here(spec)}
        try:
            entry["installed"] = core.installed_engine(engine_id)[4].get("installed_at")
        except Refusal as error:
            entry["installed"] = False
            entry["detail"] = error.detail
        engines.append(entry)
    models = []
    if (base / "models").is_dir():
        for item in sorted((base / "models").iterdir()):
            manifest = core.read_json(item / "model.json") or {}
            models.append({"name": item.name, "prepared": bool(manifest.get("complete")), "format": manifest.get("format"), "bytes": manifest.get("bytes")})
    try:
        settings = {"valid": True, **core.load_settings()}
    except Refusal as error:
        settings = {"valid": False, "status": error.code, "detail": error.detail}
    uv_cache = None
    if shutil.which("uv"):
        uv_cache = subprocess.run(["uv", "cache", "dir"], capture_output=True, text=True).stdout.strip() or None
    return core.emit({
        "status": "diagnosed",
        "host": core.host(),
        "root": str(base),
        "free_gb": core.free_gb(base),
        "tools": {name: core.tool_version(name) for name in ("ffmpeg", "ffprobe", "uv")},
        "engines": engines,
        "models": models,
        "settings": settings,
        "runs": core.list_runs(),
        "outside_caches": {"uv_package_cache": uv_cache, "note": "uv keeps downloaded packages in its own cache; engines and models are stored only under root."},
    })


def engine(args):
    if args.name not in core.ENGINES:
        raise Refusal("unknown_engine", "Not a supported engine.", supported=list(core.ENGINES))
    spec = core.ENGINES[args.name]
    engine_id = f"{args.name}-{spec['version']}"
    if not core.supported_here(spec):
        raise Refusal("engine_unsupported_here", f"{args.name} runs only on " + ", ".join(f"{s} {m}" for s, m in spec["platforms"]) + ".", host=core.host())
    if not shutil.which("uv"):
        raise Refusal("missing_uv", "uv is required to create the engine's locked environment.")
    directory = core.engine_dir(engine_id)
    lock = core.lock_digest(args.name)
    existing = core.read_json(directory / "engine.json")
    packages, size = core.locked_packages(args.name)
    plan = {"engine": engine_id, "directory": str(directory), "lock_sha256": lock, "packages": packages, "approximate_download_mb": round(size / 1e6), "source": "PyPI through uv, exactly as locked", "free_gb": core.free_gb(directory)}
    source = core.read_json(core.engine_source(args.name) / "source.json")
    if source:
        plan.update(source="pinned source archive, compiled here; the packages above are build tools, removed after the build", archive={k: source[k] for k in ("archive", "tag", "commit", "sha256", "license")}, build_flags=source["cmake"])
    if existing and existing.get("complete") and existing.get("lock_sha256") == lock:
        return core.emit({"status": "unchanged", **plan, "installed_at": existing.get("installed_at")})
    if not args.execute:
        return core.emit({"status": "preview", **plan, "execute": f"transcription.py engine {args.name} --execute"})
    core.private_dir(directory)
    with contextlib.suppress(FileNotFoundError):
        (directory / "engine.json").unlink()
    extra = {}
    if spec["kind"] == "native":
        extra["build_flags"] = build_native(args.name, directory, source)
        python = Path(sys.executable)
    else:
        core.progress(f"Installing {engine_id} from its lock file (about {plan['approximate_download_mb']} MB to download)")
        uv_sync(args.name, directory / "venv")
        python = core.engine_python(directory)
    runner = core.engine_source(args.name) / "runner.py"
    check = subprocess.run([str(python), "-I", str(runner), "--engine-dir", str(directory), "--check"], env=core.clean_env(), capture_output=True, text=True, timeout=300)
    verified = core.parse_json(check.stdout) if check.returncode == 0 else None
    if not verified:
        raise Refusal("engine_check_failed", "The engine was set up but did not start.", engine_messages=check.stderr.strip().splitlines()[-3:])
    manifest = {"engine": engine_id, "lock_sha256": lock, "installed_at": core.now(), "complete": True, "check": verified, **extra}
    core.write_atomic(directory / "engine.json", json.dumps(manifest, indent=2) + "\n")
    return core.emit({"status": "installed", **plan, "check": verified})


def uv_sync(name, environment):
    env = core.clean_env({"UV_PROJECT_ENVIRONMENT": str(environment)})
    if "UV_CACHE_DIR" in os.environ:
        env["UV_CACHE_DIR"] = os.environ["UV_CACHE_DIR"]
    result = subprocess.run(["uv", "sync", "--locked", "--project", str(core.engine_source(name))], env=env, stderr=sys.stderr, stdout=sys.stderr)
    if result.returncode:
        raise Refusal("engine_install_failed", "uv could not create the locked environment. Nothing was marked installed; running this again retries.")


def cxx_header_fallback(build):
    """Use the macOS SDK's C++ headers when the Command Line Tools' own copy is incomplete, which breaks every C++ build."""
    if sys.platform != "darwin":
        return []
    probe = build / "probe.cpp"
    probe.write_text("#include <array>\nint main() { return 0; }\n")
    compiler = shutil.which("c++") or "c++"
    if subprocess.run([compiler, "-fsyntax-only", str(probe)], capture_output=True).returncode == 0:
        return []
    sdk = subprocess.run(["xcrun", "--show-sdk-path"], capture_output=True, text=True).stdout.strip()
    headers = Path(sdk) / "usr/include/c++/v1"
    fallback = ["-nostdinc++", "-isystem", str(headers)]
    if not sdk or subprocess.run([compiler, *fallback, "-fsyntax-only", str(probe)], capture_output=True).returncode:
        raise Refusal("compiler_broken", "The C++ compiler cannot find its standard headers, even in the macOS SDK. Reinstalling the Xcode Command Line Tools usually fixes this.")
    core.progress("The Command Line Tools' C++ headers are incomplete; building with the macOS SDK's copy instead")
    return ["-DCMAKE_CXX_FLAGS=" + " ".join(fallback)]


def build_native(name, directory, source):
    """Download the pinned archive, check its hash, compile the one program needed and remove the build tree and tools."""
    archive = directory / "source.tar.gz"
    if archive.exists() and core.sha256_file(archive) != source["sha256"]:
        archive.unlink()
    if not archive.exists():
        core.progress(f"Downloading {source['archive']}")
        core.download(source["archive"], archive, None, core.progress)
    if archive.stat().st_size > source["max_bytes"] or core.sha256_file(archive) != source["sha256"]:
        archive.unlink()
        raise Refusal("source_mismatch", "The source archive is not the pinned one; it was removed.")
    tools, build = directory / "build-tools", directory / "build"
    shutil.rmtree(build, ignore_errors=True)
    core.private_dir(build)
    core.progress("Installing the locked build tools")
    uv_sync(name, tools)
    import tarfile
    with tarfile.open(archive) as bundle:
        bundle.extractall(build, filter="data")
    roots = [p for p in build.iterdir() if p.is_dir()]
    if len(roots) != 1:
        raise Refusal("source_mismatch", "The source archive did not contain one project folder.")
    cmake = tools / ("Scripts/cmake.exe" if os.name == "nt" else "bin/cmake")
    env = core.clean_env()
    flags = list(source["cmake"]) + cxx_header_fallback(build)
    core.progress("Configuring the build")
    steps = [[str(cmake), "-S", str(roots[0]), "-B", str(build / "out"), *flags], [str(cmake), "--build", str(build / "out"), "--target", source["target"], "--config", "Release", "-j", str(os.cpu_count() or 4)]]
    for step in steps:
        result = subprocess.run(step, env=env, capture_output=True, text=True)
        if result.returncode:
            raise Refusal("engine_build_failed", "The build failed; the engine was not marked installed.", build_messages=(result.stdout + result.stderr).strip().splitlines()[-5:])
        core.progress("Built" if "--build" in step else "Compiling")
    built = next((build / "out").rglob(source["target"] + (".exe" if os.name == "nt" else "")), None)
    if not built:
        raise Refusal("engine_build_failed", "The build finished without producing " + source["target"] + ".")
    bin_dir = core.private_dir(directory / "bin")
    shutil.copy2(built, bin_dir / built.name)
    os.chmod(bin_dir / built.name, 0o700)
    shutil.rmtree(build, ignore_errors=True)
    shutil.rmtree(tools, ignore_errors=True)
    return flags


def model(args):
    plan = core.plan_model(args.repo, args.revision, args.file)
    final = core.model_dir(plan["name"])
    if (final / "model.json").is_file():
        return core.emit({"status": "unchanged", "name": plan["name"], "directory": str(final)})
    preview = {**plan, "approximate_mb": round(plan["bytes"] / 1e6), "directory": str(final), "free_gb": core.free_gb(final)}
    if not args.execute:
        selected = f" --file {plan['file']}" if plan["file"] else ""
        return core.emit({"status": "preview", **preview, "execute": f"transcription.py model {plan['repo']} --revision {plan['revision']}{selected} --execute"})
    if not plan["pinned"]:
        raise Refusal("revision_not_pinned", "Execute needs the full revision shown in the preview, so the download cannot drift.", revision=plan["revision"])
    core.fetch_model(plan)
    return core.emit({"status": "prepared", **preview})


def configure(args):
    path = core.config_path()
    current = path.read_text(encoding="utf-8") if path.is_file() else None
    data = {}
    if current is not None:
        with contextlib.suppress(Refusal):
            data = core.load_settings()
    for key in ("engine", "model", "device", "language"):
        value = getattr(args, key)
        if value is not None:
            data[key] = None if value == "default" else value
    decoding = dict(data.get("decoding") or {})
    if args.temperature is not None:
        decoding["temperature"] = args.temperature
    if args.condition_on_previous_text is not None:
        decoding["condition_on_previous_text"] = args.condition_on_previous_text == "on"
    data["decoding"] = decoding
    core.validate_settings(data)
    name, spec = core.split_engine(data["engine"])
    if data.get("device") not in (None, *spec["devices"]):
        raise Refusal("invalid_settings", f"{name} supports devices: " + ", ".join(spec["devices"]))
    core.installed_engine(data["engine"])
    core.prepared_model(data["model"], spec)
    text = core.render_settings(data)
    digest = lambda value: hashlib.sha256(value.encode()).hexdigest() if value is not None else None
    result = {"path": str(path), "current_sha256": digest(current), "replacement": text}
    if current == text:
        return core.emit({"status": "unchanged", **result})
    if not args.execute:
        return core.emit({"status": "preview", **result, "note": "This replaces the whole file, including any comments you added."})
    if args.expect != digest(current) and not (current is None and args.expect == "none"):
        raise Refusal("settings_changed", "The settings file differs from the reviewed preview; preview again.", current_sha256=digest(current))
    core.private_dir(core.root())
    core.write_atomic(path, text)
    return core.emit({"status": "configured", **result})


def runs(_args):
    return core.emit({"status": "listed", "root": str(core.root() / "runs"), "runs": core.list_runs()})


def cleanup(args):
    listed = core.list_runs()
    eligible = [r for r in listed if r["state"] == "inactive" and (not args.run or r["id"] in args.run)]
    if not args.execute:
        return core.emit({"status": "preview", "eligible": eligible, "kept": [r for r in listed if r not in eligible], "note": "Only runs whose lock no process holds are eligible. Source recordings and published transcripts are never in runs/."})
    if not args.run:
        raise Refusal("runs_required", "Name each reviewed run with --run.")
    outcomes = {run_id: core.remove_inactive_run(run_id) for run_id in args.run}
    return core.emit({"status": "cleaned", "outcomes": outcomes})


def main():
    parser = argparse.ArgumentParser(prog="transcription.py", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("doctor", help="Report host, tools, engines, models, settings and runs.")
    p = sub.add_parser("engine", help="Preview or install an engine's locked environment.")
    p.add_argument("name")
    p.add_argument("--execute", action="store_true")
    p = sub.add_parser("model", help="Preview or download a pinned model revision.")
    p.add_argument("repo")
    p.add_argument("--revision", required=True)
    p.add_argument("--file", help="One ggml-*.bin file, for whisper.cpp repositories that hold several models.")
    p.add_argument("--execute", action="store_true")
    p = sub.add_parser("configure", help="Preview or write the complete settings file.")
    p.add_argument("--engine")
    p.add_argument("--model")
    p.add_argument("--device", help="An engine device, or 'default'.")
    p.add_argument("--language", help="A language code, or 'default' to detect.")
    p.add_argument("--temperature", type=float)
    p.add_argument("--condition-on-previous-text", choices=["on", "off"])
    p.add_argument("--execute", action="store_true")
    p.add_argument("--expect", help="current_sha256 from the preview, or 'none' when no file existed.")
    sub.add_parser("runs", help="List run directories and whether a process holds each.")
    p = sub.add_parser("cleanup-runs", help="Preview or remove inactive run directories.")
    p.add_argument("--run", action="append")
    p.add_argument("--execute", action="store_true")
    args = parser.parse_args()
    handlers = {"doctor": doctor, "engine": engine, "model": model, "configure": configure, "runs": runs, "cleanup-runs": cleanup}
    return core.run_cli(lambda: handlers[args.command](args))


if __name__ == "__main__":
    raise SystemExit(main())

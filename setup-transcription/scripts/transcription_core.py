"""Shared local transcription runtime: owned storage, settings, engines, models, runs and outputs."""
import contextlib
import datetime
import hashlib
import http.client
import json
import os
from pathlib import Path
import platform
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
import uuid

import json5

SOURCE = Path(__file__).resolve().parents[1]
CONFIG_NAME = "config.json5"
USER_AGENT = "agent-hands-transcription/0.1"
HF = "https://huggingface.co"

# Each engine is a locked environment beside this file plus a runner that prints normalized JSON.
ENGINES = {
    "mlx-whisper": {
        "version": "0.4.3",
        "kind": "python",
        "format": "mlx",
        "platforms": [("Darwin", "arm64")],
        "devices": ["gpu", "cpu"],
    },
    "whisper-cpp": {
        "version": "1.9.5",
        "kind": "native",
        "format": "ggml",
        "platforms": [("Darwin", "arm64")],
        "devices": ["gpu", "cpu"],
    },
}

# Decoding options passed through to every engine; anything else in settings is refused.
DECODING = {
    "temperature": (float, list),
    "condition_on_previous_text": (bool,),
    "no_speech_threshold": (float, int, type(None)),
    "compression_ratio_threshold": (float, int, type(None)),
    "logprob_threshold": (float, int, type(None)),
    "hallucination_silence_threshold": (float, int, type(None)),
    "initial_prompt": (str, type(None)),
}
SETTINGS = {"engine", "model", "device", "language", "decoding"}


class Refusal(Exception):
    def __init__(self, code, detail, **extra):
        super().__init__(detail)
        self.code, self.detail, self.extra = code, detail, extra


def now():
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def emit(result, code=0):
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return code


def progress(message):
    print(message, file=sys.stderr, flush=True)


def run_cli(main):
    try:
        return main()
    except Refusal as error:
        return emit({"status": error.code, "detail": error.detail, **error.extra}, 2)


# Storage

def root():
    explicit = os.environ.get("AGENT_HANDS_TRANSCRIPTION_DIR")
    base = Path(explicit) if explicit else Path(os.environ.get("AGENT_HANDS_STATE_DIR", str(Path.home() / ".agent-hands"))) / "transcription"
    base = base.expanduser()
    if not base.is_absolute():
        raise Refusal("invalid_root", "The transcription directory must be an absolute path.")
    return base


def private_dir(path):
    """Create missing directories owner-only and refuse links or directories owned by someone else."""
    missing = []
    for parent in (path, *path.parents):
        if parent.exists() or parent.is_symlink():
            break
        missing.append(parent)
    for item in reversed(missing):
        item.mkdir(mode=0o700)
    if path.is_symlink() or not path.is_dir():
        raise Refusal("unsafe_directory", "Expected an ordinary directory: " + str(path))
    if os.name == "posix":
        info = path.stat()
        if info.st_uid != os.getuid():
            raise Refusal("unsafe_directory", "Directory is owned by another user: " + str(path))
        if info.st_mode & 0o077:
            os.chmod(path, 0o700)
    return path


def area(name):
    return private_dir(root() / name)


def write_atomic(path, text, mode=0o600):
    handle, temp = tempfile.mkstemp(prefix="." + path.name + ".", dir=path.parent)
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as stream:
            stream.write(text)
            stream.flush()
            os.fsync(stream.fileno())
        os.chmod(temp, mode)
        os.replace(temp, path)
    except BaseException:
        with contextlib.suppress(FileNotFoundError):
            os.unlink(temp)
        raise


def read_json(path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def parse_json(text):
    try:
        value = json.loads(text)
    except ValueError:
        return None
    return value if isinstance(value, dict) else None


def sha256_file(path, chunk=1 << 20):
    digest = hashlib.sha256()
    with open(path, "rb") as stream:
        while block := stream.read(chunk):
            digest.update(block)
    return digest.hexdigest()


def clean_env(extra=None):
    """A minimal environment, so inherited cache, token or proxy variables cannot redirect a run."""
    keep = {"PATH", "HOME", "LANG", "LC_ALL", "LC_CTYPE", "SYSTEMROOT", "USERPROFILE", "TMPDIR", "TEMP", "TMP"}
    env = {k: v for k, v in os.environ.items() if k in keep}
    env.update(extra or {})
    return env


# Host

def host():
    system, machine = platform.system(), platform.machine().lower()
    info = {"system": system, "machine": machine, "release": platform.release(), "python": platform.python_version()}
    if system == "Linux" and "microsoft" in platform.release().lower():
        info["wsl"] = True
    with contextlib.suppress(Exception):
        if system == "Darwin":
            info["chip"] = subprocess.run(["sysctl", "-n", "machdep.cpu.brand_string"], capture_output=True, text=True, timeout=5).stdout.strip()
            info["memory_gb"] = round(int(subprocess.run(["sysctl", "-n", "hw.memsize"], capture_output=True, text=True, timeout=5).stdout) / 2**30, 1)
        elif system == "Linux":
            for line in Path("/proc/meminfo").read_text().splitlines():
                if line.startswith("MemTotal:"):
                    info["memory_gb"] = round(int(line.split()[1]) / 2**20, 1)
    return info


def tool_version(name):
    path = shutil.which(name)
    if not path:
        return None
    with contextlib.suppress(Exception):
        flag = "-version" if name in ("ffmpeg", "ffprobe") else "--version"
        first = subprocess.run([path, flag], capture_output=True, text=True, timeout=10).stdout.splitlines()[0]
        return {"path": path, "version": first}
    return {"path": path, "version": None}


def free_gb(path):
    probe = path
    while not probe.exists():
        probe = probe.parent
    return round(shutil.disk_usage(probe).free / 1e9, 1)


# Settings

def config_path():
    return root() / CONFIG_NAME


def validate_settings(data):
    if not isinstance(data, dict):
        raise Refusal("invalid_settings", "Settings must be an object.")
    unknown = set(data) - SETTINGS
    if unknown:
        raise Refusal("invalid_settings", "Unknown settings: " + ", ".join(sorted(unknown)))
    for key in ("engine", "model"):
        if not isinstance(data.get(key), str) or not data[key]:
            raise Refusal("invalid_settings", f"Settings need a prepared {key}.")
    if data.get("device") is not None and not isinstance(data["device"], str):
        raise Refusal("invalid_settings", "device must be a string.")
    if data.get("language") is not None and not (isinstance(data["language"], str) and re.fullmatch(r"[a-z]{2,3}", data["language"])):
        raise Refusal("invalid_settings", "language must be a lowercase language code or null.")
    decoding = data.get("decoding") or {}
    if not isinstance(decoding, dict):
        raise Refusal("invalid_settings", "decoding must be an object.")
    for key, value in decoding.items():
        if key not in DECODING:
            raise Refusal("invalid_settings", "Unknown decoding option: " + key)
        allowed = DECODING[key] + ((int,) if float in DECODING[key] else ())
        if isinstance(value, bool) and bool not in allowed or not isinstance(value, allowed):
            raise Refusal("invalid_settings", "Wrong type for decoding option: " + key)
    return data


def load_settings():
    path = config_path()
    if not path.is_file():
        raise Refusal("not_configured", "No settings yet. Run setup, then configure an engine and model.", path=str(path))
    try:
        data = json5.loads(path.read_text(encoding="utf-8"))
    except ValueError as error:
        raise Refusal("invalid_settings", "Settings are not valid JSON5: " + str(error), path=str(path))
    return validate_settings(data)


def render_settings(data):
    value = lambda v: json.dumps(v, ensure_ascii=False)
    lines = [
        "// Agent Hands transcription settings. Edit by hand, or preview a complete replacement with `transcription.py configure`.",
        "{",
        "  // Prepared engine from engines/. A run never switches to another engine.",
        f"  engine: {value(data['engine'])},",
        "  // Prepared model from models/. A run never downloads or substitutes a model.",
        f"  model: {value(data['model'])},",
        "  // Compute device for the engine; null uses the engine's default.",
        f"  device: {value(data.get('device'))},",
        "  // Spoken language code such as \"en\", or null to let the model detect it.",
        f"  language: {value(data.get('language'))},",
        "  // Decoding options passed to the engine; omitted options use the engine's defaults.",
        "  decoding: {",
    ]
    lines += [f"    {k}: {value(v)}," for k, v in (data.get("decoding") or {}).items()]
    lines += ["  },", "}", ""]
    return "\n".join(lines)


# Engines

def engine_source(name):
    return SOURCE / "engines" / name


def lock_digest(name):
    """Fingerprint everything that defines an engine install: its lock file and, for built engines, its pinned source."""
    lock, source = engine_source(name) / "uv.lock", engine_source(name) / "source.json"
    if not source.is_file():
        return sha256_file(lock)
    digest = hashlib.sha256()
    for path in (lock, source):
        digest.update(path.name.encode() + b"\0" + path.read_bytes())
    return digest.hexdigest()


def engine_dir(engine_id):
    return root() / "engines" / engine_id


def engine_python(directory):
    venv = directory / "venv"
    return venv / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def split_engine(engine_id):
    for name, spec in ENGINES.items():
        if engine_id == f"{name}-{spec['version']}":
            return name, spec
    raise Refusal("unknown_engine", "Not a supported engine: " + engine_id, supported=[f"{n}-{s['version']}" for n, s in ENGINES.items()])


def supported_here(spec):
    return (platform.system(), platform.machine().lower()) in spec["platforms"]


def installed_engine(engine_id):
    name, spec = split_engine(engine_id)
    directory = engine_dir(engine_id)
    manifest = read_json(directory / "engine.json")
    if not manifest or not manifest.get("complete"):
        raise Refusal("engine_not_installed", f"{engine_id} is not installed. Preview its installation with `transcription.py engine {name}`.")
    if manifest.get("lock_sha256") != lock_digest(name):
        raise Refusal("engine_out_of_date", f"{engine_id} was installed from a different lock file. Reinstall it with `transcription.py engine {name} --execute`.")
    if spec["kind"] == "native":
        if not (directory / "bin").is_dir():
            raise Refusal("engine_incomplete", f"{engine_id} has no built program. Reinstall it.")
        python = Path(sys.executable)
    else:
        python = engine_python(directory)
        if not python.exists():
            raise Refusal("engine_incomplete", f"{engine_id} has no Python environment. Reinstall it.")
    return name, spec, directory, python, manifest


def locked_packages(name):
    import tomllib
    lock = tomllib.loads((engine_source(name) / "uv.lock").read_text(encoding="utf-8"))
    packages, total = [], 0
    for package in lock.get("package", []):
        if package.get("source", {}).get("virtual"):
            continue
        wheels = package.get("wheels", [])
        fit = [w for w in wheels if "none-any" in w["url"] or ("macosx" in w["url"] and ("arm64" in w["url"] or "universal2" in w["url"]))]
        size = max((w.get("size", 0) for w in fit), default=0)
        total += size
        packages.append(f"{package['name']}=={package['version']}")
    return packages, total


# Models

def model_name(repo, revision, file=None):
    if not re.fullmatch(r"[A-Za-z0-9][\w.-]*/[\w.-]+", repo):
        raise Refusal("invalid_model", "Model must be a Hugging Face repository such as owner/name.")
    stem = "--" + Path(file).stem if file else ""
    return repo.replace("/", "--") + stem + "@" + revision[:12]


def model_dir(name):
    return root() / "models" / name


def prepared_model(name, engine_spec):
    directory = model_dir(name)
    manifest = read_json(directory / "model.json")
    if not manifest or not manifest.get("complete"):
        raise Refusal("model_not_prepared", f"Model {name} is not prepared. Preview it with `transcription.py model REPO --revision REVISION`.")
    if manifest.get("format") != engine_spec["format"]:
        raise Refusal("model_engine_mismatch", f"Model {name} is in {manifest.get('format')} format; the engine needs {engine_spec['format']}.")
    for item in manifest["files"]:
        path = directory / item["name"]
        if not path.is_file() or path.stat().st_size != item["size"]:
            raise Refusal("model_incomplete", f"Model file {item['name']} is missing or changed. Prepare the model again.")
    return directory, manifest


def http_json(url):
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            return json.loads(response.read())
    except urllib.error.HTTPError as error:
        raise Refusal("model_lookup_failed", f"Hugging Face returned {error.code} for that model or revision.")
    except (urllib.error.URLError, TimeoutError) as error:
        raise Refusal("network_unavailable", "Could not reach Hugging Face: " + str(getattr(error, "reason", error)))


def model_files(siblings, file=None):
    names = {s["rfilename"] for s in siblings}
    if file:
        if file not in names:
            raise Refusal("unsupported_model", "That file is not in this repository revision.")
        if re.fullmatch(r"ggml-[\w.-]+\.bin", file) and "encoder" not in file:
            return "ggml", [file]
        raise Refusal("unsupported_model", "A single selected file must be a whisper.cpp ggml-*.bin model.")
    weights = [n for n in ("model.safetensors", "weights.safetensors", "weights.npz") if n in names]
    if "config.json" in names and weights:
        return "mlx", ["config.json", weights[0]]
    raise Refusal("unsupported_model", "This repository is not a recognized MLX Whisper model; for a whisper.cpp repository, select one ggml-*.bin with --file.")


def plan_model(repo, revision, file=None):
    info = http_json(f"{HF}/api/models/{repo}/revision/{revision}?blobs=true")
    full = info.get("sha")
    if not full or not re.fullmatch(r"[0-9a-f]{40}", full):
        raise Refusal("model_lookup_failed", "Hugging Face did not report a revision for this model.")
    fmt, wanted = model_files(info.get("siblings", []), file)
    files = []
    for sibling in info["siblings"]:
        if sibling["rfilename"] in wanted:
            lfs = sibling.get("lfs") or {}
            files.append({"name": sibling["rfilename"], "size": sibling.get("size"), "sha256": lfs.get("sha256"), "git_oid": None if lfs else sibling.get("blobId")})
    card = info.get("cardData") or {}
    return {
        "repo": repo,
        "revision": full,
        "name": model_name(repo, full, file),
        "file": file,
        "format": fmt,
        "files": sorted(files, key=lambda f: f["name"]),
        "bytes": sum(f["size"] or 0 for f in files),
        "license": card.get("license"),
        "base_model": card.get("base_model"),
        "pinned": revision == full,
    }


def git_blob_oid(path):
    data = path.read_bytes()
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


def download(url, destination, size, report):
    """Download into a .part file, resuming with a range request when the server allows it."""
    part = destination.with_name(destination.name + ".part")
    have = part.stat().st_size if part.exists() else 0
    if size is not None and have > size:
        part.unlink()
        have = 0
    headers = {"User-Agent": USER_AGENT}
    if have:
        headers["Range"] = f"bytes={have}-"
    request = urllib.request.Request(url, headers=headers)
    try:
        response = urllib.request.urlopen(request, timeout=60)
    except urllib.error.HTTPError as error:
        if error.code == 416 and size is not None and have == size:
            part.rename(destination)
            return
        raise Refusal("download_failed", f"Download returned {error.code} for {destination.name}.")
    except (urllib.error.URLError, TimeoutError) as error:
        raise Refusal("download_failed", f"Download of {destination.name} failed: {getattr(error, 'reason', error)}")
    with response:
        mode = "ab" if have and response.status == 206 else "wb"
        done = have if mode == "ab" else 0
        last = time.monotonic()
        with open(part, mode) as stream:
            try:
                while block := response.read(1 << 20):
                    stream.write(block)
                    done += len(block)
                    if size and time.monotonic() - last > 5:
                        report(f"  {destination.name}: {done / 1e6:.0f} of {size / 1e6:.0f} MB")
                        last = time.monotonic()
            except (OSError, http.client.HTTPException) as error:
                raise Refusal("download_interrupted", f"The download of {destination.name} stopped at {done / 1e6:.0f} MB. The partial file is kept; running the same command again resumes it.", reason=str(error))
            finally:
                stream.flush()
                os.fsync(stream.fileno())
    if size is not None and done < size:
        raise Refusal("download_interrupted", f"The download of {destination.name} stopped at {done / 1e6:.0f} of {size / 1e6:.0f} MB. The partial file is kept; running the same command again resumes it.")
    part.rename(destination)


def fetch_model(plan, report=progress):
    models = area("models")
    final = models / plan["name"]
    if (final / "model.json").is_file():
        return final
    staging = private_dir(models / (plan["name"] + ".partial"))
    for item in plan["files"]:
        target = staging / item["name"]
        if not target.exists():
            report(f"Downloading {item['name']} ({(item['size'] or 0) / 1e6:.0f} MB)")
            download(f"{HF}/{plan['repo']}/resolve/{plan['revision']}/{item['name']}", target, item["size"], report)
        if item["size"] is not None and target.stat().st_size != item["size"]:
            target.unlink()
            raise Refusal("download_mismatch", f"{item['name']} has the wrong size; it was removed so a retry starts over.")
        actual = sha256_file(target) if item["sha256"] else git_blob_oid(target)
        if actual != (item["sha256"] or item["git_oid"]):
            target.unlink()
            raise Refusal("download_mismatch", f"{item['name']} does not match its published hash; it was removed so a retry starts over.")
        item["verified_sha256"] = sha256_file(target)
    manifest = {**plan, "complete": True, "prepared_at": now(), "source": f"{HF}/{plan['repo']}/tree/{plan['revision']}"}
    write_atomic(staging / "model.json", json.dumps(manifest, indent=2) + "\n")
    os.rename(staging, final)
    return final


# Media

def seconds(text):
    """Parse 90, 1:30, 01:01:30 or 75.5 into seconds."""
    if text is None:
        return None
    parts = str(text).strip().split(":")
    if not 1 <= len(parts) <= 3 or not all(re.fullmatch(r"\d+(\.\d+)?", p) for p in parts):
        raise Refusal("invalid_time", "Use seconds or [hh:]mm:ss for times: " + str(text))
    total = 0.0
    for part in parts:
        total = total * 60 + float(part)
    return total


def clock(value, sep="."):
    millis = round(value * 1000)
    h, rest = divmod(millis, 3_600_000)
    m, rest = divmod(rest, 60_000)
    s, ms = divmod(rest, 1000)
    return f"{h:02d}:{m:02d}:{s:02d}{sep}{ms:03d}"


def probe(source):
    ffprobe = shutil.which("ffprobe")
    if not ffprobe:
        raise Refusal("missing_ffmpeg", "ffprobe and ffmpeg are required to read media.")
    result = subprocess.run([ffprobe, "-v", "error", "-show_entries", "format=duration:stream=index,codec_type", "-of", "json", str(source)], capture_output=True, text=True, timeout=60)
    if result.returncode:
        raise Refusal("unreadable_media", "ffprobe could not read the source.")
    data = json.loads(result.stdout or "{}")
    if not any(s.get("codec_type") == "audio" for s in data.get("streams", [])):
        raise Refusal("no_audio", "The source has no audio stream.")
    duration = float(data.get("format", {}).get("duration") or 0)
    if duration <= 0:
        raise Refusal("unreadable_media", "The source reports no duration.")
    return duration


def extract_audio(source, start, end, destination):
    """Decode only the requested range, from the original file, as 16 kHz mono WAV."""
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise Refusal("missing_ffmpeg", "ffmpeg is required to extract audio.")
    command = [ffmpeg, "-nostdin", "-hide_banner", "-loglevel", "error", "-ss", f"{start:.3f}", "-i", str(source), "-t", f"{end - start:.3f}", "-map", "0:a:0", "-vn", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", str(destination)]
    result = subprocess.run(command, capture_output=True, text=True)
    if result.returncode or not destination.is_file():
        raise Refusal("extract_failed", "ffmpeg could not extract audio from that range.")


# Runs

class RunLock:
    """An OS lock held for a run's lifetime; it is released when the process ends, however it ends."""

    def __init__(self, path):
        self.path, self.handle = path, None

    def acquire(self):
        self.handle = open(self.path, "a+")
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(self.handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(self.handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            return True
        except OSError:
            self.handle.close()
            self.handle = None
            return False

    def release(self):
        if self.handle:
            self.handle.close()
            self.handle = None


class Run:
    def __init__(self, purpose):
        runs = area("runs")
        self.id = datetime.datetime.now().strftime("%Y%m%dT%H%M%S") + "-" + uuid.uuid4().hex[:8]
        self.dir = private_dir(runs / self.id)
        self.lock = RunLock(self.dir / "lock")
        if not self.lock.acquire():
            raise Refusal("run_lock_failed", "Could not lock the new run directory.")
        self.record = {"id": self.id, "purpose": purpose, "pid": os.getpid(), "started": now(), "state": "started"}
        self.save()

    def save(self, **changes):
        self.record.update(changes)
        write_atomic(self.dir / "run.json", json.dumps(self.record, indent=2) + "\n")

    def remove(self):
        shutil.rmtree(self.dir, ignore_errors=True)
        self.lock.release()


def list_runs():
    runs = root() / "runs"
    found = []
    if not runs.is_dir():
        return found
    for item in sorted(runs.iterdir()):
        entry = {"id": item.name}
        if item.is_symlink() or not item.is_dir():
            entry["state"] = "not_a_run"
        elif not (item / "lock").is_file():
            entry["state"] = "unknown"
        else:
            lock = RunLock(item / "lock")
            if lock.acquire():
                lock.release()
                entry["state"] = "inactive"
            else:
                entry["state"] = "active"
            record = read_json(item / "run.json") or {}
            entry.update(purpose=record.get("purpose"), started=record.get("started"), last_state=record.get("state"))
        entry["bytes"] = sum(p.stat().st_size for p in item.rglob("*") if p.is_file()) if item.is_dir() and not item.is_symlink() else 0
        found.append(entry)
    return found


def remove_inactive_run(run_id):
    """Delete a run only while holding its lock, so a live run can never be removed."""
    path = root() / "runs" / run_id
    if path.is_symlink() or not path.is_dir() or not (path / "lock").is_file():
        return "skipped"
    lock = RunLock(path / "lock")
    if not lock.acquire():
        return "active"
    try:
        shutil.rmtree(path)
    finally:
        lock.release()
    return "removed"


# Engine execution

def engine_dir_for(name):
    spec = ENGINES[name]
    return engine_dir(f"{name}-{spec['version']}")


def run_engine(python, name, audio, model, options, timeout, workdir, on_line=progress):
    """Run the locked engine offline with its caches inside the run, and return its normalized JSON."""
    out = workdir / "recognition.json"
    for sub in ("cache", "tmp"):
        private_dir(workdir / sub)
    env = clean_env({
        "HF_HUB_OFFLINE": "1",
        "TRANSFORMERS_OFFLINE": "1",
        "HF_HUB_DISABLE_TELEMETRY": "1",
        "HF_HOME": str(workdir / "cache" / "huggingface"),
        "XDG_CACHE_HOME": str(workdir / "cache"),
        "NUMBA_CACHE_DIR": str(workdir / "cache" / "numba"),
        "TIKTOKEN_CACHE_DIR": str(workdir / "cache" / "tiktoken"),
        "TMPDIR": str(workdir / "tmp"),
        "PYTHONDONTWRITEBYTECODE": "1",
    })
    runner = engine_source(name) / "runner.py"
    command = [str(python), "-I", str(runner), "--engine-dir", str(engine_dir_for(name)), "--audio", str(audio), "--model", str(model), "--out", str(out), "--options", json.dumps(options)]
    child = subprocess.Popen(command, env=env, cwd=workdir, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True, start_new_session=True)
    deadline = time.monotonic() + timeout if timeout else None
    lines = []

    def stop():
        with contextlib.suppress(ProcessLookupError):
            os.killpg(child.pid, signal.SIGTERM) if os.name == "posix" else child.terminate()
        try:
            child.wait(10)
        except subprocess.TimeoutExpired:
            with contextlib.suppress(ProcessLookupError):
                os.killpg(child.pid, signal.SIGKILL) if os.name == "posix" else child.kill()
            child.wait()

    def relay():
        for line in child.stderr:
            lines.append(line.rstrip())
            on_line("  engine: " + line.rstrip())

    import threading
    reader = threading.Thread(target=relay, daemon=True)
    reader.start()
    try:
        while child.poll() is None:
            if deadline and time.monotonic() > deadline:
                stop()
                raise Refusal("engine_timeout", f"The engine did not finish within {timeout} seconds and was stopped. Nothing was published.")
            time.sleep(0.2)
    except BaseException:
        if child.poll() is None:
            stop()
        raise
    reader.join(5)
    child.stderr.close()
    if child.returncode:
        tail = [l for l in lines if l][-3:]
        raise Refusal("engine_failed", "The engine exited with an error. Nothing was published.", engine_messages=tail)
    result = read_json(out)
    if not isinstance(result, dict) or not isinstance(result.get("segments"), list):
        raise Refusal("engine_output_invalid", "The engine finished without a readable result. Nothing was published.")
    return result


# Outputs

def normalize(recognition, start, end):
    segments, missing = [], 0
    for item in recognition["segments"]:
        text = str(item.get("text", "")).strip()
        if not text:
            continue
        s, e = item.get("start"), item.get("end")
        if not isinstance(s, (int, float)) or not isinstance(e, (int, float)):
            missing += 1
            segments.append({"start": None, "end": None, "text": text})
            continue
        segments.append({"start": round(start + s, 3), "end": round(min(start + e, end), 3), "text": text})
    return segments, missing


def render_markdown(meta, segments):
    span = f"{clock(meta['range']['start'])}–{clock(meta['range']['end'])}"
    whole = meta["range"]["whole_source"]
    lines = [
        f"# Transcript: {meta['source']['name']}",
        "",
        f"- Coverage: {'the whole recording' if whole else 'an excerpt'}, {span} of {clock(meta['source']['duration'])}. Timestamps are times in the source recording.",
        f"- Engine: {meta['engine']['id']}; model {meta['model']['repo']} at revision {meta['model']['revision'][:12]}.",
        f"- Language: {meta['settings'].get('language') or 'detected: ' + str(meta.get('detected_language'))}.",
        f"- Created {meta['created']}. Unedited machine recognition; speakers are not identified.",
    ]
    if meta["limitations"]:
        lines.append("- Limitations: " + " ".join(meta["limitations"]))
    lines.append("")
    for segment in segments:
        stamp = "[no timestamp]" if segment["start"] is None else f"[{clock(segment['start'])} → {clock(segment['end'])}]"
        lines.append(f"{stamp} {segment['text']}")
        lines.append("")
    return "\n".join(lines)


def render_srt(segments):
    blocks = []
    for number, segment in enumerate([s for s in segments if s["start"] is not None], 1):
        blocks.append(f"{number}\n{clock(segment['start'], ',')} --> {clock(segment['end'], ',')}\n{segment['text']}\n")
    return "\n".join(blocks)


def publish(staged, destinations, replace):
    """Move staged files into place one by one, refusing to overwrite unless replacement was requested."""
    published, failed = [], []
    for name, destination in destinations:
        source = staged / name
        try:
            handle, temp = tempfile.mkstemp(prefix="." + destination.name + ".", dir=destination.parent)
            os.close(handle)
            shutil.copyfile(source, temp)
            os.chmod(temp, 0o600)
            try:
                if replace:
                    os.replace(temp, destination)
                else:
                    os.link(temp, destination)
            finally:
                with contextlib.suppress(FileNotFoundError):
                    os.unlink(temp)
            published.append(str(destination))
        except FileExistsError:
            failed.append({"path": str(destination), "reason": "exists"})
        except OSError as error:
            failed.append({"path": str(destination), "reason": error.strerror or str(error)})
    return published, failed

"""Offline checks for transcription setup and runs, using a fake engine, synthetic audio and a local HTTP server."""
import hashlib
import http.server
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "setup-transcription" / "scripts"))
import transcription_core as core  # noqa: E402

TRANSCRIBE = ROOT / "transcribe-media" / "scripts" / "transcribe.py"
SETUP = ROOT / "setup-transcription" / "scripts" / "transcription.py"
ENGINE = "mlx-whisper-0.4.3"
MODEL = "example--whisper-test@0123456789ab"

FAKE_PYTHON = r'''#!{python}
"""Stands in for the engine's Python: reads its mode from a file beside it and writes recognition JSON."""
import json, os, sys, time
from pathlib import Path
args = sys.argv[1:]
mode = (Path(__file__).with_name("mode").read_text().strip() if Path(__file__).with_name("mode").exists() else "ok")
out = args[args.index("--out") + 1]
if mode == "fail":
    print("synthetic engine failure", file=sys.stderr)
    sys.exit(1)
if mode == "slow":
    print("pretending to work", file=sys.stderr, flush=True)
    time.sleep(60)
segments = [{{"start": 0.5, "end": 1.5, "text": " First line."}}, {{"start": 1.5, "end": 9.0, "text": " Second line."}}]
if mode == "no-timestamps":
    segments = [{{"start": None, "end": None, "text": " Untimed."}}]
env = {{k: os.environ.get(k) for k in ("HF_HUB_OFFLINE", "HF_HOME", "XDG_CACHE_HOME", "HF_TOKEN", "OPENAI_API_KEY", "TMPDIR")}}
Path(out).write_text(json.dumps({{"segments": segments, "text": "First line. Second line.", "language": "en", "device": "fake", "timing": {{"load_s": 0.0}}, "memory": {{}}, "env": env}}))
'''


def make_audio(path, seconds=5):
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-f", "lavfi", "-i", f"sine=frequency=440:duration={seconds}", "-ac", "1", str(path)], check=True)


class Harness(unittest.TestCase):
    def setUp(self):
        self.temp = Path(tempfile.mkdtemp(prefix="transcription-test-")).resolve()
        self.state = self.temp / "state"
        self.media = self.temp / "media"
        self.media.mkdir()
        self.env = {**os.environ, "AGENT_HANDS_TRANSCRIPTION_DIR": str(self.state), "HF_TOKEN": "synthetic-token", "OPENAI_API_KEY": "synthetic-key", "HF_HOME": "/nonexistent/inherited"}
        os.environ["AGENT_HANDS_TRANSCRIPTION_DIR"] = str(self.state)
        self.source = self.media / "talk.wav"
        make_audio(self.source)
        self.install_fake_engine()
        self.install_fake_model()
        core.private_dir(self.state)
        core.write_atomic(core.config_path(), core.render_settings({"engine": ENGINE, "model": MODEL, "device": None, "language": "en", "decoding": {"temperature": 0.0}}))

    def tearDown(self):
        shutil.rmtree(self.temp, ignore_errors=True)
        os.environ.pop("AGENT_HANDS_TRANSCRIPTION_DIR", None)

    def install_fake_engine(self, lock=None):
        directory = self.state / "engines" / ENGINE
        python = directory / "venv" / "bin" / "python"
        python.parent.mkdir(parents=True, exist_ok=True)
        python.write_text(FAKE_PYTHON.format(python=sys.executable))
        python.chmod(0o755)
        manifest = {"engine": ENGINE, "lock_sha256": lock or core.lock_digest("mlx-whisper"), "complete": True, "installed_at": core.now()}
        (directory / "engine.json").write_text(json.dumps(manifest))
        self.mode_file = python.with_name("mode")

    def install_fake_model(self):
        directory = self.state / "models" / MODEL
        directory.mkdir(parents=True, exist_ok=True)
        (directory / "config.json").write_text("{}")
        manifest = {"repo": "example/whisper-test", "revision": "0123456789ab" + "0" * 28, "format": "mlx", "complete": True, "files": [{"name": "config.json", "size": 2, "verified_sha256": hashlib.sha256(b"{}").hexdigest()}]}
        (directory / "model.json").write_text(json.dumps(manifest))

    def transcribe(self, *args, mode="ok"):
        self.mode_file.write_text(mode)
        result = subprocess.run([sys.executable, str(TRANSCRIBE), str(self.source), *args], env=self.env, capture_output=True, text=True, timeout=120)
        return result.returncode, json.loads(result.stdout), result.stderr

    def runs(self):
        directory = self.state / "runs"
        return sorted(p.name for p in directory.iterdir()) if directory.is_dir() else []

    def outputs(self):
        return sorted(p.name for p in self.media.iterdir() if ".transcript." in p.name)


class Runs(Harness):
    def test_excerpt_uses_source_times_and_cleans_up(self):
        code, result, _ = self.transcribe("--start", "2", "--end", "4", "--srt")
        self.assertEqual((code, result["status"]), (0, "transcribed"))
        self.assertEqual(self.outputs(), ["talk.transcript.json", "talk.transcript.md", "talk.transcript.srt"])
        document = json.loads((self.media / "talk.transcript.json").read_text())
        self.assertEqual(document["range"], {"start": 2.0, "end": 4.0, "whole_source": False, "timestamps": "source"})
        self.assertEqual([(s["start"], s["end"]) for s in document["segments"]], [(2.5, 3.5), (3.5, 4.0)])
        self.assertEqual(document["recognition"]["segments"][0]["start"], 0.5)
        self.assertEqual(document["recognition"]["timestamps"], "excerpt")
        self.assertIn("[00:00:02.500 → 00:00:03.500] First line.", (self.media / "talk.transcript.md").read_text())
        self.assertIn("00:00:02,500 --> 00:00:03,500", (self.media / "talk.transcript.srt").read_text())
        self.assertEqual(self.runs(), [])

    def test_engine_runs_offline_without_inherited_credentials_or_caches(self):
        self.mode_file.write_text("ok")
        work = core.private_dir(self.temp / "work")
        python = self.state / "engines" / ENGINE / "venv" / "bin" / "python"
        inherited = {"HF_TOKEN": "synthetic-token", "OPENAI_API_KEY": "synthetic-key", "HF_HOME": "/nonexistent/inherited"}
        saved = {k: os.environ.get(k) for k in inherited}
        os.environ.update(inherited)
        try:
            seen = core.run_engine(python, "mlx-whisper", self.source, self.state / "models" / MODEL, {}, 30, work)["env"]
        finally:
            for key, value in saved.items():
                os.environ.pop(key) if value is None else os.environ.__setitem__(key, value)
        self.assertEqual(seen["HF_HUB_OFFLINE"], "1")
        for key in ("HF_HOME", "XDG_CACHE_HOME", "TMPDIR"):
            self.assertTrue(seen[key].startswith(str(work)), key)
        self.assertIsNone(seen["HF_TOKEN"])
        self.assertIsNone(seen["OPENAI_API_KEY"])

    def test_existing_outputs_are_refused_unless_replaced(self):
        self.transcribe("--start", "0", "--end", "3")
        code, result, _ = self.transcribe("--start", "0", "--end", "3")
        self.assertEqual((code, result["status"]), (2, "output_exists"))
        self.assertEqual(self.runs(), [])
        code, result, _ = self.transcribe("--start", "0", "--end", "3", "--replace")
        self.assertEqual(result["status"], "transcribed")

    def test_a_range_or_whole_is_required(self):
        code, result, _ = self.transcribe()
        self.assertEqual((code, result["status"]), (2, "range_required"))
        code, result, _ = self.transcribe("--whole")
        self.assertEqual(result["status"], "transcribed")
        self.assertTrue(json.loads((self.media / "talk.transcript.json").read_text())["range"]["whole_source"])

    def test_missing_engine_or_model_is_not_substituted(self):
        shutil.rmtree(self.state / "models" / MODEL)
        code, result, _ = self.transcribe("--start", "0", "--end", "1")
        self.assertEqual(result["status"], "model_not_prepared")
        self.install_fake_model()
        self.install_fake_engine(lock="0" * 64)
        code, result, _ = self.transcribe("--start", "0", "--end", "1")
        self.assertEqual(result["status"], "engine_out_of_date")
        (self.state / "engines" / ENGINE / "engine.json").unlink()
        code, result, _ = self.transcribe("--start", "0", "--end", "1")
        self.assertEqual(result["status"], "engine_not_installed")
        self.assertEqual(self.outputs(), [])

    def test_engine_failure_and_timeout_publish_nothing(self):
        code, result, _ = self.transcribe("--start", "0", "--end", "1", mode="fail")
        self.assertEqual(result["status"], "engine_failed")
        self.assertIn("synthetic engine failure", result["engine_messages"])
        began = time.monotonic()
        code, result, _ = self.transcribe("--start", "0", "--end", "1", "--timeout", "1", mode="slow")
        self.assertEqual(result["status"], "engine_timeout")
        self.assertLess(time.monotonic() - began, 30)
        self.assertEqual((self.outputs(), self.runs()), ([], []))

    def test_cancellation_stops_the_engine_and_removes_the_run(self):
        self.mode_file.write_text("slow")
        child = subprocess.Popen([sys.executable, str(TRANSCRIBE), str(self.source), "--start", "0", "--end", "1"], env=self.env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        for _ in range(100):
            if self.runs() and any((self.state / "runs" / r / "audio.wav").exists() for r in self.runs()):
                break
            time.sleep(0.1)
        time.sleep(1)
        child.send_signal(signal.SIGINT)
        out, _ = child.communicate(timeout=30)
        self.assertEqual((child.returncode, json.loads(out)["status"]), (130, "cancelled"))
        self.assertEqual((self.outputs(), self.runs()), ([], []))

    def test_untimed_segments_are_marked_not_invented(self):
        self.transcribe("--start", "0", "--end", "2", "--srt", mode="no-timestamps")
        document = json.loads((self.media / "talk.transcript.json").read_text())
        self.assertEqual(document["segments"], [{"start": None, "end": None, "text": "Untimed."}])
        self.assertTrue(any("without timestamps" in item for item in document["limitations"]))
        self.assertIn("[no timestamp] Untimed.", (self.media / "talk.transcript.md").read_text())
        self.assertEqual((self.media / "talk.transcript.srt").read_text(), "")

    def test_publication_reports_a_partial_result(self):
        staged = self.temp / "staged"
        staged.mkdir()
        (staged / "a.json").write_text("{}")
        (staged / "b.md").write_text("text")
        (self.media / "talk.transcript.md").write_text("someone else's file")
        published, failed = core.publish(staged, [("a.json", self.media / "talk.transcript.json"), ("b.md", self.media / "talk.transcript.md")], replace=False)
        self.assertEqual(published, [str(self.media / "talk.transcript.json")])
        self.assertEqual(failed, [{"path": str(self.media / "talk.transcript.md"), "reason": "exists"}])
        self.assertEqual((self.media / "talk.transcript.md").read_text(), "someone else's file")


FAKE_WHISPER_CLI = r'''#!{python}
"""Stands in for whisper-cli: records its arguments and writes whisper.cpp's JSON shape."""
import json, sys
from pathlib import Path
args = sys.argv[1:]
if "--help" in args:
    sys.exit(0)
prefix = Path(args[args.index("-of") + 1])
Path(str(prefix) + ".json").write_text(json.dumps({{"result": {{"language": "en"}}, "transcription": [{{"offsets": {{"from": 500, "to": 1500}}, "text": " Native line."}}], "args": args}}))
print("ggml_metal_init: found device", file=sys.stderr)
print("whisper_print_timings:     load time =   250.00 ms", file=sys.stderr)
print("whisper_print_timings:    total time =  1250.00 ms", file=sys.stderr)
'''


class NativeEngine(Harness):
    def setUp(self):
        super().setUp()
        directory = self.state / "engines" / "whisper-cpp-1.9.5"
        (directory / "bin").mkdir(parents=True)
        cli = directory / "bin" / "whisper-cli"
        cli.write_text(FAKE_WHISPER_CLI.format(python=sys.executable))
        cli.chmod(0o755)
        (directory / "engine.json").write_text(json.dumps({"engine": "whisper-cpp-1.9.5", "lock_sha256": core.lock_digest("whisper-cpp"), "complete": True}))
        self.model = self.state / "models" / "example--whisper.cpp--ggml-test@0123456789ab"
        self.model.mkdir(parents=True)
        (self.model / "ggml-test.bin").write_bytes(b"weights")
        (self.model / "model.json").write_text(json.dumps({"repo": "example/whisper.cpp", "revision": "0" * 40, "format": "ggml", "complete": True, "files": [{"name": "ggml-test.bin", "size": 7, "verified_sha256": "x"}]}))

    def test_whisper_cpp_output_and_settings_are_translated(self):
        code, result, _ = self.transcribe("--start", "1", "--end", "3", "--engine", "whisper-cpp-1.9.5", "--model", self.model.name)
        self.assertEqual(result["status"], "transcribed", result)
        document = json.loads((self.media / "talk.transcript.json").read_text())
        self.assertEqual([(s["start"], s["end"], s["text"]) for s in document["segments"]], [(1.5, 2.5, "Native line.")])
        self.assertEqual((document["engine"]["id"], document["engine"]["device"]), ("whisper-cpp-1.9.5", "metal"))
        self.assertEqual((document["timing"]["engine_load_s"], document["timing"]["engine_inference_s"]), (0.25, 1.0))

    def test_whisper_cpp_flags_and_refusals(self):
        sys.path.insert(0, str(core.engine_source("whisper-cpp")))
        import runner
        self.assertEqual(runner.flags({"language": "en", "temperature": 0.0}), ["-l", "en", "-bs", "1", "-tp", "0.0", "-nf"])
        self.assertEqual(runner.flags({"temperature": [0.0, 0.2, 0.4], "condition_on_previous_text": False, "device": "cpu"})[2:], ["-bs", "1", "-tp", "0.0", "-tpi", "0.2", "-mc", "0", "-ng"])
        with self.assertRaises(SystemExit):
            runner.flags({"compression_ratio_threshold": 2.4})
        with self.assertRaises(SystemExit):
            runner.flags({"temperature": [0.0, 0.2, 0.5]})
        sys.path.remove(str(core.engine_source("whisper-cpp")))
        sys.modules.pop("runner", None)

    def test_model_format_must_match_the_engine(self):
        code, result, _ = self.transcribe("--start", "0", "--end", "1", "--engine", "whisper-cpp-1.9.5")
        self.assertEqual(result["status"], "model_engine_mismatch")


class Cleanup(Harness):
    def setup(self, *args):
        result = subprocess.run([sys.executable, str(SETUP), *args], env=self.env, capture_output=True, text=True, timeout=60)
        return json.loads(result.stdout)

    def test_only_runs_no_process_holds_are_removed(self):
        runs = core.private_dir(self.state / "runs")
        stale = core.private_dir(runs / "stale")
        (stale / "lock").write_text("")
        (stale / "audio.wav").write_text("left behind")
        live = core.private_dir(runs / "live")
        (live / "lock").write_text("")
        holder = subprocess.Popen([sys.executable, "-c", "import fcntl,sys,time;h=open(sys.argv[1],'a+');fcntl.flock(h,fcntl.LOCK_EX);print('held',flush=True);time.sleep(60)", str(live / "lock")], stdout=subprocess.PIPE, text=True)
        try:
            self.assertEqual(holder.stdout.readline().strip(), "held")
            core.private_dir(runs / "unlocked")
            (self.temp / "elsewhere").mkdir()
            (runs / "link").symlink_to(self.temp / "elsewhere")
            preview = self.setup("cleanup-runs")
            self.assertEqual([r["id"] for r in preview["eligible"]], ["stale"])
            states = {r["id"]: r["state"] for r in preview["kept"]}
            self.assertEqual(states, {"live": "active", "unlocked": "unknown", "link": "not_a_run"})
            done = self.setup("cleanup-runs", "--run", "stale", "--run", "live", "--run", "link", "--execute")
            self.assertEqual(done["outcomes"], {"stale": "removed", "live": "active", "link": "skipped"})
            self.assertTrue(live.is_dir() and (self.temp / "elsewhere").is_dir())
            self.assertFalse(stale.exists())
        finally:
            holder.kill()
            holder.wait()

    def test_settings_parse_json5_and_refuse_unknown_keys(self):
        core.config_path().write_text("// comment\n{engine: 'mlx-whisper-0.4.3', model: 'm', decoding: {temperature: 0,},}\n")
        self.assertEqual(core.load_settings()["decoding"], {"temperature": 0})
        core.config_path().write_text("{engine: 'e', model: 'm', speed: 'fast'}")
        with self.assertRaises(core.Refusal) as caught:
            core.load_settings()
        self.assertEqual(caught.exception.code, "invalid_settings")

    def test_configure_previews_and_binds_to_the_reviewed_file(self):
        preview = self.setup("configure", "--language", "default")
        self.assertEqual(preview["status"], "preview")
        self.assertIn("language: null", preview["replacement"])
        stale = self.setup("configure", "--language", "default", "--execute", "--expect", "0" * 64)
        self.assertEqual(stale["status"], "settings_changed")
        done = self.setup("configure", "--language", "default", "--execute", "--expect", preview["current_sha256"])
        self.assertEqual(done["status"], "configured")
        self.assertIsNone(core.load_settings()["language"])


class FlakyFiles(http.server.BaseHTTPRequestHandler):
    payload = os.urandom(300_000)
    cut = True

    def do_GET(self):
        data = self.payload
        start = 0
        if self.headers.get("Range"):
            start = int(self.headers["Range"].split("=")[1].rstrip("-"))
            self.send_response(206)
        else:
            self.send_response(200)
        self.send_header("Content-Length", str(len(data) - start))
        self.end_headers()
        if FlakyFiles.cut and start == 0:
            FlakyFiles.cut = False
            self.wfile.write(data[:100_000])
            self.wfile.flush()
            self.connection.shutdown(2)
            return
        self.wfile.write(data[start:])

    def log_message(self, *_):
        pass


class Downloads(Harness):
    def test_interrupted_download_resumes_and_verifies(self):
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), FlakyFiles)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        original = core.HF
        core.HF = f"http://127.0.0.1:{server.server_address[1]}"
        try:
            payload = FlakyFiles.payload
            plan = {"repo": "example/flaky", "revision": "a" * 40, "name": "example--flaky@aaaaaaaaaaaa", "format": "mlx", "files": [{"name": "weights.npz", "size": len(payload), "sha256": hashlib.sha256(payload).hexdigest(), "git_oid": None}], "bytes": len(payload)}
            with self.assertRaises(core.Refusal) as caught:
                core.fetch_model(json.loads(json.dumps(plan)), report=lambda _m: None)
            self.assertEqual(caught.exception.code, "download_interrupted")
            partial = self.state / "models" / "example--flaky@aaaaaaaaaaaa.partial"
            self.assertFalse((self.state / "models" / plan["name"]).exists())
            self.assertEqual((partial / "weights.npz.part").stat().st_size, 100_000)
            final = core.fetch_model(json.loads(json.dumps(plan)), report=lambda _m: None)
            self.assertEqual((final / "weights.npz").read_bytes(), payload)
            self.assertTrue(json.loads((final / "model.json").read_text())["complete"])
            self.assertFalse(partial.exists())
            bad = {**plan, "name": "example--bad@aaaaaaaaaaaa", "files": [{**plan["files"][0], "sha256": "0" * 64}]}
            with self.assertRaises(core.Refusal) as caught:
                core.fetch_model(bad, report=lambda _m: None)
            self.assertEqual(caught.exception.code, "download_mismatch")
            self.assertFalse((self.state / "models" / "example--bad@aaaaaaaaaaaa.partial" / "weights.npz").exists())
        finally:
            core.HF = original
            server.shutdown()


if __name__ == "__main__":
    unittest.main()

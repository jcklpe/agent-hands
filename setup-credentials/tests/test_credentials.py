import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout, redirect_stderr
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import credentials  # noqa: E402
import credentials_prompt as prompt  # noqa: E402
from credentials_core import CredentialError, Infisical, Keyring, Store, child_environment, load_config  # noqa: E402

MARKER = "synthetic-secret-7f3a"
SETTINGS = {"project_id": "proj-synthetic", "environment": "dev", "path": "/"}


class PasswordDeleteError(Exception):
    pass


class FakeKeyring:
    def __init__(self, values=None, broken=False):
        self.values = dict(values or {})
        self.broken = broken

    def _guard(self):
        if self.broken:
            raise RuntimeError("no backend")

    def get_password(self, service, name):
        self._guard()
        return self.values.get((service, name))

    def set_password(self, service, name, value):
        self._guard()
        self.values[(service, name)] = value

    def delete_password(self, service, name):
        self._guard()
        if (service, name) not in self.values:
            raise PasswordDeleteError("missing")
        del self.values[(service, name)]

    def get_keyring(self):
        return self


def fake_runner(stdout="", returncode=0, stderr="", raises=None):
    calls = []

    def run(command, **kwargs):
        calls.append(command)
        if raises:
            raise raises
        return subprocess.CompletedProcess(command, returncode, stdout, stderr)

    run.calls = calls
    return run


def infisical_with(value=None, **failure):
    if failure:
        runner = fake_runner(**failure)
    elif value is None:
        runner = fake_runner(json.dumps([{"secretKey": "TOKEN", "secretValue": "*not found*"}]))
    else:
        runner = fake_runner(json.dumps([{"secretKey": "TOKEN", "secretValue": value}]))
    return Infisical(SETTINGS, executable="/fake/infisical", runner=runner)


def store(infisical=None, keyring_values=None, broken=False, config=None):
    backend = FakeKeyring(keyring_values, broken)
    return Store(config or ({"infisical": SETTINGS} if infisical else {}), infisical=infisical, keyring_store=Keyring(backend)), backend


class LookupTests(unittest.TestCase):
    def test_keyring_only(self):
        s, _ = store(keyring_values={("agent-hands", "TOKEN"): MARKER})
        result = s.lookup("TOKEN")
        self.assertEqual((result.value, result.source), (MARKER, "keyring"))

    def test_keyring_only_missing(self):
        s, _ = store()
        self.assertEqual(s.lookup("TOKEN").source, "missing")

    def test_infisical_value_is_saved_as_backup(self):
        s, backend = store(infisical_with(MARKER))
        result = s.lookup("TOKEN")
        self.assertEqual((result.value, result.source), (MARKER, "infisical"))
        self.assertEqual(backend.values[("agent-hands", "TOKEN")], MARKER)

    def test_infisical_command_uses_settings_and_no_value_in_arguments(self):
        inf = infisical_with(MARKER)
        s, _ = store(inf)
        s.lookup("TOKEN")
        command = inf.runner.calls[0]
        self.assertEqual(command[:4], ["/fake/infisical", "secrets", "get", "TOKEN"])
        self.assertIn("proj-synthetic", command)
        self.assertNotIn(MARKER, " ".join(command))

    def test_unreachable_uses_backup_and_says_so(self):
        s, _ = store(infisical_with(returncode=1, stderr="network error"), {("agent-hands", "TOKEN"): MARKER})
        result = s.lookup("TOKEN")
        self.assertEqual((result.value, result.source), (MARKER, "keyring-backup"))
        self.assertTrue(result.notices and "out of date" in result.notices[0])

    def test_login_required_is_its_own_kind(self):
        s, _ = store(infisical_with(returncode=1, stderr="Please login to continue"))
        with self.assertRaises(CredentialError) as caught:
            s.lookup("TOKEN")
        self.assertEqual(caught.exception.kind, "infisical_login_required")

    def test_unreachable_without_backup_fails(self):
        s, _ = store(infisical_with(raises=subprocess.TimeoutExpired("infisical", 30)))
        with self.assertRaises(CredentialError) as caught:
            s.lookup("TOKEN")
        self.assertEqual(caught.exception.kind, "infisical_unavailable")

    def test_deleted_in_infisical_removes_backup(self):
        s, backend = store(infisical_with(None), {("agent-hands", "TOKEN"): MARKER})
        result = s.lookup("TOKEN")
        self.assertEqual((result.value, result.source), (None, "missing"))
        self.assertNotIn(("agent-hands", "TOKEN"), backend.values)

    def test_missing_in_both_is_quiet(self):
        s, _ = store(infisical_with(None))
        self.assertEqual(s.lookup("TOKEN").notices, [])

    def test_broken_keyring_still_returns_infisical_value(self):
        s, _ = store(infisical_with(MARKER), broken=True)
        result = s.lookup("TOKEN")
        self.assertEqual(result.value, MARKER)
        self.assertIn("No backup copy saved", result.notices[0])

    def test_unexpected_output_is_unavailable_not_a_value(self):
        s, _ = store(infisical_with(stdout="not json"))
        with self.assertRaises(CredentialError):
            s.lookup("TOKEN")

    def test_errors_never_carry_the_value(self):
        s, _ = store(infisical_with(returncode=1, stderr=MARKER))
        try:
            s.lookup("TOKEN")
        except CredentialError as error:
            self.assertNotIn(MARKER, str(error))

    def test_invalid_names_refused(self):
        s, _ = store()
        for bad in ("token", "A-B", "", "1ABC", "A B"):
            with self.assertRaises(CredentialError):
                s.lookup(bad)

    def test_save_local_refused_when_infisical_configured(self):
        s, _ = store(infisical_with(MARKER))
        with self.assertRaises(CredentialError) as caught:
            s.save_local("TOKEN", MARKER)
        self.assertEqual(caught.exception.kind, "use_infisical")


class ChildEnvironmentTests(unittest.TestCase):
    def test_injects_named_values(self):
        s, _ = store(keyring_values={("agent-hands", "TOKEN"): MARKER})
        env, reports = child_environment(s, ["TOKEN"], base={"PATH": "/bin"})
        self.assertEqual(env["TOKEN"], MARKER)
        self.assertNotIn(MARKER, json.dumps(reports))

    def test_missing_fails_before_launch(self):
        s, _ = store()
        with self.assertRaises(CredentialError) as caught:
            child_environment(s, ["TOKEN"], base={})
        self.assertEqual(caught.exception.kind, "credential_missing")


class ConfigTests(unittest.TestCase):
    def test_absent_file_means_keyring_only(self):
        self.assertEqual(load_config(Path("/nonexistent/settings.json")), {})

    def test_defaults_and_validation(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "settings.json"
            path.write_text(json.dumps({"infisical": {"project_id": "p"}}))
            self.assertEqual(load_config(path)["infisical"], {"project_id": "p", "environment": "dev", "path": "/"})
            path.write_text(json.dumps({"infisical": {}}))
            with self.assertRaises(CredentialError):
                load_config(path)


class PromptTests(unittest.TestCase):
    def test_macos_saves_without_returning_value(self):
        s, backend = store()
        outcome = prompt.prompt_and_save("TOKEN", s, platform="darwin", runner=fake_runner(MARKER + "\n"))
        self.assertEqual(outcome, "saved")
        self.assertEqual(backend.values[("agent-hands", "TOKEN")], MARKER)

    def test_macos_cancel(self):
        s, backend = store()
        outcome = prompt.prompt_and_save("TOKEN", s, platform="darwin", runner=fake_runner(returncode=1, stderr="User canceled. (-128)"))
        self.assertEqual(outcome, "cancelled")
        self.assertEqual(backend.values, {})

    def test_windows_cancel_and_save(self):
        s, backend = store()
        self.assertEqual(prompt.prompt_and_save("TOKEN", s, platform="win32", runner=fake_runner(returncode=3)), "cancelled")
        self.assertEqual(prompt.prompt_and_save("TOKEN", s, platform="win32", runner=fake_runner(MARKER)), "saved")
        self.assertEqual(backend.values[("agent-hands", "TOKEN")], MARKER)

    def test_prompt_refused_with_infisical(self):
        s, _ = store(infisical_with(MARKER))
        with self.assertRaises(CredentialError):
            prompt.prompt_and_save("TOKEN", s, platform="darwin", runner=fake_runner(MARKER))

    def test_terminal_prefix_choice(self):
        self.assertEqual(prompt.terminal_command({"terminal": ["tabby", "run"]}), ["tabby", "run"])
        self.assertEqual(prompt.terminal_command({}, which=lambda n: n == "gnome-terminal"), ["gnome-terminal", "--"])
        with self.assertRaises(CredentialError):
            prompt.terminal_command({}, which=lambda n: None)

    def test_terminal_child_saves_and_reports_outcome_only(self):
        s, backend = store()
        with tempfile.TemporaryDirectory() as directory:
            status = Path(directory) / "status"
            self.assertEqual(prompt.terminal_prompt_child("TOKEN", status, store=s, read=lambda: MARKER), 0)
            self.assertEqual(status.read_text(), "saved")
        self.assertEqual(backend.values[("agent-hands", "TOKEN")], MARKER)

    def test_terminal_parent_reads_outcome(self):
        launched = []

        def popen(command, **kwargs):
            launched.append(command)
            status = Path(command[command.index("--status-file") + 1])
            status.write_text("saved")

        outcome = prompt.ask_in_terminal("TOKEN", {"terminal": ["tabby", "run"]}, runner=popen, sleep=lambda s: None)
        self.assertEqual(outcome, "saved")
        self.assertEqual(launched[0][:2], ["tabby", "run"])
        self.assertIn("_terminal-prompt", launched[0])


class CommandTests(unittest.TestCase):
    def run_cli(self, argv, s):
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(credentials, "Store", return_value=s), redirect_stdout(out), redirect_stderr(err):
            code = credentials.main(argv)
        return code, out.getvalue(), err.getvalue()

    def test_check_reports_without_values(self):
        s, _ = store(infisical_with(returncode=1, stderr="offline"), {("agent-hands", "TOKEN"): MARKER})
        code, out, err = self.run_cli(["check", "TOKEN"], s)
        self.assertEqual(code, 0)
        self.assertNotIn(MARKER, out + err)
        self.assertEqual(json.loads(out)["credentials"][0]["source"], "keyring-backup")

    def test_run_passes_value_only_to_child(self):
        s, _ = store(keyring_values={("agent-hands", "TOKEN"): MARKER})
        child = [sys.executable, "-c", "import os,sys; sys.exit(0 if os.environ.get('TOKEN') == %r else 5)" % MARKER]
        code, out, err = self.run_cli(["run", "--name", "TOKEN", "--", *child], s)
        self.assertEqual(code, 0)
        self.assertNotIn(MARKER, out + err)

    def test_run_missing_fails_before_launch(self):
        s, _ = store()
        code, out, _ = self.run_cli(["run", "--name", "TOKEN", "--", "false"], s)
        self.assertEqual(code, 2)
        self.assertEqual(json.loads(out)["status"], "credential_missing")

    def test_configure_previews_then_saves_privately(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "config" / "settings.json"
            with mock.patch.dict(os.environ, {"AGENT_HANDS_CREDENTIALS_CONFIG": str(path)}):
                out = io.StringIO()
                with redirect_stdout(out):
                    credentials.main(["configure", "--project-id", "proj-synthetic"])
                self.assertEqual(json.loads(out.getvalue())["status"], "preview")
                self.assertFalse(path.exists())
                with redirect_stdout(io.StringIO()):
                    credentials.main(["configure", "--project-id", "proj-synthetic", "--execute"])
                self.assertEqual(json.loads(path.read_text())["infisical"]["project_id"], "proj-synthetic")
                self.assertEqual(path.stat().st_mode & 0o077, 0)


if __name__ == "__main__":
    unittest.main()

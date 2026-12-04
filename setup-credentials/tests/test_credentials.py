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

    def test_prompt_saves_to_infisical_when_configured(self):
        cli = StatefulInfisical()
        backend = FakeKeyring()
        s = Store({"infisical": SETTINGS}, infisical=Infisical(SETTINGS, executable="/fake/infisical", runner=cli), keyring_store=Keyring(backend))
        dialogs = []

        def dialog(command, **kwargs):
            dialogs.append(command)
            return subprocess.CompletedProcess(command, 0, MARKER + "\n", "")

        self.assertEqual(prompt.prompt_and_save("TOKEN", s, platform="darwin", runner=dialog), "saved")
        self.assertEqual(cli.values["TOKEN"], MARKER)
        self.assertEqual(backend.values[("agent-hands", "TOKEN")], MARKER)
        self.assertIn("to your Infisical project", " ".join(dialogs[0]))
        for command in cli.calls:
            self.assertNotIn(MARKER, " ".join(command))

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
        code, out, err = self.run_cli(["run", "--name", "TOKEN", "--", "false"], s)
        self.assertEqual(code, 2)
        self.assertEqual(out, "")
        self.assertEqual(json.loads(err)["status"], "credential_missing")

    def test_run_allow_missing_starts_with_what_exists(self):
        s, _ = store(keyring_values={("agent-hands", "TOKEN"): MARKER})
        child = [sys.executable, "-c", "import os,sys; sys.exit(0 if os.environ.get('TOKEN') == %r and 'OTHER' not in os.environ else 5)" % MARKER]
        code, out, err = self.run_cli(["run", "--allow-missing", "--name", "TOKEN", "--name", "OTHER", "--", *child], s)
        self.assertEqual(code, 0)
        self.assertNotIn(MARKER, out + err)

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


class StatefulInfisical:
    """A fake CLI holding secrets in memory; set reads the value from the @file the real CLI would read."""

    def __init__(self, values=None, fail_set=None, lose_writes=False):
        self.values = dict(values or {})
        self.fail_set = fail_set
        self.lose_writes = lose_writes
        self.calls = []
        self.files_seen = []

    def __call__(self, command, **kwargs):
        self.calls.append(command)
        if command[1:3] == ["secrets", "get"]:
            name = command[3]
            value = self.values.get(name, "*not found*")
            return subprocess.CompletedProcess(command, 0, json.dumps([{"secretKey": name, "secretValue": value}]), "")
        if command[1:3] == ["secrets", "set"]:
            if self.fail_set:
                return subprocess.CompletedProcess(command, 1, "", self.fail_set)
            name, _, reference = command[3].partition("=@")
            path = Path(reference)
            self.files_seen.append((path, path.stat().st_mode & 0o777, path.parent.stat().st_mode & 0o777))
            if not self.lose_writes:
                self.values[name] = path.read_text(encoding="utf-8")
            return subprocess.CompletedProcess(command, 0, "masked table", "")
        raise AssertionError(command)


class SyncTests(unittest.TestCase):
    def listing(self, rows, **failure):
        runner = fake_runner(**failure) if failure else fake_runner(json.dumps(rows))
        return Infisical(SETTINGS, executable="/fake/infisical", runner=runner)

    def test_copies_new_and_changed_keys_and_skips_bad_names(self):
        rows = [{"secretKey": "NEW_TOKEN", "secretValue": MARKER}, {"secretKey": "SAME", "secretValue": "same"},
                {"secretKey": "CHANGED", "secretValue": MARKER + "2"}, {"secretKey": "lower-case", "secretValue": "x"}]
        inf = self.listing(rows)
        s, backend = store(inf, {("agent-hands", "SAME"): "same", ("agent-hands", "CHANGED"): "old"})
        report = s.sync()
        self.assertEqual(report, {"copied": ["CHANGED", "NEW_TOKEN"], "already_current": ["SAME"], "skipped_names": ["lower-case"], "settings_entries": []})
        self.assertEqual(backend.values[("agent-hands", "NEW_TOKEN")], MARKER)
        self.assertEqual(backend.values[("agent-hands", "CHANGED")], MARKER + "2")
        self.assertNotIn(("agent-hands", "lower-case"), backend.values)
        self.assertEqual(inf.runner.calls[0][1:4], ["secrets", "--output", "json"])

    def test_unavailable_and_unconfigured(self):
        s, _ = store(self.listing(None, returncode=1, stderr="Please login"))
        with self.assertRaises(CredentialError) as caught:
            s.sync()
        self.assertEqual(caught.exception.kind, "infisical_login_required")
        s, _ = store()
        with self.assertRaises(CredentialError) as caught:
            s.sync()
        self.assertEqual(caught.exception.kind, "not_configured")

    def test_cli_reports_names_only(self):
        s, _ = store(self.listing([{"secretKey": "TOKEN", "secretValue": MARKER}]))
        out = io.StringIO()
        with mock.patch.object(credentials, "Store", return_value=s), redirect_stdout(out):
            self.assertEqual(credentials.main(["sync"]), 0)
        self.assertNotIn(MARKER, out.getvalue())
        self.assertEqual(json.loads(out.getvalue())["copied"], ["TOKEN"])


class SaveTests(unittest.TestCase):
    def infisical_store(self, cli, keyring_values=None, broken=False):
        backend = FakeKeyring(keyring_values, broken)
        inf = Infisical(SETTINGS, executable="/fake/infisical", runner=cli)
        return Store({"infisical": SETTINGS}, infisical=inf, keyring_store=Keyring(backend)), backend

    def test_save_to_infisical_through_a_private_file_and_back_up(self):
        cli = StatefulInfisical()
        s, backend = self.infisical_store(cli)
        self.assertEqual(s.save("TOKEN", MARKER), [])
        self.assertEqual(cli.values["TOKEN"], MARKER)
        self.assertEqual(backend.values[("agent-hands", "TOKEN")], MARKER)
        path, file_mode, dir_mode = cli.files_seen[0]
        self.assertEqual((file_mode, dir_mode), (0o600, 0o700))
        self.assertFalse(path.exists())
        self.assertFalse(path.parent.exists())
        for command in cli.calls:
            self.assertNotIn(MARKER, " ".join(command))
        self.assertIn("proj-synthetic", cli.calls[0])

    def test_value_is_written_exactly(self):
        cli = StatefulInfisical()
        s, _ = self.infisical_store(cli)
        tricky = "a=b @c \'quote\" #x\n"
        s.save("TOKEN", tricky)
        self.assertEqual(cli.values["TOKEN"], tricky)

    def test_failed_write_changes_neither_store(self):
        cli = StatefulInfisical({"TOKEN": "old"}, fail_set="server error")
        s, backend = self.infisical_store(cli, {("agent-hands", "TOKEN"): "old"})
        with self.assertRaises(CredentialError) as caught:
            s.save("TOKEN", MARKER)
        self.assertEqual(caught.exception.kind, "infisical_write_failed")
        self.assertEqual(backend.values[("agent-hands", "TOKEN")], "old")
        self.assertFalse(cli.files_seen)

    def test_login_required_on_write(self):
        s, _ = self.infisical_store(StatefulInfisical(fail_set="please login"))
        with self.assertRaises(CredentialError) as caught:
            s.save("TOKEN", MARKER)
        self.assertEqual(caught.exception.kind, "infisical_login_required")

    def test_write_that_does_not_read_back_is_unverified(self):
        s, backend = self.infisical_store(StatefulInfisical(lose_writes=True))
        with self.assertRaises(CredentialError) as caught:
            s.save("TOKEN", MARKER)
        self.assertEqual(caught.exception.kind, "save_unverified")
        self.assertEqual(backend.values, {})

    def test_timeout_is_uncertain_and_cleans_up(self):
        seen = []

        def slow(command, **kwargs):
            seen.append(Path(command[3].partition("=@")[2]))
            raise subprocess.TimeoutExpired("infisical", 30)

        s, _ = self.infisical_store(slow)
        with self.assertRaises(CredentialError) as caught:
            s.save("TOKEN", MARKER)
        self.assertEqual(caught.exception.kind, "infisical_write_uncertain")
        self.assertFalse(seen[0].parent.exists())

    def test_broken_backup_is_a_notice_not_a_failure(self):
        cli = StatefulInfisical()
        s, _ = self.infisical_store(cli, broken=True)
        notices = s.save("TOKEN", MARKER)
        self.assertEqual(cli.values["TOKEN"], MARKER)
        self.assertIn("No backup copy saved", notices[0])

    def test_keyring_only_save(self):
        s, backend = store()
        self.assertEqual(s.save("TOKEN", MARKER), [])
        self.assertEqual(backend.values[("agent-hands", "TOKEN")], MARKER)

    def test_empty_value_refused(self):
        s, _ = store()
        with self.assertRaises(CredentialError):
            s.save("TOKEN", "")


class MigrateTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.env = Path(directory.name) / ".env"
        self.env.write_text(f"# keep me\nPROVIDER_TOKEN=\"{MARKER}\"\nexport PROVIDER_KEY={MARKER}-key\nPROVIDER_PATH=/not/secret\n")
        self.env.chmod(0o600)
        self.cli = StatefulInfisical()
        self.backend = FakeKeyring()
        self.store = Store({"infisical": SETTINGS}, infisical=Infisical(SETTINGS, executable="/fake/infisical", runner=self.cli), keyring_store=Keyring(self.backend))

    def migrate(self, *extra):
        out = io.StringIO()
        with mock.patch.object(credentials, "Store", return_value=self.store), redirect_stdout(out):
            code = credentials.main(["migrate", "--env-file", str(self.env), "--name", "PROVIDER_TOKEN", "--name", "PROVIDER_KEY", *extra])
        self.assertNotIn(MARKER, out.getvalue())
        return code, json.loads(out.getvalue())

    def test_preview_changes_nothing(self):
        before = self.env.read_text()
        code, report = self.migrate()
        self.assertEqual((code, report["status"]), (0, "preview"))
        self.assertEqual([row["store"] for row in report["credentials"]], ["absent", "absent"])
        self.assertEqual(self.env.read_text(), before)
        self.assertEqual(self.cli.values, {})

    def test_execute_saves_and_verifies_then_remove_deletes_only_moved_lines(self):
        before = self.env.read_text()
        code, report = self.migrate("--execute")
        self.assertEqual((code, report["status"]), (0, "saved"))
        self.assertEqual(self.cli.values, {"PROVIDER_TOKEN": MARKER, "PROVIDER_KEY": MARKER + "-key"})
        self.assertEqual(self.env.read_text(), before)
        code, report = self.migrate("--execute", "--remove")
        self.assertEqual((code, report["status"], report["lines_removed"]), (0, "moved", 2))
        self.assertEqual(self.env.read_text(), "# keep me\nPROVIDER_PATH=/not/secret\n")
        self.assertEqual(self.env.stat().st_mode & 0o777, 0o600)
        self.assertEqual(len([c for c in self.cli.calls if c[1:3] == ["secrets", "set"]]), 2)

    def test_unverified_write_keeps_the_file(self):
        self.cli.lose_writes = True
        before = self.env.read_text()
        code, report = self.migrate("--execute", "--remove")
        self.assertEqual((code, report["status"]), (2, "save_unverified"))
        self.assertEqual(self.env.read_text(), before)

    def test_duplicate_assignment_is_refused(self):
        self.env.write_text(self.env.read_text() + "PROVIDER_TOKEN=other\n")
        code, report = self.migrate("--execute", "--remove")
        self.assertEqual((code, report["status"]), (2, "refused"))
        self.assertEqual(self.cli.values, {})

    def test_store_outage_is_refused(self):
        self.cli.values = {}
        self.store.infisical.runner = fake_runner(returncode=1, stderr="network down")
        code, report = self.migrate("--execute", "--remove")
        self.assertEqual((code, report["status"]), (2, "refused"))
        self.assertIn("PROVIDER_TOKEN", self.env.read_text())


class ReexecTests(unittest.TestCase):
    def test_python_reexec_builds_a_value_free_command(self):
        from credentials_core import FILLED_MARKER, reexec_with
        with mock.patch.dict(os.environ, {}, clear=False), mock.patch("credentials_core.shutil.which", return_value="/fake/uv"), mock.patch("credentials_core.os.execve") as execve:
            os.environ.pop(FILLED_MARKER, None)
            reexec_with(["PROVIDER_TOKEN"], argv=["tool.py", "whoami"])
        path, command, env = execve.call_args.args
        self.assertEqual(path, "/fake/uv")
        self.assertEqual(command[command.index("run", 3):command.index("--", 3) + 1], ["run", "--allow-missing", "--name", "PROVIDER_TOKEN", "--"])
        self.assertEqual(command[-2:], ["tool.py", "whoami"])
        self.assertEqual(env[FILLED_MARKER], "1")

    def test_python_reexec_runs_once(self):
        from credentials_core import FILLED_MARKER, reexec_with
        with mock.patch.dict(os.environ, {FILLED_MARKER: "1"}), mock.patch("credentials_core.os.execve") as execve:
            reexec_with(["PROVIDER_TOKEN"])
        execve.assert_not_called()

    def bash(self, script, env):
        helper = Path(__file__).resolve().parents[1] / "scripts" / "credentials.sh"
        return subprocess.run(["bash", "-c", f". {helper}; {script}"], capture_output=True, text=True, env=env, timeout=30)

    def test_bash_helper(self):
        with tempfile.TemporaryDirectory() as directory:
            fake = Path(directory) / "uv"
            fake.write_text("#!/bin/sh\necho \"FILLED=$AGENT_HANDS_CREDENTIALS_FILLED ARGS=$*\"\n")
            fake.chmod(0o755)
            base = {"PATH": f"{directory}:/usr/bin:/bin"}
            done = self.bash('agent_hands_credentials_reexec PROVIDER_TOKEN PROVIDER_KEY -- tool arg; echo continued', {**base, "PROVIDER_KEY": "set"})
            self.assertIn("FILLED=1", done.stdout)
            self.assertIn("run --allow-missing --name PROVIDER_TOKEN -- tool arg", done.stdout)
            self.assertNotIn("PROVIDER_KEY", done.stdout)
            self.assertNotIn("continued", done.stdout)
            done = self.bash('agent_hands_credentials_reexec PROVIDER_TOKEN -- tool; echo continued', {**base, "PROVIDER_TOKEN": "set"})
            self.assertEqual(done.stdout.strip(), "continued")
            done = self.bash('agent_hands_credentials_reexec PROVIDER_TOKEN -- tool; echo continued', {**base, "AGENT_HANDS_CREDENTIALS_FILLED": "1"})
            self.assertEqual(done.stdout.strip(), "continued")


if __name__ == "__main__":
    unittest.main()

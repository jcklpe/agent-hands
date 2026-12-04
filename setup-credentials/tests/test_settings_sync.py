"""Settings sync against a fake Infisical and a temporary state folder; no real store or settings are touched."""
import contextlib
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import credentials  # noqa: E402
import credentials_core  # noqa: E402
import settings_sync  # noqa: E402
from credentials_core import CredentialError  # noqa: E402

CONFIG = {"infisical": {"project_id": "synthetic-project", "environment": "dev", "path": "/"}}


class FakeInfisical:
    def __init__(self):
        self.values = {}
        self.sets = []

    def get(self, name):
        return self.values.get(name)

    def set(self, name, value):
        self.sets.append(name)
        self.values[name] = value


class SettingsTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        patcher = patch.dict(os.environ, {"AGENT_HANDS_STATE_DIR": str(self.root)})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.remote = FakeInfisical()

    def settings(self, machine=None):
        config = dict(CONFIG, **({"machine": machine} if machine else {}))
        return settings_sync.Settings(config, infisical=self.remote)

    def write(self, relative, text):
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def test_push_previews_then_stores_and_reads_back(self):
        self.write("trello/config/.env", "TRELLO_BOARD_IDS=synthetic-board\n")
        preview = self.settings().push("trello")
        self.assertEqual(preview["status"], "preview")
        self.assertEqual(self.remote.sets, [])
        done = self.settings().push("trello", execute=True)
        self.assertEqual(done["status"], "stored")
        self.assertEqual(done["entry"], "AGENT_HANDS_SETTINGS_TRELLO")
        stored = json.loads(self.remote.values["AGENT_HANDS_SETTINGS_TRELLO"])
        self.assertEqual(stored, {"version": 1, "files": {"config/.env": "TRELLO_BOARD_IDS=synthetic-board\n"}})
        self.assertNotIn("\n", self.remote.values["AGENT_HANDS_SETTINGS_TRELLO"])
        self.assertEqual(self.settings().state("trello", settings_sync.load_record())["status"], "current")

    def test_pull_writes_files_on_a_new_machine_owner_only(self):
        self.remote.values["AGENT_HANDS_SETTINGS_SLACK"] = settings_sync.encode({"config/.env": "SLACK_ACCOUNTS_PATH=slack-accounts.json\n", "config/slack-accounts.json": "{}\n"})
        self.assertEqual(self.settings().pull("slack")["status"], "preview")
        self.assertFalse((self.root / "slack").exists())
        self.assertEqual(self.settings().pull("slack", execute=True)["status"], "written")
        path = self.root / "slack/config/slack-accounts.json"
        self.assertEqual(path.read_text(), "{}\n")
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        self.assertEqual(self.settings().state("slack", settings_sync.load_record())["status"], "current")

    def test_status_follows_which_side_changed(self):
        self.write("odoo/config/.env", "ODOO_MIN_REQUEST_INTERVAL_SECONDS=5\n")
        self.settings().push("odoo", execute=True)
        self.write("odoo/config/.env", "ODOO_MIN_REQUEST_INTERVAL_SECONDS=9\n")
        self.assertEqual(self.settings().state("odoo", settings_sync.load_record())["status"], "local_changed")
        self.settings().push("odoo", execute=True)
        self.remote.values["AGENT_HANDS_SETTINGS_ODOO"] = settings_sync.encode({"config/.env": "ODOO_MIN_REQUEST_INTERVAL_SECONDS=2\n"})
        self.assertEqual(self.settings().state("odoo", settings_sync.load_record())["status"], "stored_changed")
        self.write("odoo/config/.env", "ODOO_MIN_REQUEST_INTERVAL_SECONDS=7\n")
        self.assertEqual(self.settings().state("odoo", settings_sync.load_record())["status"], "both_changed")

    def test_neither_side_is_overwritten_after_both_changed_without_replace(self):
        self.write("trello/config/.env", "TRELLO_BOARD_IDS=a\n")
        self.settings().push("trello", execute=True)
        self.remote.values["AGENT_HANDS_SETTINGS_TRELLO"] = settings_sync.encode({"config/.env": "TRELLO_BOARD_IDS=b\n"})
        self.write("trello/config/.env", "TRELLO_BOARD_IDS=c\n")
        with self.assertRaises(CredentialError) as pushed:
            self.settings().push("trello", execute=True)
        self.assertEqual(pushed.exception.kind, "stored_changed")
        with self.assertRaises(CredentialError) as pulled:
            self.settings().pull("trello", execute=True)
        self.assertEqual(pulled.exception.kind, "local_changed")
        self.assertEqual((self.root / "trello/config/.env").read_text(), "TRELLO_BOARD_IDS=c\n")
        self.settings().pull("trello", execute=True, replace=True)
        self.assertEqual((self.root / "trello/config/.env").read_text(), "TRELLO_BOARD_IDS=b\n")

    def test_first_sync_of_two_different_copies_needs_replace(self):
        self.write("trello/config/.env", "TRELLO_BOARD_IDS=local\n")
        self.remote.values["AGENT_HANDS_SETTINGS_TRELLO"] = settings_sync.encode({"config/.env": "TRELLO_BOARD_IDS=stored\n"})
        self.assertEqual(self.settings().state("trello", {})["status"], "differs")
        with self.assertRaises(CredentialError):
            self.settings().push("trello", execute=True)
        with self.assertRaises(CredentialError):
            self.settings().pull("trello", execute=True)

    def test_machine_variant_wins_on_that_machine_only(self):
        self.write("workday/config/account.json", '{"browser": "everyday"}\n')
        self.settings("desktop").push("workday", this_machine=True, execute=True)
        self.assertIn("AGENT_HANDS_SETTINGS_WORKDAY__DESKTOP", self.remote.values)
        self.assertNotIn("AGENT_HANDS_SETTINGS_WORKDAY", self.remote.values)
        self.remote.values["AGENT_HANDS_SETTINGS_WORKDAY"] = settings_sync.encode({"config/account.json": '{"browser": "own"}\n'})
        self.assertEqual(self.settings("desktop").remote("workday")[0], "AGENT_HANDS_SETTINGS_WORKDAY__DESKTOP")
        self.assertEqual(self.settings("laptop").remote("workday")[0], "AGENT_HANDS_SETTINGS_WORKDAY")
        self.assertEqual(self.settings().remote("workday")[0], "AGENT_HANDS_SETTINGS_WORKDAY")

    def test_machine_variant_needs_a_machine_name(self):
        self.write("trello/config/.env", "TRELLO_BOARD_IDS=a\n")
        with self.assertRaises(CredentialError) as caught:
            self.settings().push("trello", this_machine=True)
        self.assertEqual(caught.exception.kind, "no_machine")
        with self.assertRaises(CredentialError):
            settings_sync.check_machine("Not A Name")

    def test_a_key_in_a_settings_file_is_refused_before_storing(self):
        self.write("trello/config/.env", "TRELLO_BOARD_IDS=a\nTRELLO_TOKEN=synthetic-secret\n")
        with self.assertRaises(CredentialError) as caught:
            self.settings().push("trello", execute=True)
        self.assertEqual(caught.exception.kind, "secret_in_settings")
        self.assertNotIn("synthetic-secret", str(caught.exception))
        self.assertEqual(self.remote.sets, [])
        self.write("trello/config/.env", "TRELLO_BOARD_IDS=a\n# TRELLO_TOKEN=\nCANVAS_TOKEN_EXAMPLE=\n")
        self.assertEqual(self.settings().push("trello")["status"], "preview")

    def test_stored_bundle_naming_other_files_is_refused(self):
        self.remote.values["AGENT_HANDS_SETTINGS_GOOGLE"] = settings_sync.encode({"config/google-personal-token.json": "{}"})
        with self.assertRaises(CredentialError) as caught:
            self.settings().pull("google", execute=True)
        self.assertEqual(caught.exception.kind, "settings_invalid")
        self.assertFalse((self.root / "google").exists())

    def test_only_listed_files_travel(self):
        self.write("google/config/google-accounts.json", "{}\n")
        self.write("google/config/google-personal-token.json", '{"access_token": "synthetic"}\n')
        self.write("google/config/google-credentials.json", "{}\n")
        self.assertEqual(sorted(settings_sync.local_bundle("google")), ["config/google-accounts.json"])

    def test_settings_need_infisical(self):
        with self.assertRaises(CredentialError) as caught:
            settings_sync.Settings({})
        self.assertEqual(caught.exception.kind, "not_configured")

    def test_command_output_names_files_but_not_contents(self):
        self.write("trello/config/.env", "TRELLO_BOARD_IDS=synthetic-marker-board\n")
        with patch.object(credentials, "load_config", return_value=CONFIG), patch.object(settings_sync, "Infisical", return_value=self.remote):
            for argv in (["settings", "push", "trello", "--execute"], ["settings", "status"], ["settings", "pull", "all"]):
                with contextlib.redirect_stdout(io.StringIO()) as output:
                    code = credentials.main(argv)
                self.assertEqual(code, 0, output.getvalue())
                self.assertNotIn("synthetic-marker-board", output.getvalue())
        report = json.loads(output.getvalue())
        statuses = {row["tool"]: row["status"] for row in report["tools"]}
        self.assertEqual(statuses["trello"], "preview")
        self.assertEqual(statuses["canvas"], "not_stored")


class SyncSkipsSettingsTests(unittest.TestCase):
    def test_sync_leaves_settings_bundles_out_of_the_backup(self):
        class Listing:
            def list(self):
                return {"TRELLO_TOKEN": "synthetic", "AGENT_HANDS_SETTINGS_TRELLO": "{}"}

        class Memory:
            def __init__(self):
                self.values = {}

            def get(self, name):
                return self.values.get(name)

            def set(self, name, value):
                self.values[name] = value

        backup = Memory()
        store = credentials_core.Store(config=CONFIG, infisical=Listing(), keyring_store=backup)
        report = store.sync()
        self.assertEqual(report["copied"], ["TRELLO_TOKEN"])
        self.assertEqual(report["settings_entries"], ["AGENT_HANDS_SETTINGS_TRELLO"])
        self.assertNotIn("AGENT_HANDS_SETTINGS_TRELLO", backup.values)


class ConfigureMachineTests(unittest.TestCase):
    def test_machine_name_saves_without_touching_infisical_settings(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "settings.json"
            path.write_text(json.dumps(CONFIG))
            with patch.dict(os.environ, {"AGENT_HANDS_CREDENTIALS_CONFIG": str(path)}), contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(credentials.main(["configure", "--machine", "laptop", "--execute"]), 0)
            saved = json.loads(path.read_text())
            self.assertEqual(saved["machine"], "laptop")
            self.assertEqual(saved["infisical"], CONFIG["infisical"])


if __name__ == "__main__":
    unittest.main()

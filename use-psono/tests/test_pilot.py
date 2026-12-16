import copy
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest
from uuid import uuid4

from nacl.exceptions import BadSignatureError
from nacl.public import Box, PrivateKey, PublicKey
from nacl.secret import SecretBox
from nacl.signing import SigningKey

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))

from psono_api import Refused, decrypt, open_share, pinned_share
from psono_broker import Broker, edit_login_username
from psono_inventory import preview, project


def wrap(box, plaintext, data="data", nonce="data_nonce"):
    message = box.encrypt(plaintext)
    return {data: message.ciphertext.hex(), nonce: message.nonce.hex()}


class PilotTest(unittest.TestCase):
    def setUp(self):
        self.item, self.folder, self.child_share, self.deleted = (str(uuid4()) for _ in range(4))
        self.tree = {
            "folders": [
                {"id": self.folder, "name": "Destination", "secret_key": "folder-key"},
                {"id": self.child_share, "share_id": str(uuid4()), "items": [{"id": str(uuid4())}]},
            ],
            "items": [
                {"id": self.item, "name": "Sensitive label", "secret_id": str(uuid4()),
                 "secret_key": "entry-key", "type": "raw-unknown-type", "urlfilter": "private-url",
                 "notes": "private note", "password": "secret value"},
                {"id": self.deleted, "deleted": True, "secret_id": str(uuid4())},
            ],
        }

    def test_projection_and_move_plan(self):
        rows = project(self.tree, b"k" * 32, {"Destination": "Verified folder label"})
        self.assertEqual(len(rows), 2)
        entry = next(row for row in rows.values() if row["kind"] == "entry")
        folder = next(row for row in rows.values() if row["kind"] == "folder")
        self.assertEqual(folder["label"], "Verified folder label")
        serialized = json.dumps(rows)
        for value in (self.item, self.folder, self.child_share, self.deleted, "Sensitive label",
                      "entry-key", "folder-key", "raw-unknown-type", "private-url", "private note", "secret value"):
            self.assertNotIn(value, serialized)
        self.assertEqual(preview(rows, entry["handle"], folder["handle"]), {
            "operation": "move-entry", "preview": True, "item": entry["handle"],
            "from": "root", "to": folder["handle"],
        })
        for source, target in ((entry["handle"], self.child_share), (folder["handle"], "root"),
                               (entry["handle"], "root"), (entry["handle"], entry["handle"])):
            with self.assertRaises(Refused):
                preview(rows, source, target)

    def test_encrypted_protocol_rejects_broad_keys_and_untrusted_responses(self):
        server_signer = SigningKey.generate()
        client_signer = SigningKey.generate()
        share_id, datastore_id = str(uuid4()), str(uuid4())
        config = {
            "username": "pilot@example.invalid",
            "server_verify_key": bytes(server_signer.verify_key).hex(),
            "datastore_id": datastore_id,
            "share_id": share_id,
        }
        api_box, user_box, datastore_box, share_box, transport = (SecretBox(bytes([i]) * 32) for i in range(5))
        credentials = {
            "id": str(uuid4()),
            "private_key": bytes(client_signer).hex(),
            "secret_key": api_box.encode().hex(),
        }
        flags = {
            "api_key_read": True, "api_key_write": False, "api_key_restrict_to_secrets": False,
            "api_key_allow_insecure_access": False, "api_key_allow_api_key_management": False,
            "api_key_allow_admin_access": False, "api_key_allow_recovery_access": False,
            "api_key_allow_emergency_access": False,
        }
        requested = []
        wrong_share = False
        stored_tree = copy.deepcopy(self.tree)
        revision = "2026-01-01T12:00:00Z"
        secret_id = self.tree["items"][0]["secret_id"]
        secret_box = SecretBox(bytes([5]) * 32)
        secret_revision = revision
        login_link_id = str(uuid4())
        login_link_write = False
        linked_login = None
        stored_secret = {
            "website_password_username": "before@example.invalid",
            "website_password_password": "synthetic password",
            "website_password_notes": "synthetic notes",
        }

        def send(path, *, payload=None, token=None, method=None):
            nonlocal stored_tree, revision, stored_secret, secret_revision
            requested.append(path)
            if path == "/api-key/login/":
                client_signer.verify_key.verify(payload["info"].encode(), bytes.fromhex(payload["signature"]))
                request = json.loads(payload["info"])
                self.assertEqual(request["api_key_id"], credentials["id"])
                private = PrivateKey.generate()
                public = PublicKey(bytes.fromhex(request["session_public_key"]))
                session = wrap(Box(private, public), json.dumps({
                    **flags, "token": "mock-token", "session_secret_key": transport.encode().hex(),
                    "user": {"username": config["username"],
                             **wrap(api_box, user_box.encode().hex().encode(), "secret_key", "secret_key_nonce")},
                }).encode(), "login_info", "login_info_nonce")
                return {
                    **session, "server_session_public_key": bytes(private.public_key).hex(),
                    "login_info_signature": server_signer.sign(session["login_info"].encode()).signature.hex(),
                }
            self.assertEqual(token, "mock-token")
            if method == "POST":
                self.assertEqual(path, "/secret/")
                update = json.loads(decrypt(transport.encode(), payload["text"], payload["nonce"]))
                self.assertEqual(set(update), {"secret_id", "old_write_date", "data", "data_nonce"})
                self.assertEqual(update["secret_id"], secret_id)
                self.assertEqual(update["old_write_date"], secret_revision)
                stored_secret = json.loads(decrypt(secret_box.encode(), update["data"], update["data_nonce"]))
                secret_revision = "2026-01-01T12:02:00Z"
                return wrap(transport, json.dumps({"write_date": secret_revision}).encode(), "text", "nonce")
            if method == "PUT":
                self.assertEqual(path, "/share/")
                update = json.loads(decrypt(transport.encode(), payload["text"], payload["nonce"]))
                self.assertEqual(update["share_id"], share_id)
                self.assertEqual(update["old_write_date"], revision)
                stored_tree = json.loads(decrypt(share_box.encode(), update["data"], update["data_nonce"]))
                revision = "2026-01-01T12:01:00Z"
                return wrap(transport, json.dumps({"write_date": revision}).encode(), "text", "nonce")
            self.assertIsNone(payload)
            if path == f"/datastore/{datastore_id}/":
                inner = {
                    **wrap(user_box, datastore_box.encode().hex().encode(), "secret_key", "secret_key_nonce"),
                    **wrap(datastore_box, json.dumps({"folders": [{
                        "share_id": share_id, "share_secret_key": share_box.encode().hex(),
                    }]}).encode()),
                }
            elif path == f"/share/{share_id}/":
                inner = {"id": str(uuid4()) if wrong_share else share_id,
                         "rights": {"write": flags["api_key_write"]}, "write_date": revision,
                         **wrap(share_box, json.dumps(stored_tree).encode())}
            elif path == f"/share/{login_link_id}/":
                inner = {"id": login_link_id, "rights": {"write": login_link_write},
                         **wrap(share_box, json.dumps(linked_login).encode())}
            elif path == f"/secret/{secret_id}/":
                inner = {
                    "write_date": secret_revision,
                    **wrap(secret_box, json.dumps(stored_secret).encode()),
                }
            else:
                self.fail("Unexpected API route")
            return wrap(transport, json.dumps(inner).encode(), "text", "nonce")

        self.assertEqual(open_share(config, credentials, send), self.tree)
        self.assertEqual(requested, ["/api-key/login/", f"/datastore/{datastore_id}/", f"/share/{share_id}/"])
        wrong_share = True
        with self.assertRaisesRegex(Refused, "different share"):
            open_share(config, credentials, send)
        flags["api_key_write"] = True
        wrong_share = False
        requested.clear()
        reader, disabled_save = pinned_share(config, credentials, send)
        readable_tree, readable_revision = reader()
        with self.assertRaisesRegex(Refused, "can only read"):
            disabled_save(readable_tree, readable_revision)
        self.assertEqual(requested, ["/api-key/login/", f"/datastore/{datastore_id}/", f"/share/{share_id}/"])
        with self.assertRaisesRegex(Refused, "disposable"):
            pinned_share(config, credentials, send, writable=True)
        config["disposable_share"] = True
        snapshot, save = pinned_share(config, credentials, send, writable=True)
        content, before = snapshot()
        content["folders"][0]["items"] = [content["items"].pop(0)]
        written = save(content, before)
        self.assertEqual(snapshot(), (content, written))
        stored_tree["folders"][0]["items"][0].update(
            type="website_password", secret_key=secret_box.encode().hex()
        )
        exact = (config, credentials, "Sensitive label", "before@example.invalid", "after@example.invalid")
        requested.clear()
        message = edit_login_username(*exact, send=send)
        self.assertIn("No write sent", message)
        self.assertNotIn("/secret/", requested)
        with self.assertRaisesRegex(Refused, "differs"):
            edit_login_username(*exact[:3], "incorrect", exact[4], execute=True, send=send)
        self.assertNotIn("/secret/", requested)
        original = stored_secret.copy()
        message = edit_login_username(*exact, execute=True, send=send)
        self.assertEqual(stored_secret, {**original, "website_password_username": exact[4]})
        self.assertEqual(requested.count("/secret/"), 1)
        self.assertIn("Verified", message)
        self.assertNotIn(original["website_password_password"], message)
        self.assertNotIn(original["website_password_notes"], message)
        self.assertIn("already", edit_login_username(*exact, execute=True, send=send))
        self.assertEqual(requested.count("/secret/"), 1)
        linked_login = stored_tree["folders"][0]["items"][0]
        stored_tree["folders"][0]["items"][0] = {
            "id": self.item, "name": linked_login["name"], "share_id": login_link_id,
            "share_secret_key": share_box.encode().hex(),
        }
        with self.assertRaisesRegex(Refused, "needs Write"):
            edit_login_username(*exact[:3], exact[4], exact[3], execute=True, send=send)
        self.assertEqual(requested.count("/secret/"), 1)
        login_link_write = True
        self.assertIn("Verified", edit_login_username(*exact[:3], exact[4], exact[3], execute=True, send=send))
        self.assertEqual(stored_secret, original)
        self.assertEqual(requested.count("/secret/"), 2)
        config["server_verify_key"] = bytes(SigningKey.generate().verify_key).hex()
        with self.assertRaises(BadSignatureError):
            open_share(config, credentials, send)


    def test_apply_uses_reviewed_preview_once_and_verifies_readback(self):
        state = copy.deepcopy(self.tree)
        revision = "one"
        attempts = []

        def snapshot():
            return copy.deepcopy(state), revision

        def save(tree, old_revision):
            nonlocal state, revision
            self.assertEqual(old_revision, revision)
            attempts.append(old_revision)
            state, revision = copy.deepcopy(tree), "three"
            return revision

        with tempfile.TemporaryDirectory(dir="/tmp") as folder:
            path = str(Path(folder) / "write.sock")
            with Broker(path, None, {}, writable_share=lambda: (snapshot, save)) as broker:
                inventory = broker.dispatch({"operation": "inventory"})["entries"]
                item = next(row["handle"] for row in inventory if row["kind"] == "entry")
                destination = next(row["handle"] for row in inventory if row["kind"] == "folder")
                request = {"operation": "preview-move", "item": item, "destination": destination}
                old = broker.dispatch(request)
                revision = "two"
                with self.assertRaisesRegex(Refused, "Refresh inventory"):
                    broker.dispatch({"operation": "apply-move", "expect": old["approval"]})
                self.assertEqual(attempts, [])
                broker.dispatch({"operation": "inventory"})
                plan = broker.dispatch(request)
                action = {"operation": "apply-move", "expect": plan["approval"]}
                with self.assertRaisesRegex(Refused, "current reviewed preview"):
                    broker.dispatch({**action, "expect": "wrong"})
                self.assertEqual(attempts, [])
                self.assertTrue(broker.dispatch(action)["verified"])
                self.assertEqual(state["folders"][0]["items"], [self.tree["items"][0]])
                self.assertEqual(state["items"], [self.tree["items"][1]])
                with self.assertRaisesRegex(Refused, "current reviewed preview"):
                    broker.dispatch(action)
                self.assertEqual(attempts, ["two"])

    def test_cli_socket_and_generic_errors(self):
        def loader():
            if fail:
                raise ValueError("sensitive upstream body")
            return self.tree

        fail = False
        with tempfile.TemporaryDirectory(dir="/tmp") as folder:
            socket_path = str(Path(folder) / "pilot.sock")
            with Broker(socket_path, loader, {}) as server:
                worker = threading.Thread(target=server.serve_forever, daemon=True)
                worker.start()
                try:
                    command = [sys.executable, str(SCRIPTS / "psono.py"), "--socket", socket_path]
                    inventory = subprocess.check_output([*command, "inventory"], text=True)
                    rows = json.loads(inventory)["entries"]
                    item = next(row["handle"] for row in rows if row["kind"] == "entry")
                    destination = next(row["handle"] for row in rows if row["kind"] == "folder")
                    move = subprocess.check_output([*command, "preview-move", item, destination], text=True)
                    self.assertTrue(json.loads(move)["preview"])
                    fail = True
                    result = subprocess.run([*command, "inventory"], capture_output=True, text=True)
                    self.assertEqual(result.returncode, 1)
                    self.assertNotIn("sensitive upstream body", result.stdout + result.stderr)
                finally:
                    server.shutdown()
                    worker.join()


if __name__ == "__main__":
    unittest.main()

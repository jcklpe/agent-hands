"""Run in a trusted account. Only projected inventory crosses the Unix socket."""

import argparse
import copy
import hashlib
import json
import os
from pathlib import Path
import secrets
import socketserver
import stat
import sys
from uuid import UUID

from psono_api import Refused, decrypt, discover, encrypt_json, open_session, open_share, pinned_share, read_share, request, share_reference
from psono_inventory import folders_in, preview, project, relocate


MAX_REQUEST = 4096
MAX_KEY = 4096
MAX_REPLY = 2 * 1024 * 1024
CONFIG_PATH = Path.home() / ".agent-hands" / "psono" / "config" / "psono.json"


def read_credentials(read_stdin):
    if read_stdin:
        raw = sys.stdin.buffer.read(MAX_KEY + 1)
    else:
        raw = os.environ.pop("PSONO_KEY", None)
        if raw is None:
            credential_scripts = Path(__file__).resolve().parents[2] / "setup-credentials" / "scripts"
            if not (credential_scripts / "credentials_core.py").is_file():
                raise Refused("Agent Hands credential support is missing. Restore setup-credentials beside use-psono.")
            sys.path.insert(0, str(credential_scripts))
            from credentials_core import CredentialError, provider_value

            try:
                raw = provider_value("PSONO_KEY")
            except CredentialError:
                raise Refused("Agent Hands could not resolve PSONO_KEY. Check your Infisical or keyring setup.") from None
            if raw is None:
                raise Refused("Store PSONO_KEY through Agent Hands before starting the broker.")
    if len(raw) > MAX_KEY:
        raise Refused("Psono key input exceeds the expected size.")
    return json.loads(raw)


class Broker(socketserver.UnixStreamServer):
    def __init__(self, path, loader, labels, *, writable_share=None):
        self.loader = loader
        self.labels = labels
        self.handle_key = secrets.token_bytes(32)
        self.rows = None
        self.writable_share = writable_share
        self.revision = None
        self.approved_plan = None
        super().__init__(path, Handler)

    def dispatch(self, request):
        if request == {"operation": "inventory"}:
            self.rows = None
            self.approved_plan = None
            if self.writable_share is None:
                tree = self.loader()
            else:
                snapshot, _ = self.writable_share()
                tree, revision = snapshot()
                self.revision = fingerprint(tree, revision)
            self.rows = project(tree, self.handle_key, self.labels)
            return {"entries": list(self.rows.values())}
        if (
            isinstance(request, dict)
            and set(request) == {"operation", "item", "destination"}
            and request["operation"] == "preview-move"
            and isinstance(request["item"], str)
            and isinstance(request["destination"], str)
        ):
            if self.rows is None:
                raise Refused("Run inventory before previewing a move.")
            plan = preview(self.rows, request["item"], request["destination"])
            if self.writable_share is not None:
                plan["approval"] = secrets.token_urlsafe(24)
                self.approved_plan = plan.copy()
            return plan
        if (
            isinstance(request, dict)
            and set(request) == {"operation", "expect"}
            and request["operation"] == "apply-move"
            and isinstance(request["expect"], str)
        ):
            return self.apply_move(request["expect"])
        raise Refused("Supported operations are inventory, preview-move, and apply-move.")

    def apply_move(self, approval):
        if self.writable_share is None:
            raise Refused("Apply is disabled. Use the owner-enabled dummy write test broker.")
        plan = self.approved_plan
        if plan is None or not secrets.compare_digest(plan["approval"].encode(), approval.encode()):
            raise Refused("Use the approval token from the current reviewed preview.")
        self.approved_plan = None
        self.rows = None

        snapshot, save = self.writable_share()
        fresh, revision = snapshot()
        if fingerprint(fresh, revision) != self.revision:
            raise Refused("The share changed after inventory. Refresh inventory and preview again.")
        updated = copy.deepcopy(fresh)
        relocate(updated, self.handle_key, plan)
        try:
            written_revision = save(updated, revision)
        except Refused:
            raise
        except Exception:
            raise Refused("Psono did not confirm the write. Refresh inventory and inspect it before any new move.") from None
        try:
            confirmed, confirmed_revision = snapshot()
        except Exception:
            raise Refused("Psono accepted the write but readback failed. Refresh inventory before any new move.") from None
        if confirmed_revision != written_revision or confirmed != updated:
            raise Refused("Psono accepted the write but readback differed. Inspect the share before any new move.")
        return {
            "operation": "move-entry", "applied": True, "verified": True,
            "item": plan["item"], "from": plan["from"], "to": plan["to"],
        }


def fingerprint(tree, revision):
    snapshot = json.dumps([revision, tree], sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(snapshot).digest()


class Handler(socketserver.StreamRequestHandler):
    timeout = 5

    def handle(self):
        try:
            raw = self.rfile.readline(MAX_REQUEST + 1)
            if len(raw) > MAX_REQUEST or not raw.endswith(b"\n"):
                raise Refused("Invalid request size or framing.")
            response = self.server.dispatch(json.loads(raw))
            output = json.dumps(response).encode()
            if len(output) > MAX_REPLY:
                raise Refused("Inventory exceeds the pilot size limit.")
        except Refused as error:
            output = json.dumps({"error": str(error)}).encode()
        except Exception:
            output = b'{"error":"Request failed. Check the broker configuration and the Psono pilot account."}'
        try:
            self.wfile.write(output + b"\n")
        except OSError:
            pass



def edit_login_username(config, credentials, title, expected, username, *, execute=False, send=request):
    read, user_key = open_session(config, credentials, send, edit_login=execute)
    share_id, share_key = share_reference(config, read, user_key)
    tree, share = read_share(read, share_id, share_key)
    matching = []
    pending = [tree]
    while pending:
        folder = pending.pop()
        pending.extend(folders_in(folder))
        matching.extend(
            item for item in folder.get("items", [])
            if not item.get("deleted") and item.get("name") == title
            and ("secret_id" in item or "share_id" in item)
        )
    if len(matching) != 1:
        raise Refused("Expected one login or link with that exact title inside the pinned share.")
    item = matching[0]
    if "share_id" in item:
        linked_id = str(UUID(item["share_id"]))
        linked_key = bytes.fromhex(item["share_secret_key"])
        item, share = read_share(read, linked_id, linked_key)
    if item.get("type") != "website_password" or item.get("name") != title:
        raise Refused("The selected entry did not resolve to a website login with that title.")
    if execute and share.get("rights", {}).get("write") is not True:
        raise Refused("The configured account needs Write on the share that holds this login.")
    secret_id = str(UUID(item["secret_id"]))
    key = bytes.fromhex(item["secret_key"])

    def snapshot():
        record = read(f"/secret/{secret_id}/")
        if record.get("callback_url"):
            raise Refused("This login has a write callback. Review the update in Psono.")
        revision = record.get("write_date")
        if not isinstance(revision, str) or not revision:
            raise Refused("Psono did not return a revision for this login.")
        content = json.loads(decrypt(key, record["data"], record["data_nonce"]))
        if not isinstance(content, dict):
            raise Refused("Psono did not return a website login record.")
        return content, revision

    content, revision = snapshot()
    field = "website_password_username"
    if content.get(field) == username:
        return "The login already has the requested username."
    if content.get(field) != expected:
        raise Refused("The stored username differs from the expected username.")
    if not execute:
        return "Preview verified: one matching login and the expected username. No write sent."
    updated = {**content, field: username}
    payload = encrypt_json(key, updated, "data", "data_nonce")
    payload.update(secret_id=secret_id, old_write_date=revision)
    try:
        receipt = read("/secret/", payload)
        confirmed, confirmed_revision = snapshot()
    except Refused:
        raise
    except Exception:
        raise Refused("Psono did not confirm the username edit. Preview the existing login before retrying.") from None
    if confirmed != updated or not isinstance(receipt, dict) or receipt.get("write_date") != confirmed_revision:
        raise Refused("Psono readback differed after the username edit. Inspect the existing login before retrying.")
    return "Verified the username edit. All other login fields matched the original."

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", default=CONFIG_PATH, type=Path)
    parser.add_argument("--enable-dummy-writes", action="store_true", help="Allow reviewed moves in the owner-approved disposable share.")
    parser.add_argument("--key-stdin", action="store_true", help="Read only the named Psono key JSON from stdin.")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--socket", type=Path)
    mode.add_argument("--discover", action="store_true", help="Show root shares in the owner terminal for pilot setup.")
    mode.add_argument("--edit-login-username", metavar="EXACT_TITLE")
    parser.add_argument("--expected-username")
    parser.add_argument("--new-username")
    parser.add_argument("--execute", action="store_true", help="Apply a username change; default is preview.")
    args = parser.parse_args()
    if args.edit_login_username is not None:
        if not all((args.edit_login_username, args.expected_username, args.new_username)) or args.enable_dummy_writes:
            parser.error("a login edit requires an exact title, --expected-username and --new-username")
    elif args.execute or args.expected_username is not None or args.new_username is not None:
        parser.error("username options are only available with --edit-login-username")
    try:
        if hasattr(os, "geteuid") and os.geteuid() == 0:
            raise Refused("Run the broker as an unprivileged account.")
        if not args.config.is_file():
            raise Refused("Create the private Psono configuration before starting the broker.")
        config = json.loads(args.config.read_text())
        credentials = read_credentials(args.key_stdin)
        if args.enable_dummy_writes and (args.discover or config.get("disposable_share") is not True):
            raise Refused("Dummy writes require a socket and an owner-configured disposable share.")
        if args.edit_login_username is not None:
            print(edit_login_username(
                config, credentials, args.edit_login_username, args.expected_username, args.new_username,
                execute=args.execute,
            ))
            return 0
        if args.discover:
            if not sys.stdout.isatty():
                raise Refused("Run discovery directly in the owner terminal.")
            print(json.dumps(discover(config, credentials), indent=2))
            return 0
        directory = args.socket.parent.stat()
        if directory.st_uid != os.geteuid() or directory.st_mode & 0o027:
            raise Refused("Use a broker-owned socket directory with no group write or public access.")
        labels = config.get("approved_labels", {})
        if not isinstance(labels, dict) or any(
            not isinstance(label, str) or not label or len(label) > 120 for label in labels.values()
        ):
            raise Refused("Approved labels must be nonempty text of at most 120 characters.")
        def writable_share():
            return pinned_share(config, credentials, writable=True)

        previous_mask = os.umask(0o117)
        try:
            server = Broker(
                str(args.socket), lambda: open_share(config, credentials), labels,
                writable_share=writable_share if args.enable_dummy_writes else None,
            )
        finally:
            os.umask(previous_mask)
        try:
            if args.socket.stat().st_gid != directory.st_gid:
                raise Refused("The socket must inherit its directory group.")
            os.chmod(args.socket, stat.S_IRUSR | stat.S_IWUSR | stat.S_IRGRP | stat.S_IWGRP)
            print("Psono inventory broker ready.", flush=True)
            server.serve_forever()
        finally:
            server.server_close()
            args.socket.unlink(missing_ok=True)
    except KeyboardInterrupt:
        return 0
    except Refused as error:
        print(str(error), file=sys.stderr)
        return 1
    except Exception:
        print("Could not start the Psono inventory broker. Check the socket, private configuration, and credential injection.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

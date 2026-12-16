"""Read a single Psono share using the documented API-key session protocol."""

import json
from urllib.error import HTTPError
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener
from uuid import UUID

from nacl.exceptions import CryptoError
from nacl.public import Box, PrivateKey, PublicKey
from nacl.secret import SecretBox
from nacl.signing import SigningKey, VerifyKey


SERVER = "https://www.psono.pw/server"
MAX_RESPONSE = 8 * 1024 * 1024


class Refused(ValueError):
    """A fixed diagnostic safe to send to the client."""


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def request(path, *, payload=None, token=None, method=None):
    headers = {"Accept": "application/json", "User-Agent": "Agent Hands Psono inventory"}
    body = None
    if token:
        headers["Authorization"] = "Token " + token
    if payload is not None:
        headers["Content-Type"] = "application/json"
        body = json.dumps(payload).encode()
    opener = build_opener(ProxyHandler({}), NoRedirect())
    with opener.open(Request(SERVER + path, data=body, headers=headers, method=method), timeout=10) as response:
        raw = response.read(MAX_RESPONSE + 1)
    if len(raw) > MAX_RESPONSE:
        raise Refused("Psono returned an oversized response.")
    return json.loads(raw)


def encrypt_json(key, data, text_field="text", nonce_field="nonce"):
    encrypted = SecretBox(key).encrypt(json.dumps(data).encode())
    return {text_field: encrypted.ciphertext.hex(), nonce_field: encrypted.nonce.hex()}


def decrypt(key, ciphertext, nonce):
    return SecretBox(key).decrypt(bytes.fromhex(ciphertext), bytes.fromhex(nonce))


def open_session(config, credentials, send, *, writable=False, edit_login=False):
    device_key = PrivateKey.generate()
    signer = SigningKey(bytes.fromhex(credentials["private_key"]))
    info = json.dumps({
        "api_key_id": str(UUID(credentials["id"])),
        "session_public_key": bytes(device_key.public_key).hex(),
        "device_description": "Agent Hands Psono inventory",
    })
    login = send("/api-key/login/", payload={
        "info": info,
        "signature": signer.sign(info.encode()).signature.hex(),
    })
    VerifyKey(bytes.fromhex(config["server_verify_key"])).verify(
        login["login_info"].encode(), bytes.fromhex(login["login_info_signature"])
    )
    session_box = Box(device_key, PublicKey(bytes.fromhex(login["server_session_public_key"])))
    session = json.loads(session_box.decrypt(
        bytes.fromhex(login["login_info"]), bytes.fromhex(login["login_info_nonce"])
    ))
    user = session["user"]
    if user["username"] != config["username"]:
        raise Refused("Psono account did not match the configured identity.")
    required = {
        "api_key_read": True,
        "api_key_restrict_to_secrets": False,
        "api_key_allow_insecure_access": False,
        "api_key_allow_api_key_management": False,
        "api_key_allow_admin_access": False,
        "api_key_allow_recovery_access": False,
        "api_key_allow_emergency_access": False,
    }
    write_right = session.get("api_key_write")
    if (
        any(session.get(flag) is not value for flag, value in required.items())
        or type(write_right) is not bool
        or ((writable or edit_login) and not write_right)
    ):
        mode = "username edit" if edit_login else "dummy write test" if writable else "read-only pilot"
        raise Refused(f"Psono key permissions did not match the {mode}.")

    session_key = bytes.fromhex(session["session_secret_key"])

    def exchange(path, update=None):
        if update is None:
            envelope = send(path, token=session["token"])
        elif (writable and path == "/share/") or (edit_login and path == "/secret/"):
            try:
                envelope = send(
                    path, token=session["token"], payload=encrypt_json(session_key, update),
                    method="POST" if path == "/secret/" else "PUT"
                )
            except HTTPError as error:
                if error.code == 400:
                    raw = error.read(MAX_RESPONSE + 1)
                    try:
                        details = json.loads(raw) if len(raw) <= MAX_RESPONSE else {}
                        if isinstance(details, dict) and {"text", "nonce"} <= details.keys():
                            details = json.loads(decrypt(session_key, details["text"], details["nonce"]))
                    except (ValueError, TypeError, CryptoError):
                        details = {}
                    if isinstance(details, dict) and details.get("non_field_errors") == ["WRITE_DATE_MISMATCH"]:
                        if path == "/secret/":
                            raise Refused("The login changed. Preview it again before retrying.") from None
                        raise Refused("The share revision changed. Refresh inventory and preview again.") from None
                raise
        else:
            raise Refused("This Psono session can only read the pinned vault data.")
        return json.loads(decrypt(session_key, envelope["text"], envelope["nonce"]))

    wrapped_user_key = decrypt(bytes.fromhex(credentials["secret_key"]), user["secret_key"], user["secret_key_nonce"])
    user_key = bytes.fromhex(wrapped_user_key.decode("ascii"))
    return exchange, user_key


def read_tree(read, user_key, datastore_id):
    datastore = read(f"/datastore/{datastore_id}/")
    wrapped_datastore_key = decrypt(user_key, datastore["secret_key"], datastore["secret_key_nonce"])
    datastore_key = bytes.fromhex(wrapped_datastore_key.decode("ascii"))
    return json.loads(decrypt(datastore_key, datastore["data"], datastore["data_nonce"]))


def discover(config, credentials, send=request, *, writable=False):
    read, user_key = open_session(config, credentials, send, writable=writable)
    candidates = []
    for datastore in read("/datastore/")["datastores"]:
        if datastore["type"] != "password":
            continue
        datastore_id = str(UUID(datastore["id"]))
        tree = read_tree(read, user_key, datastore_id)
        for folder in tree.get("folders", []):
            if "share_id" in folder and not folder.get("deleted"):
                candidates.append({
                    "datastore_id": datastore_id,
                    "share_id": str(UUID(folder["share_id"])),
                    "folder_name": folder.get("name", ""),
                })
    return candidates


def share_reference(config, read, user_key):
    datastore_id = str(UUID(config["datastore_id"]))
    share_id = str(UUID(config["share_id"]))
    tree = read_tree(read, user_key, datastore_id)
    indexed_share = tree.get("share_index", {}).get(share_id)
    candidates = [folder for folder in tree.get("folders", []) if folder.get("share_id") == share_id]
    if len(candidates) != 1 or candidates[0].get("deleted"):
        raise Refused("Pin one accepted shared folder at the root of the pilot datastore.")
    share_key = candidates[0]["share_secret_key"]
    if indexed_share and indexed_share.get("secret_key") != share_key:
        raise Refused("Psono returned conflicting keys for the pinned share.")
    share_key = bytes.fromhex(share_key)
    return share_id, share_key


def read_share(read, share_id, share_key):
    share = read(f"/share/{share_id}/")
    if str(UUID(share["id"])) != share_id:
        raise Refused("Psono returned a different share.")
    return json.loads(decrypt(share_key, share["data"], share["data_nonce"])), share


def pinned_share(config, credentials, send=request, *, writable=False):
    if writable and config.get("disposable_share") is not True:
        raise Refused("Mark the pinned dummy share disposable in the owner configuration for test writes.")
    read, user_key = open_session(config, credentials, send, writable=writable)
    share_id, share_key = share_reference(config, read, user_key)

    def snapshot():
        content, share = read_share(read, share_id, share_key)
        if writable and share.get("rights", {}).get("write") is not True:
            raise Refused("Give the dedicated reader Write access to the pinned dummy share.")
        revision = share.get("write_date")
        if writable and (not isinstance(revision, str) or not revision):
            raise Refused("Psono did not return a share revision. Refresh the dummy share before applying.")
        return content, revision

    def save(content, revision):
        update = encrypt_json(share_key, content, "data", "data_nonce")
        update.update(share_id=share_id, old_write_date=revision)
        result = read("/share/", update)
        if not isinstance(result, dict) or not isinstance(result.get("write_date"), str):
            raise ValueError("Missing write receipt")
        return result["write_date"]

    return snapshot, save


def open_share(config, credentials, send=request):
    snapshot, _ = pinned_share(config, credentials, send)
    return snapshot()[0]

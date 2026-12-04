#!/usr/bin/env python3
"""Google OAuth helper shared by the Google capability skills."""

import base64
import hashlib
import http.server
import json
import os
import re
import secrets
import socket
import tempfile
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from datetime import datetime, timedelta, timezone
from pathlib import Path

CREDENTIALS_SCRIPTS = Path(__file__).resolve().parents[2] / "setup-credentials" / "scripts"
CLIENT_NAME = "GOOGLE_OAUTH_CLIENT_JSON"
REFERENCE_KEY = "refresh_token_name"


def credentials_core():
    """The shared credentials module from the sibling setup-credentials skill, or None when it is not installed."""
    if not (CREDENTIALS_SCRIPTS / "credentials_core.py").is_file():
        return None
    if str(CREDENTIALS_SCRIPTS) not in sys.path:
        sys.path.append(str(CREDENTIALS_SCRIPTS))
    import credentials_core as core  # noqa: PLC0415
    return core


def stored_value(name):
    """A value from the credentials store, or None when the store is not installed or holds nothing."""
    core = credentials_core()
    if core is None:
        return None
    try:
        return core.provider_value(name)
    except core.CredentialError as error:
        raise ValueError(f"{name} could not be read from the credentials store ({error.kind}): {error}") from None


def infisical_store():
    """The credentials store when Infisical is configured, otherwise None; sign-ins stay in their files without Infisical."""
    core = credentials_core()
    if core is None:
        return None
    try:
        store = core.Store()
    except core.CredentialError as error:
        raise ValueError(f"The credentials settings could not be read ({error.kind}): {error}") from None
    return store if store.infisical else None


def save_stored(store, name, value):
    core = credentials_core()
    try:
        for notice in store.save(name, value):
            print(f"WARNING: credentials store: {notice}", file=sys.stderr)
    except core.CredentialError as error:
        raise ValueError(f"{name} could not be saved to the credentials store ({error.kind}): {error}") from None


def refresh_token_name(token_path):
    """The store name for a token file's refresh token: google-personal-token.json becomes GOOGLE_REFRESH_TOKEN_PERSONAL and google-token.json GOOGLE_REFRESH_TOKEN."""
    stem = os.path.basename(token_path)
    stem = stem[:-5] if stem.endswith(".json") else stem
    stem = stem[7:] if stem.startswith("google-") else stem
    stem = stem[:-6] if stem.endswith("-token") else stem
    suffix = re.sub(r"[^A-Z0-9]+", "_", stem.upper()).strip("_")
    return "GOOGLE_REFRESH_TOKEN" + ("_" + suffix if suffix and suffix != "TOKEN" else "")


def fail(message):
    print(f"ERROR: {message}", file=sys.stderr)
    return 1


def load_credentials(path):
    if os.path.exists(path):
        with open(path, "r", encoding="utf-8") as handle:
            data = json.load(handle)
    else:
        text = stored_value(CLIENT_NAME)
        if not text:
            raise ValueError(f"The Google client file does not exist and {CLIENT_NAME} is not in the credentials store")
        data = json.loads(text)
    if "installed" in data:
        data = data["installed"]
    elif "web" in data:
        data = data["web"]
    for key in ("client_id", "auth_uri", "token_uri"):
        if not data.get(key):
            raise ValueError(f"Missing {key} in Google credentials")
    if data["auth_uri"] not in {"https://accounts.google.com/o/oauth2/auth", "https://accounts.google.com/o/oauth2/v2/auth"}:
        raise ValueError("Unexpected Google authorization endpoint")
    if data["token_uri"] not in {"https://oauth2.googleapis.com/token", "https://accounts.google.com/o/oauth2/token"}:
        raise ValueError("Unexpected Google token endpoint")
    return data


def load_token(path):
    if not os.path.exists(path):
        return {}
    with open(path, "r", encoding="utf-8") as handle:
        return json.load(handle)


def write_token(path, token):
    parent = os.path.dirname(os.path.abspath(path))
    os.makedirs(parent, exist_ok=True)
    temporary = None
    try:
        # mkstemp creates the token with owner-only permissions before any secret is written.
        descriptor, temporary = tempfile.mkstemp(prefix=".google-token-", dir=parent)
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            json.dump(token, handle, indent=2, sort_keys=True)
            handle.write("\n")
        os.replace(temporary, path)
    finally:
        if temporary and os.path.exists(temporary):
            os.unlink(temporary)


def utc_now():
    return datetime.now(timezone.utc)


def iso_at(seconds):
    return (utc_now() + timedelta(seconds=int(seconds))).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def is_expired(token):
    expires_at = token.get("expires_at")
    if not expires_at:
        return True
    try:
        expires = datetime.fromisoformat(expires_at.replace("Z", "+00:00"))
    except ValueError:
        return True
    return expires <= utc_now() + timedelta(minutes=5)


def post_form(url, fields):
    body = urllib.parse.urlencode(fields).encode("utf-8")
    request = urllib.request.Request(
        url,
        data=body,
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.loads(response.read().decode("utf-8"))


def client_fields(credentials):
    fields = {"client_id": credentials["client_id"]}
    if credentials.get("client_secret"):
        fields["client_secret"] = credentials["client_secret"]
    return fields


def refresh(credentials_path, token_path):
    credentials = load_credentials(credentials_path)
    token = load_token(token_path)
    refresh_token = token.get("refresh_token")
    name = token.get(REFERENCE_KEY)
    if not token and infisical_store() is not None:
        # No token file on this machine yet: use the refresh token another machine saved under this file's name.
        name = refresh_token_name(token_path)
    if not refresh_token and name:
        refresh_token = stored_value(name)
        if not refresh_token:
            raise ValueError(f"{name} is not in the credentials store. Run `setup-google-services/scripts/authorize auth ALIAS` to sign in again.")
    if not refresh_token:
        raise ValueError("No refresh_token found. Run `setup-google-services/scripts/authorize auth ALIAS` first.")
    fields = client_fields(credentials)
    fields.update({"refresh_token": refresh_token, "grant_type": "refresh_token"})
    try:
        updated = post_form(credentials["token_uri"], fields)
    except urllib.error.HTTPError as error:
        try:
            code = json.loads(error.read().decode("utf-8")).get("error")
        except (ValueError, AttributeError):
            code = None
        if code == "invalid_grant":
            raise ValueError("Google refused the saved sign-in (expired or revoked). Run `setup-google-services/scripts/authorize auth ALIAS` to sign in again.") from None
        raise ValueError(f"Google token refresh failed with HTTP {error.code}") from None
    rotated = updated.pop("refresh_token", None)
    token.update(updated)
    if name:
        token[REFERENCE_KEY] = name
    if name and not token.get("refresh_token"):
        if rotated and rotated != refresh_token:
            store = infisical_store()
            if store is None:
                raise ValueError(f"Google issued a new refresh token for {name}, but Infisical is not configured to save it")
            save_stored(store, name, rotated)
    else:
        token["refresh_token"] = rotated or refresh_token
    if "expires_in" in updated:
        token["expires_at"] = iso_at(updated["expires_in"])
    token["refreshed_at"] = utc_now().replace(microsecond=0).isoformat().replace("+00:00", "Z")
    write_token(token_path, token)
    return token


def access_token(credentials_path, token_path):
    token = load_token(token_path)
    if not token.get("access_token") or is_expired(token):
        token = refresh(credentials_path, token_path)
    print(token["access_token"])
    return 0


def find_free_port():
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    return port


def code_challenge(verifier):
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    return base64.urlsafe_b64encode(digest).decode("ascii").rstrip("=")


class OAuthHandler(http.server.BaseHTTPRequestHandler):
    server_version = "AgentHandsGoogleOAuth/1.0"

    def log_message(self, fmt, *args):
        return

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        params = urllib.parse.parse_qs(parsed.query)
        self.server.oauth_result = {
            "code": params.get("code", [""])[0],
            "state": params.get("state", [""])[0],
            "error": params.get("error", [""])[0],
        }
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.end_headers()
        self.wfile.write(
            b"<html><body><h1>Google authorization received</h1>"
            b"<p>You can close this tab and return to your terminal.</p></body></html>"
        )


def auth(credentials_path, token_path, scopes, no_browser=False, exact_scopes=False):
    if not scopes:
        raise ValueError("At least one OAuth scope is required")

    credentials = load_credentials(credentials_path)
    port = find_free_port()
    redirect_uri = f"http://127.0.0.1:{port}/"
    state = secrets.token_urlsafe(24)
    verifier = secrets.token_urlsafe(64)
    params = {
        "client_id": credentials["client_id"],
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": " ".join(scopes),
        "access_type": "offline",
        "prompt": "consent",
        "include_granted_scopes": "false" if exact_scopes else "true",
        "state": state,
        "code_challenge": code_challenge(verifier),
        "code_challenge_method": "S256",
    }
    auth_url = f"{credentials['auth_uri']}?{urllib.parse.urlencode(params)}"

    server = http.server.HTTPServer(("127.0.0.1", port), OAuthHandler)
    server.timeout = 300
    server.oauth_result = None

    print("Opening Google authorization URL...", flush=True)
    if no_browser or not webbrowser.open(auth_url):
        print("Open this URL in your browser:", flush=True)
        print(auth_url, flush=True)

    deadline = time.time() + 300
    while time.time() < deadline and not server.oauth_result:
        server.handle_request()
    server.server_close()

    result = server.oauth_result
    if not result:
        raise TimeoutError("Timed out waiting for Google OAuth redirect")
    if result.get("error"):
        raise RuntimeError(f"Google OAuth returned error: {result['error']}")
    if result.get("state") != state:
        raise RuntimeError("OAuth state did not match")
    if not result.get("code"):
        raise RuntimeError("OAuth redirect did not include an authorization code")

    fields = client_fields(credentials)
    fields.update(
        {
            "code": result["code"],
            "code_verifier": verifier,
            "grant_type": "authorization_code",
            "redirect_uri": redirect_uri,
        }
    )
    token = post_form(credentials["token_uri"], fields)
    if exact_scopes:
        if set(token.get("scope", "").split()) != set(scopes):
            raise RuntimeError("Google returned a different scope set than requested")
        if not token.get("refresh_token"):
            raise RuntimeError("Google did not issue a refresh token for the dedicated grant")
    existing = load_token(token_path)
    if not exact_scopes and "refresh_token" not in token and existing.get("refresh_token"):
        token["refresh_token"] = existing["refresh_token"]
    store = infisical_store()
    if store is not None and token.get("refresh_token"):
        name = existing.get(REFERENCE_KEY) or refresh_token_name(token_path)
        save_stored(store, name, token.pop("refresh_token"))
        token[REFERENCE_KEY] = name
    elif existing.get(REFERENCE_KEY) and not token.get("refresh_token"):
        token[REFERENCE_KEY] = existing[REFERENCE_KEY]
    if "expires_in" in token:
        token["expires_at"] = iso_at(token["expires_in"])
    token["obtained_at"] = utc_now().replace(microsecond=0).isoformat().replace("+00:00", "Z")
    token["requested_scopes"] = scopes
    write_token(token_path, token)
    print(f"Wrote Google token: {token_path}", flush=True)
    return 0


def move_refresh_token(token_path):
    """Move a token file's refresh token into Infisical: save, read back, then keep only its name in the file."""
    store = infisical_store()
    if store is None:
        raise ValueError("Infisical is not configured; see setup-credentials")
    token = load_token(token_path)
    refresh_token = token.get("refresh_token")
    if not refresh_token:
        if token.get(REFERENCE_KEY):
            print(json.dumps({"status": "already_moved", "name": token[REFERENCE_KEY]}))
            return 0
        raise ValueError("The token file has no refresh token to move")
    name = token.get(REFERENCE_KEY) or refresh_token_name(token_path)
    save_stored(store, name, refresh_token)
    if stored_value(name) != refresh_token:
        raise ValueError(f"{name} did not read back from the credentials store; the file was not changed")
    del token["refresh_token"]
    token[REFERENCE_KEY] = name
    write_token(token_path, token)
    print(json.dumps({"status": "moved", "name": name}))
    return 0


def store_client(credentials_path):
    """Save the OAuth client file to Infisical so another machine needs no copy; the local file is kept."""
    store = infisical_store()
    if store is None:
        raise ValueError("Infisical is not configured; see setup-credentials")
    with open(credentials_path, "r", encoding="utf-8") as handle:
        text = json.dumps(json.load(handle), separators=(",", ":"), sort_keys=True)
    save_stored(store, CLIENT_NAME, text)
    if stored_value(CLIENT_NAME) != text:
        raise ValueError(f"{CLIENT_NAME} did not read back from the credentials store")
    print(json.dumps({"status": "saved", "name": CLIENT_NAME, "local_file": "kept"}))
    return 0


def main(argv):
    if len(argv) < 2:
        return fail("Usage: oauth.py auth|access-token ...")
    command = argv[1]
    try:
        if command == "auth":
            if len(argv) < 5:
                return fail("Usage: oauth.py auth CREDENTIALS TOKEN SCOPE... [--no-browser] [--exact-scopes]")
            no_browser = "--no-browser" in argv[4:]
            exact_scopes = "--exact-scopes" in argv[4:]
            scopes = [arg for arg in argv[4:] if arg not in {"--no-browser", "--exact-scopes"}]
            return auth(argv[2], argv[3], scopes, no_browser=no_browser, exact_scopes=exact_scopes)
        if command == "move-refresh-token":
            if len(argv) != 3:
                return fail("Usage: oauth.py move-refresh-token TOKEN")
            return move_refresh_token(argv[2])
        if command == "store-client":
            if len(argv) != 3:
                return fail("Usage: oauth.py store-client CREDENTIALS")
            return store_client(argv[2])
        if command == "access-token":
            if len(argv) != 4:
                return fail("Usage: oauth.py access-token CREDENTIALS TOKEN")
            return access_token(argv[2], argv[3])
    except Exception as exc:
        return fail(str(exc))
    return fail(f"Unknown command: {command}")


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))

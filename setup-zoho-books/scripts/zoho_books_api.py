"""OAuth and scoped Zoho Books reads shared by setup and use."""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import HTTPRedirectHandler, Request, build_opener

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "setup-credentials" / "scripts"))
from credentials_core import CredentialError, Store, check_name

DOMAINS = {
    "us": ("accounts.zoho.com", "www.zohoapis.com"),
    "eu": ("accounts.zoho.eu", "www.zohoapis.eu"),
    "in": ("accounts.zoho.in", "www.zohoapis.in"),
    "au": ("accounts.zoho.com.au", "www.zohoapis.com.au"),
    "jp": ("accounts.zoho.jp", "www.zohoapis.jp"),
    "ca": ("accounts.zohocloud.ca", "www.zohoapis.ca"),
}
BANKING_SCOPE = "ZohoBooks.banking.READ"
FINANCE_SCOPES = frozenset({"ZohoBooks.settings.READ", BANKING_SCOPE, "ZohoBooks.accountants.READ"})
BOOKKEEPING_SCOPES = FINANCE_SCOPES | {
    "ZohoBooks.banking.CREATE",
    "ZohoBooks.banking.UPDATE",
    "ZohoBooks.accountants.CREATE",
}
MAX_RESPONSE = 10 * 1024 * 1024
CLIENT_FIELDS = ("client_id", "client_secret")


class ZohoError(Exception):
    pass


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def request_json(url, *, form=None, token=None, method=None, body=None):
    data = urlencode(form).encode("ascii") if form else None
    request = Request(url, data=json.dumps(body, allow_nan=False).encode() if body is not None else data,
                      method=method)
    request.add_header("Accept", "application/json")
    if body is not None:
        request.add_header("Content-Type", "application/json")
    if token:
        request.add_header("Authorization", f"Zoho-oauthtoken {token}")
    try:
        with build_opener(NoRedirect()).open(request, timeout=25) as response:
            body = response.read(MAX_RESPONSE + 1)
    except HTTPError as exc:
        raise ZohoError(f"Zoho returned HTTP {exc.code}") from None
    except (URLError, OSError, ValueError):
        raise ZohoError("Could not reach Zoho over HTTPS") from None
    if len(body) > MAX_RESPONSE:
        raise ZohoError("Response exceeded the read limit. Use a smaller page.")
    try:
        data = json.loads(body)
    except (ValueError, UnicodeError):
        raise ZohoError("Zoho did not return valid JSON") from None
    if not isinstance(data, dict):
        raise ZohoError("Unexpected Zoho response")
    return data


def key_for(alias):
    if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", alias) or len(alias) > 64:
        raise argparse.ArgumentTypeError("Use a short lowercase account alias with optional hyphens")
    return f"ZOHO_BOOKS_{alias.upper().replace('-', '_')}_OAUTH"


def numeric_id(value):
    if not re.fullmatch(r"[0-9]{1,30}", value):
        raise argparse.ArgumentTypeError("Zoho IDs must be numeric")
    return value


def token_for(profile, *, code=None):
    form = {"client_id": profile["client_id"], "client_secret": profile["client_secret"]}
    if code:
        form.update(grant_type="authorization_code", code=code)
    else:
        form.update(grant_type="refresh_token", refresh_token=profile["refresh_token"])
    accounts_host, api_host = DOMAINS[profile["region"]]
    data = request_json(f"https://{accounts_host}/oauth/v2/token", form=form)
    if not data.get("access_token"):
        raise ZohoError("Zoho refused the OAuth grant. Check the region, client, and grant validity.")
    if data.get("api_domain", f"https://{api_host}") != f"https://{api_host}":
        raise ZohoError("Zoho returned an API domain that differs from the selected region")
    scopes = {BANKING_SCOPE}
    if profile.get("bookkeeping"):
        scopes = BOOKKEEPING_SCOPES
    elif profile.get("finance"):
        scopes = FINANCE_SCOPES
    granted = data.get("scope")
    if granted and set(re.split(r"[,\s]+", granted.strip())) != scopes:
        raise ZohoError(f"The grant's scopes differ from this profile. Use {','.join(sorted(scopes))}.")
    return data


def read_books(profile, token, path, **query):
    _, api_host = DOMAINS[profile["region"]]
    if path != "/organizations":
        query["organization_id"] = profile["organization_id"]
    suffix = f"?{urlencode(query)}" if query else ""
    data = request_json(f"https://{api_host}/books/v3{path}{suffix}", token=token)
    if data.get("code") != 0:
        code = data.get("code")
        suffix = f" (code {code})" if type(code) is int else ""
        raise ZohoError(f"Zoho Books refused the read{suffix}")
    return data


def organization_id_for(profile, token, expected_name):
    def normalize(name):
        words = re.findall(r"[a-z0-9]+", name.casefold())
        if words and words[-1] in {"inc", "incorporated", "corporation", "corp", "llc"}:
            words.pop()
        return words

    data = read_books(profile, token, "/organizations")
    expected = normalize(expected_name)
    matches = [
        row for row in data.get("organizations", [])
        if row.get("is_org_active") is not False
        and normalize(str(row.get("name") or "")) == expected
    ]
    if not expected or len(matches) != 1:
        raise ZohoError("Could not identify one active organization by that name. Use its exact name or ID.")
    found = str(matches[0].get("organization_id") or "")
    try:
        return numeric_id(found)
    except argparse.ArgumentTypeError:
        raise ZohoError("Zoho returned an invalid organization ID") from None


def stored_value(store, name):
    result = store.lookup(name)
    if not result.value:
        raise ZohoError(f"{name} is missing from the shared credential store")
    return result.value


def resolve_client(store, profile):
    resolved = profile.copy()
    for field in CLIENT_FIELDS:
        name = profile.get(f"{field}_key")
        if name:
            resolved[field] = stored_value(store, name)
        if not isinstance(resolved.get(field), str) or not resolved[field]:
            raise ZohoError("The saved Zoho Books account is missing an OAuth client value")
    return resolved


def credential_name(value):
    if not isinstance(value, str):
        raise argparse.ArgumentTypeError("Expected the name of a stored credential")
    try:
        return check_name(value)
    except CredentialError as exc:
        raise argparse.ArgumentTypeError(str(exc)) from None


def load_profile(store, key):
    result = store.lookup(key)
    if not result.value:
        raise ZohoError("No account grant is saved. Run setup-zoho-books first.")
    try:
        data = json.loads(result.value)
        if data["region"] not in DOMAINS:
            raise ValueError
        numeric_id(data["organization_id"])
        if not isinstance(data["refresh_token"], str) or not data["refresh_token"]:
            raise ValueError
        for field in CLIENT_FIELDS:
            if f"{field}_key" in data:
                credential_name(data[f"{field}_key"])
    except (ValueError, KeyError, TypeError, argparse.ArgumentTypeError):
        raise ZohoError("The saved Zoho Books account is incomplete or invalid") from None
    return resolve_client(store, data), result.source


def main():
    parser = argparse.ArgumentParser(description="Connect a Zoho Books organization and verify access with read calls")
    parser.add_argument("alias", type=key_for)
    parser.add_argument("--region", required=True, choices=DOMAINS)
    target = parser.add_mutually_exclusive_group(required=True)
    target.add_argument("--organization-id", type=numeric_id)
    target.add_argument("--organization-name")
    access = parser.add_mutually_exclusive_group()
    access.add_argument("--finance", action="store_true", help="Use settings, banking, and accountant read scopes")
    access.add_argument("--bookkeeping", action="store_true",
                        help="Also request bookkeeping scopes and verify with read calls")
    for field in ("client-id", "client-secret"):
        source = parser.add_mutually_exclusive_group(required=True)
        source.add_argument(f"--{field}-file", type=Path)
        source.add_argument(f"--{field}-key", type=credential_name)
    grant = parser.add_mutually_exclusive_group(required=True)
    grant.add_argument("--grant-code-file", type=Path)
    grant.add_argument("--grant-code-key", type=credential_name)
    args = parser.parse_args()
    finance = args.finance or args.bookkeeping
    if args.organization_name and not finance:
        parser.error("--organization-name requires --finance or --bookkeeping")
    try:
        store = Store()
        if store.lookup(args.alias).value:
            raise ZohoError("That account alias already has a grant. Use a new alias for setup.")
        profile = {"region": args.region, "organization_id": args.organization_id,
                   "finance": finance, "bookkeeping": args.bookkeeping}
        for field in CLIENT_FIELDS:
            name = getattr(args, f"{field}_key")
            if name:
                profile[f"{field}_key"] = name
            else:
                profile[field] = getattr(args, f"{field}_file").read_text().strip()
        code = (stored_value(store, args.grant_code_key) if args.grant_code_key
                else args.grant_code_file.read_text()).strip()
        if not code:
            raise ZohoError("The OAuth grant code is empty")
        tokens = token_for(resolve_client(store, profile), code=code)
        profile["refresh_token"] = tokens.get("refresh_token")
        if not profile["refresh_token"]:
            raise ZohoError("Zoho did not return a refresh token. Create a fresh Self Client grant.")
        access_token = tokens["access_token"]
        if args.organization_name:
            profile["organization_id"] = organization_id_for(profile, access_token, args.organization_name)
        elif finance:
            read_books(profile, access_token, "/organizations")
        read_books(profile, access_token, "/bankaccounts", page=1, per_page=1)
        if finance:
            read_books(profile, access_token, "/chartofaccounts", page=1, per_page=1)
        notices = store.save(args.alias, json.dumps(profile))
        _, source = load_profile(store, args.alias)
        print(json.dumps({"status": "verified", "source": source, "notices": notices}))
    except (CredentialError, OSError, ZohoError) as exc:
        message = str(exc) if isinstance(exc, (CredentialError, ZohoError)) else "Could not read an OAuth input file"
        parser.exit(1, f"Zoho Books setup: {message}\n")


if __name__ == "__main__":
    main()

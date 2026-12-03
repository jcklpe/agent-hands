"""Bounded Eventbrite HTTPS transport and local provider credential access."""
import json
import re
import ssl
import os
from pathlib import Path
import sys
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import build_opener, HTTPRedirectHandler, HTTPSHandler, ProxyHandler, Request


class Error(ValueError):
    pass


class ProviderError(Error):
    def __init__(self, status, method, path):
        self.status = status
        super().__init__(f"Eventbrite HTTP {status} for {method} {path.split('?')[0]}. Check access and the request status before retrying.")


def identifier(value):
    if not isinstance(value, str) or not re.fullmatch(r'[1-9][0-9]*', value):
        raise Error("An explicit positive numeric Eventbrite ID is required.")
    return value


def fill_from_credentials_store(names):
    """Re-run this program once through the shared credentials store so the named keys arrive in its environment. Returns, changing nothing, when setup-credentials is not installed or the program already ran through it."""
    scripts = Path(__file__).resolve().parents[2] / 'setup-credentials/scripts'
    if not (scripts / 'credentials_core.py').is_file():
        return
    if str(scripts) not in sys.path:
        sys.path.append(str(scripts))
    from credentials_core import reexec_with
    reexec_with(names)


def token(profile):
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,63}', profile):
        raise Error("Invalid local profile name.")
    shared = Path(__file__).resolve().parents[2] / 'setup-agent-hands/scripts'
    if str(shared) not in sys.path:
        sys.path.insert(0, str(shared))
    from private_settings import env_values, safe

    config = Path(os.environ.get('AGENT_HANDS_STATE_DIR', Path.home() / '.agent-hands')) / 'eventbrite/config'
    filename = '.env' if profile == 'default' else '.env.' + profile
    path = safe(config / filename)
    secret = os.environ.get('EVENTBRITE_PRIVATE_TOKEN') if profile == 'default' else None
    if secret is None and path.exists():
        for item in (config, path):
            if item.stat().st_uid != os.getuid() or item.stat().st_mode & 0o077:
                raise Error("Eventbrite configuration requires an owner-only directory and file.")
        if not path.is_file():
            raise Error("Expected an Eventbrite .env file.")
        secret = env_values(path).get('EVENTBRITE_PRIVATE_TOKEN')
    if not secret and profile == 'default':
        fill_from_credentials_store(['EVENTBRITE_PRIVATE_TOKEN'])
    if not secret or not re.fullmatch(r'[A-Za-z0-9._~-]+', secret):
        raise Error("Missing or invalid local Eventbrite private token. See setup-eventbrite/SKILL.md.")
    return secret


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


class API:
    def __init__(self, secret):
        self.secret = secret
        # Configure a verified client context explicitly. The default context factory
        # can inherit a TLS session-key log path from the calling shell.
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        context.load_default_certs()
        self.opener = build_opener(ProxyHandler({}), NoRedirect(), HTTPSHandler(context=context))

    def call(self, path, body=None):
        headers = {'Authorization': 'Bearer ' + self.secret, 'Accept': 'application/json'}
        if body is not None:
            headers['Content-Type'] = 'application/json'
        req = Request("https://www.eventbriteapi.com/v3/" + path,
                      data=None if body is None else json.dumps(body).encode(),
                      headers=headers)
        try:
            with self.opener.open(req, timeout=30) as response:
                result = json.load(response)
        except HTTPError as exc:
            raise ProviderError(exc.code, req.get_method(), path) from None
        except (URLError, OSError, ValueError) as exc:
            raise Error(f"Eventbrite transport or response failure ({type(exc).__name__}).") from None
        if not isinstance(result, dict):
            raise Error("Unexpected Eventbrite response.")
        return result

    def items(self, path, key, id_field="id"):
        result, seen = [], set()
        page = 1
        query = {}
        while True:
            payload = self.call(path + ('?' + urlencode(query) if query else ''))
            rows = payload.get(key)
            info = payload.get('pagination')
            if not isinstance(rows, list) or not isinstance(info, dict):
                raise Error("Incomplete Eventbrite list response.")
            for row in rows:
                row_id = identifier(row[id_field])
                if row_id in seen:
                    raise Error("Duplicate item across pages. Refresh the list.")
                seen.add(row_id)
                result.append(row)
            more = info.get('has_more_items')
            if more is None and isinstance(info.get('page_count'), int):
                more = page < info['page_count']
            if more is False:
                return result
            if more is not True or not rows:
                raise Error("Incomplete Eventbrite pagination.")
            page += 1
            cursor = info.get('continuation')
            query = {'continuation': cursor} if cursor else {'page': page}

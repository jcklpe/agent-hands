"""Offline checks for sensitive token storage and trusted OAuth destinations."""
import contextlib
import importlib.util
import io
import json
import os
from pathlib import Path
import stat
import tempfile
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location('oauth', Path(__file__).parents[1] / 'scripts/oauth.py')
oauth = importlib.util.module_from_spec(spec)
spec.loader.exec_module(oauth)


class OAuthTests(unittest.TestCase):
    def test_atomic_private_token_and_failure_preservation(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'token.json'
            path.write_text('{"previous": true}')
            replace = os.replace
            def inspect(source, destination):
                self.assertEqual(stat.S_IMODE(os.stat(source).st_mode), 0o600)
                replace(source, destination)
            mask = os.umask(0)
            try:
                with patch.object(oauth.os, 'replace', side_effect=inspect):
                    oauth.write_token(path, {'access_token': 'synthetic-access'})
            finally:
                os.umask(mask)
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
            previous = path.read_bytes()
            with patch.object(oauth.os, 'replace', side_effect=OSError('synthetic failure')):
                with self.assertRaises(OSError):
                    oauth.write_token(path, {'access_token': 'synthetic-replacement'})
            self.assertEqual(path.read_bytes(), previous)
            self.assertEqual(list(Path(directory).glob('.google-token-*')), [])

    def test_refresh_retains_refresh_token(self):
        with tempfile.TemporaryDirectory() as directory:
            token = Path(directory) / 'token.json'
            oauth.write_token(token, {'refresh_token': 'synthetic-refresh'})
            with patch.object(oauth, 'load_credentials', return_value={'client_id': 'synthetic-client', 'token_uri': 'https://oauth2.googleapis.com/token'}), patch.object(oauth, 'post_form', return_value={'access_token': 'synthetic-access', 'expires_in': 3600}):
                with contextlib.redirect_stdout(io.StringIO()) as output:
                    oauth.access_token('unused', token)
            self.assertEqual(output.getvalue(), 'synthetic-access\n')
            self.assertEqual(json.loads(token.read_text())['refresh_token'], 'synthetic-refresh')

    def test_non_google_token_endpoint_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            credentials = Path(directory) / 'credentials.json'
            credentials.write_text(json.dumps({'client_id': 'synthetic-client', 'auth_uri': 'https://accounts.google.com/o/oauth2/auth', 'token_uri': 'https://example.com/collect'}))
            with self.assertRaisesRegex(ValueError, 'Unexpected Google token endpoint'):
                oauth.load_credentials(credentials)


CLIENT = {'client_id': 'synthetic-client', 'auth_uri': 'https://accounts.google.com/o/oauth2/auth', 'token_uri': 'https://oauth2.googleapis.com/token'}


class FakeStore:
    """Stands in for an Infisical-backed credentials store."""

    def __init__(self, values=None):
        self.values = dict(values or {})
        self.infisical = True

    def save(self, name, value):
        self.values[name] = value
        return []


class StoreTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.dir = Path(directory.name)
        self.store = FakeStore()
        for name, value in (('infisical_store', lambda: self.store), ('stored_value', lambda key: self.store.values.get(key))):
            patcher = patch.object(oauth, name, side_effect=value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_names_follow_the_token_file(self):
        self.assertEqual(oauth.refresh_token_name('/x/google-personal-token.json'), 'GOOGLE_REFRESH_TOKEN_PERSONAL')
        self.assertEqual(oauth.refresh_token_name('/x/google-open-austin-groups-token.json'), 'GOOGLE_REFRESH_TOKEN_OPEN_AUSTIN_GROUPS')
        self.assertEqual(oauth.refresh_token_name('/x/google-token.json'), 'GOOGLE_REFRESH_TOKEN')

    def test_move_keeps_only_the_name_and_refresh_reads_the_store(self):
        token = self.dir / 'google-personal-token.json'
        oauth.write_token(token, {'refresh_token': 'synthetic-refresh', 'access_token': 'old', 'expires_at': '2000-01-01T00:00:00Z'})
        with contextlib.redirect_stdout(io.StringIO()) as output:
            oauth.move_refresh_token(token)
        self.assertEqual(json.loads(output.getvalue()), {'status': 'moved', 'name': 'GOOGLE_REFRESH_TOKEN_PERSONAL'})
        saved = json.loads(token.read_text())
        self.assertNotIn('refresh_token', saved)
        self.assertEqual(saved['refresh_token_name'], 'GOOGLE_REFRESH_TOKEN_PERSONAL')
        self.assertEqual(self.store.values['GOOGLE_REFRESH_TOKEN_PERSONAL'], 'synthetic-refresh')
        sent = []
        def post(url, fields):
            sent.append(fields)
            return {'access_token': 'synthetic-access', 'expires_in': 3600}
        with patch.object(oauth, 'load_credentials', return_value=CLIENT), patch.object(oauth, 'post_form', side_effect=post):
            with contextlib.redirect_stdout(io.StringIO()) as output:
                oauth.access_token('unused', token)
        self.assertEqual(output.getvalue(), 'synthetic-access\n')
        self.assertEqual(sent[0]['refresh_token'], 'synthetic-refresh')
        self.assertNotIn('refresh_token', json.loads(token.read_text()))

    def test_move_does_not_change_the_file_when_the_store_does_not_read_back(self):
        token = self.dir / 'google-ut-token.json'
        oauth.write_token(token, {'refresh_token': 'synthetic-refresh'})
        self.store.save = lambda name, value: []
        before = token.read_text()
        with self.assertRaisesRegex(ValueError, 'did not read back'):
            oauth.move_refresh_token(token)
        self.assertEqual(token.read_text(), before)

    def test_rotated_refresh_token_is_saved_to_the_store(self):
        token = self.dir / 'google-ut-token.json'
        oauth.write_token(token, {'refresh_token_name': 'GOOGLE_REFRESH_TOKEN_UT'})
        self.store.values['GOOGLE_REFRESH_TOKEN_UT'] = 'synthetic-old'
        with patch.object(oauth, 'load_credentials', return_value=CLIENT), patch.object(oauth, 'post_form', return_value={'access_token': 'a', 'expires_in': 3600, 'refresh_token': 'synthetic-new'}):
            oauth.refresh('unused', token)
        self.assertEqual(self.store.values['GOOGLE_REFRESH_TOKEN_UT'], 'synthetic-new')
        self.assertNotIn('refresh_token', json.loads(token.read_text()))

    def test_new_machine_rebuilds_the_token_file_from_the_store(self):
        token = self.dir / 'google-personal-token.json'
        self.store.values['GOOGLE_REFRESH_TOKEN_PERSONAL'] = 'synthetic-refresh'
        sent = []
        def post(url, fields):
            sent.append(fields)
            return {'access_token': 'synthetic-access', 'expires_in': 3600, 'scope': 's'}
        with patch.object(oauth, 'load_credentials', return_value=CLIENT), patch.object(oauth, 'post_form', side_effect=post):
            with contextlib.redirect_stdout(io.StringIO()) as output:
                oauth.access_token('unused', token)
        self.assertEqual(output.getvalue(), 'synthetic-access\n')
        self.assertEqual(sent[0]['refresh_token'], 'synthetic-refresh')
        saved = json.loads(token.read_text())
        self.assertEqual(saved['refresh_token_name'], 'GOOGLE_REFRESH_TOKEN_PERSONAL')
        self.assertNotIn('refresh_token', saved)

    def test_new_machine_without_a_stored_token_asks_to_sign_in(self):
        token = self.dir / 'google-ut-token.json'
        with patch.object(oauth, 'load_credentials', return_value=CLIENT), self.assertRaisesRegex(ValueError, 'GOOGLE_REFRESH_TOKEN_UT is not in the credentials store'):
            oauth.refresh('unused', token)
        self.assertFalse(token.exists())

    def test_missing_or_revoked_sign_in_asks_to_sign_in_again(self):
        token = self.dir / 'google-ut-token.json'
        oauth.write_token(token, {'refresh_token_name': 'GOOGLE_REFRESH_TOKEN_UT'})
        with patch.object(oauth, 'load_credentials', return_value=CLIENT):
            with self.assertRaisesRegex(ValueError, 'sign in again'):
                oauth.refresh('unused', token)
            self.store.values['GOOGLE_REFRESH_TOKEN_UT'] = 'synthetic-revoked'
            error = oauth.urllib.error.HTTPError('https://oauth2.googleapis.com/token', 400, 'Bad Request', {}, io.BytesIO(b'{"error": "invalid_grant"}'))
            with patch.object(oauth, 'post_form', side_effect=error):
                with self.assertRaisesRegex(ValueError, 'sign in again') as raised:
                    oauth.refresh('unused', token)
        self.assertNotIn('synthetic-revoked', str(raised.exception))

    def test_new_sign_in_saves_to_the_store(self):
        token = self.dir / 'google-open-austin-token.json'
        class Server:
            def __init__(self, *args):
                self.timeout = None
                self.oauth_result = None
            def handle_request(self):
                self.oauth_result = {'code': 'synthetic-code', 'state': state[0]}
            def server_close(self):
                pass
        state = []
        def token_url(*args, **kwargs):
            state.append('fixed-state')
            return 'fixed-state'
        with patch.object(oauth, 'load_credentials', return_value=CLIENT), patch.object(oauth.http.server, 'HTTPServer', Server), patch.object(oauth.webbrowser, 'open', return_value=True), patch.object(oauth.secrets, 'token_urlsafe', side_effect=token_url), patch.object(oauth, 'post_form', return_value={'access_token': 'a', 'refresh_token': 'synthetic-fresh', 'expires_in': 3600, 'scope': 's'}):
            with contextlib.redirect_stdout(io.StringIO()):
                oauth.auth('unused', token, ['s'])
        saved = json.loads(token.read_text())
        self.assertNotIn('refresh_token', saved)
        self.assertEqual(saved['refresh_token_name'], 'GOOGLE_REFRESH_TOKEN_OPEN_AUSTIN')
        self.assertEqual(self.store.values['GOOGLE_REFRESH_TOKEN_OPEN_AUSTIN'], 'synthetic-fresh')

    def test_client_file_round_trip_through_the_store(self):
        credentials = self.dir / 'google-credentials.json'
        credentials.write_text(json.dumps({'installed': CLIENT}))
        with contextlib.redirect_stdout(io.StringIO()):
            oauth.store_client(credentials)
        self.assertTrue(credentials.exists())
        self.assertEqual(oauth.load_credentials(self.dir / 'absent.json')['client_id'], 'synthetic-client')


if __name__ == '__main__':
    unittest.main()

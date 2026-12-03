"""Exercise the production parser, HTTP request construction and receipt store offline."""
import copy
import html
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from urllib.parse import urlsplit

import sys
sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import eventbrite as cli
from eventbrite_api import API, Error, NoRedirect


EVENT = {'name': 'Arts & crafts', 'summary': 'Workshop', 'currency': 'USD',
         'start': {'utc': '2030-06-08T23:00:00Z', 'timezone': 'America/Chicago'},
         'end': {'utc': '2030-06-09T01:00:00Z', 'timezone': 'America/Chicago'}}
FREE = {'name': 'General', 'free': True, 'quantity_total': 20}


class Service:
    def __init__(self):
        self.events = {}
        self.tickets = {}
        self.pages = {}
        self.posts = []
        self.account = '1'
        self.counter = 10
        self.lose_response = False
        self.skip_save = False

    def new_id(self):
        self.counter += 1
        return str(self.counter)

    def open(self, req, timeout):
        url = urlsplit(req.full_url)
        if url.hostname == 'www.eventbrite.com' and url.path == '/image-bff/api/upload':
            assert req.get_header('Authorization') is None
            assert b'filename="image.png"' in req.data and b'fixture-image' in req.data
            return io.BytesIO()
        assert (url.scheme, url.hostname, req.get_header('Authorization')) == (
            'https', 'www.eventbriteapi.com', 'Bearer synthetic')
        path = url.path.removeprefix('/v3/').strip('/').split('/')
        def listing(key, data):
            return {key: data, 'pagination': {'has_more_items': False}}
        res = None
        if req.data is None:
            if path == ['media', 'upload']:
                assert req.get_header('Content-type') is None
                assert url.query in ('type=image-event-logo', 'type=image-structured-content')
                res = {'upload_url': 'https://www.eventbrite.com/image-bff/api/upload',
                       'upload_method': 'POST', 'upload_data': {'key': 'synthetic'},
                       'file_parameter_name': 'file', 'upload_token': 'upload-fixture'}
            elif path == ['media', '99']:
                res = {'id': '99'}
            elif path == ['users', 'me']:
                res = {'id': self.account, 'name': 'Organizer'}
            elif path == ['users', 'me', 'organizations']:
                if not url.query:
                    res = {'organizations': [{'id': '3'}], 'pagination': {'has_more_items': True, 'continuation': 'x y'}}
                else:
                    assert url.query == 'continuation=x+y'
                    res = listing('organizations', [{'id': '2'}])
            elif path == ['organizations', '2', 'events']:
                res = listing('events', list(self.events.values()))
            elif path[0] == 'events':
                eid = path[1]
                if len(path) == 2:
                    res = self.events[eid]
                elif path[2:] == ['ticket_classes']:
                    res = listing('ticket_classes', list(self.tickets[eid].values()))
                elif path[2] == 'ticket_classes':
                    res = self.tickets[eid][path[3]]
                elif path[2:] == ['structured_content', 'edit']:
                    res = self.pages[eid]
        else:
            body = json.loads(req.data)
            self.posts.append((url.path, body))
            if path == ['media', 'upload']:
                assert body == {'upload_token': 'upload-fixture'}
                res = {'id': '99'}
            elif path == ['organizations', '2', 'events']:
                eid = self.new_id()
                self.events[eid] = {'id': eid, 'organization_id': '2', 'status': 'draft', 'is_series': False}
                self.tickets[eid] = {}
                self.pages[eid] = {'page_version_number': '0', 'modules': [], 'widgets': []}
                res = self.events[eid]
                self.set_event(res, body['event'])
            elif path[0] == 'events':
                eid = path[1]
                if len(path) == 2:
                    res = self.events[eid]
                    if not self.skip_save:
                        self.set_event(res, body['event'])
                elif path[2:] == ['copy']:
                    assert body == {}
                    new_id = self.new_id()
                    res = dict(self.events[eid], id=new_id, status='draft')
                    self.events[new_id] = res
                    self.tickets[new_id] = {}
                    for ticket in self.tickets[eid].values():
                        tid = self.new_id()
                        self.tickets[new_id][tid] = dict(ticket, id=tid, event_id=new_id)
                    self.pages[new_id] = copy.deepcopy(self.pages[eid])
                elif path[2] == 'ticket_classes':
                    tid = path[3] if len(path) == 4 else self.new_id()
                    res = self.tickets[eid].setdefault(tid, {'id': tid, 'event_id': eid})
                    res.update(body['ticket_class'])
                    if 'cost' in body['ticket_class']:
                        currency, value = body['ticket_class']['cost'].split(',')
                        res.update(cost={'currency': currency, 'value': int(value)}, free=False)
                elif path[2] == 'structured_content':
                    assert body['publish'] is True
                    res = self.pages[eid] = {'page_version_number': path[3], 'modules': body['modules']}
            if self.lose_response:
                raise OSError('simulated loss after write')
        assert res is not None, (req.get_method(), path)
        return io.BytesIO(json.dumps(res).encode())

    @staticmethod
    def set_event(event, data):
        event.update(data)
        if 'name' in data:
            event['name'] = {'text': html.unescape(data['name']['html']), 'html': data['name']['html']}


class DraftTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        env = patch.dict(os.environ, {'AGENT_HANDS_STATE_DIR': str(self.root)})
        env.start()
        self.addCleanup(env.stop)
        old = os.umask(0o077)
        self.addCleanup(os.umask, old)
        self.service = Service()
        self.api = API('synthetic')
        self.api.opener = self.service

    def call(self, *args):
        return cli.run(cli.parser().parse_args(args), self.api)

    def plan(self, command, spec, *target):
        args = [command, '2', *target]
        if spec is not None:
            path = self.root / 'spec.json'
            path.write_text(json.dumps(spec))
            args.append(str(path))
        return self.call(*args)['receipt']

    def create(self):
        return self.call('apply', self.plan('create', EVENT))['event_id']

    def test_full_draft_workflow(self):
        eid = self.create()
        self.assertEqual(self.call('events', '2')[0]['id'], eid)
        free = self.call('apply', self.plan('add-ticket', FREE, eid))
        price = {'name': 'Supporter', 'quantity_total': 4, 'cost': 'USD,1000'}
        self.call('apply', self.plan('add-ticket', price, eid))
        copied = self.call('apply', self.plan('copy', None, eid))
        dup = copied['event_id']
        self.assertNotEqual(eid, dup)
        self.assertEqual(len(copied['tickets']), 2)
        spec = {'name': 'June meetup', 'summary': 'New date', 'capacity': 50}
        self.call('apply', self.plan('edit', spec, dup))
        tid = copied['tickets'][0]['id']
        self.call('apply', self.plan('edit-ticket', {'quantity_total': 40}, dup, tid))
        for text in ('<p>Hello!</p>', '<p>New description</p>'):
            self.call('apply', self.plan('description', {'html': text}, dup))
        got = self.call('show', '2', dup)
        self.assertEqual(got['event']['name']['text'], spec['name'])
        self.assertEqual(got['tickets'][0]['quantity_total'], 40)
        self.assertEqual(self.call('show', '2', eid)['tickets'][0]['id'], free['ticket_id'])
        self.assertEqual(self.service.events[eid]['name']['text'], EVENT['name'])

    def test_photo_workflow(self):
        eid = self.create()
        image = self.root / 'example.png'
        image.write_bytes(b'\x89PNG\r\n\x1a\nfixture-image')
        self.call('apply', self.plan('description', {'html': '<p>Welcome</p>'}, eid))
        original = copy.deepcopy(self.service.pages[eid]['modules'])
        for placement in ('cover', 'inline-photo'):
            key = self.plan('upload-image', {'file': str(image), 'placement': placement}, eid)
            media_id = self.call('apply', key)['image_id']
            key = self.plan(placement, {'image_id': media_id}, eid)
            self.assertEqual(self.call('apply', key)['image_id'], media_id)
            self.assertEqual(self.call('check', key)['state'], 'verified')
        self.assertEqual(self.service.events[eid]['logo_id'], '99')
        self.assertEqual(self.service.pages[eid]['modules'][:-1], original)
        self.service.pages[eid]['modules'][0]['resource_uris'] = {'self': 'module/123/'}
        self.assertEqual(self.call('check', key)['state'], 'verified')
        self.service.pages[eid]['modules'][0]['data']['body']['text'] = 'changed'
        with self.assertRaisesRegex(Error, 'Readback unverified'):
            self.call('check', key)

    def test_changed_image_refused_before_upload(self):
        eid = self.create()
        image = self.root / 'example.jpg'
        image.write_bytes(b'\xff\xd8\xfforiginal')
        key = self.plan('upload-image', {'file': str(image), 'placement': 'cover'}, eid)
        image.write_bytes(b'\xff\xd8\xffreplacement')
        with self.assertRaisesRegex(Error, 'changed after preview'):
            self.call('apply', key)
        self.assertEqual(len(self.service.posts), 1)

    def test_description_receipt_after_provider_version_advance(self):
        eid = self.create()
        key = self.plan('description', {'html': '<p>Hello</p>'}, eid)
        self.call('apply', key)
        page = self.service.pages[eid]
        page['page_version_number'] = str(int(page['page_version_number']) + 1)
        self.assertEqual(self.call('check', key)['state'], 'verified')
        page['modules'][0]['data']['body']['alignment'] = 'right'
        with self.assertRaisesRegex(Error, 'Readback unverified'):
            self.call('check', key)
        page['modules'][0]['data']['body']['alignment'] = 'left'
        page['page_version_number'] = '0'
        with self.assertRaisesRegex(Error, 'Unexpected saved description version'):
            self.call('check', key)

    def test_lost_create_reply_never_reposts(self):
        key = self.plan('create', EVENT)
        self.service.lose_response = True
        with self.assertRaisesRegex(Error, 'outcome unverified'):
            self.call('apply', key)
        with self.assertRaisesRegex(Error, 'Outcome unknown'):
            self.call('apply', key)
        self.assertEqual(self.plan('create', EVENT), key)
        self.assertEqual(len(self.service.posts), 1)

    def test_lost_edit_reply_reconciles(self):
        eid = self.create()
        key = self.plan('edit', {'summary': 'Updated'}, eid)
        self.service.lose_response = True
        with self.assertRaises(Error):
            self.call('apply', key)
        self.assertEqual(self.call('check', key)['state'], 'verified')
        self.call('apply', key)
        self.assertEqual(len(self.service.posts), 2)

    def test_false_success_and_stale_preview(self):
        eid = self.create()
        key = self.plan('edit', {'summary': 'Updated'}, eid)
        self.service.events[eid]['summary'] = 'Another editor'
        with self.assertRaisesRegex(Error, 'changed after preview'):
            self.call('apply', key)
        self.service.skip_save = True
        second = self.plan('edit', {'summary': 'Updated'}, eid)
        with self.assertRaisesRegex(Error, 'Readback unverified'):
            self.call('apply', second)
        with self.assertRaisesRegex(Error, 'Readback unverified'):
            self.call('check', second)
        self.assertEqual(len(self.service.posts), 2)

    def test_guards(self):
        eid = self.create()
        with self.assertRaisesRegex(Error, 'Organization missing'):
            self.call('copy', '77', eid)
        self.service.events[eid]['status'] = 'live'
        with self.assertRaisesRegex(Error, 'unpublished'):
            self.plan('edit', {'summary': 'Changed'}, eid)
        self.service.events[eid]['status'] = 'draft'
        self.service.events[eid]['organization_id'] = '3'
        with self.assertRaisesRegex(Error, 'organization mismatch'):
            self.plan('edit', {'summary': 'Changed'}, eid)
        self.service.events[eid]['organization_id'] = '2'
        self.service.pages[eid]['widgets'] = [{'type': 'faq'}]
        with self.assertRaisesRegex(Error, 'widgets'):
            self.plan('description', {'html': 'Text'}, eid)
        self.service.events[eid]['is_series'] = True
        with self.assertRaisesRegex(Error, 'standalone'):
            self.plan('copy', None, eid)
        self.assertEqual(len(self.service.posts), 1)

    def test_invalid_specs(self):
        eid = self.create()
        for command, spec in [('edit', {'start': {'utc': '2030-01-01T00:00:00Z'}}),
                              ('edit', {'publish': True}), ('add-ticket', {'quantity_total': -1}),
                              ('add-ticket', dict(FREE, cost='USD,500')),
                              ('edit', {'start': dict(EVENT['start'], timezone='Invalid/Test')})]:
            with self.subTest(spec=spec), self.assertRaises(ValueError):
                self.plan(command, spec, eid)
        self.assertEqual(len(self.service.posts), 1)

    def test_copy_verification_detects_missing_ticket(self):
        source = self.create()
        self.call('apply', self.plan('add-ticket', FREE, source))
        key = self.plan('copy', None, source)
        result = self.call('apply', key)
        self.service.tickets[result['event_id']].clear()
        count = len(self.service.posts)
        with self.assertRaisesRegex(Error, 'ticket classes differ'):
            self.call('check', key)
        self.assertEqual(self.call('receipts')[0]['state'], 'unverified')
        self.assertEqual(len(self.service.posts), count)

    def test_first_description_page_and_denied_reads(self):
        from urllib.error import HTTPError
        eid = self.create()
        original = self.service.open
        status = 403
        def no_page(request, timeout):
            if request.full_url.endswith('structured_content/edit/'):
                raise HTTPError(request.full_url, status, 'fixture', {}, None)
            return original(request, timeout)
        with patch.object(self.service, 'open', side_effect=no_page):
            with self.assertRaisesRegex(Error, '403'):
                self.plan('description', {'html': '<p>Hello</p>'}, eid)
            status = 404
            key = self.plan('description', {'html': '<p>Hello</p>'}, eid)
        result = self.call('apply', key)
        self.assertEqual(result['state'], 'verified')
        self.assertEqual(self.service.posts[-1][0], f'/v3/events/{eid}/structured_content/1/')

    def test_existing_ticket_price_and_scope(self):
        eid = self.create()
        tid = self.call('apply', self.plan('add-ticket', FREE, eid))['ticket_id']
        self.call('apply', self.plan('edit-ticket', {'cost': 'USD,2500'}, eid, tid))
        self.assertEqual(self.call('show', '2', eid)['tickets'][0]['cost']['value'], 2500)
        self.service.tickets[eid][tid]['event_id'] = '999'
        with self.assertRaisesRegex(Error, 'parent event'):
            self.plan('edit-ticket', {'name': 'Something else'}, eid, tid)

    def test_local_receipt_permissions_and_concurrent_apply(self):
        key = self.plan('create', EVENT)
        db = self.root / 'eventbrite' / 'drafts.sqlite3'
        self.assertEqual(db.stat().st_mode & 0o777, 0o600)
        self.assertEqual(self.call('receipts')[0]['id'], key)
        with cli.dispatch_lock(), self.assertRaisesRegex(Error, 'Another Eventbrite write'):
            self.call('apply', key)
        self.assertEqual(self.call('receipts')[0]['state'], 'preview')
        self.assertEqual(len(self.service.posts), 0)
        eid = self.call('apply', key)['event_id']
        self.assertEqual(self.call('apply', key)['event_id'], eid)
        self.assertEqual(len(self.service.posts), 1)

    def test_http_error_omits_credential_and_response_body(self):
        from urllib.error import HTTPError
        failure = HTTPError('https://www.eventbriteapi.com/v3/users/me/', 403, 'denied', {},
                            io.BytesIO(b'synthetic-private-diagnostic'))
        with patch.object(self.api.opener, 'open', side_effect=failure), self.assertRaises(Error) as raised:
            self.call('whoami')
        self.assertIn('403', str(raised.exception))
        self.assertNotIn('synthetic', str(raised.exception))

    def test_copy_omits_raw_financial_data_from_preview_and_database(self):
        eid = self.create()
        self.service.events[eid]['payout_method'] = {'bank_reference': 'synthetic-payout-marker'}
        key = self.plan('copy', None, eid)
        db = cli.journal()
        try:
            plan = db.execute('SELECT plan FROM requests WHERE id=?', (key,)).fetchone()[0]
            self.assertNotIn('synthetic-payout-marker', plan)
            self.assertNotIn('bank_reference', plan)
        finally:
            db.close()
        response = self.call('apply', key)
        self.assertEqual(response['verified_inherited_settings'], ['payout_method'])
        self.service.events[response['event_id']]['payout_method'] = {'bank_reference': 'changed'}
        with self.assertRaisesRegex(Error, 'payout_method was not verified'):
            self.call('check', key)

    def test_tls_credentials_stay_out_of_session_key_logs(self):
        import ssl
        from urllib.request import HTTPSHandler
        log = self.root / 'tls.log'
        with patch.dict(os.environ, {'SSLKEYLOGFILE': str(log)}):
            api = API('synthetic')
        handler = next(h for h in api.opener.handlers if isinstance(h, HTTPSHandler))
        self.assertTrue(handler._context.check_hostname)
        self.assertEqual(handler._context.verify_mode, ssl.CERT_REQUIRED)
        self.assertIsNone(getattr(handler._context, 'keylog_filename', None))
        self.assertFalse(log.exists())

    def test_receipt_storage_guards(self):
        (self.root / '.git').mkdir()
        with self.assertRaisesRegex(ValueError, 'checkout'):
            self.call('receipts')
        (self.root / '.git').rmdir()
        directory = self.root / 'eventbrite'
        directory.mkdir(mode=0o700)
        database = directory / 'drafts.sqlite3'
        database.symlink_to(self.root / 'elsewhere')
        with self.assertRaisesRegex(ValueError, 'symlink'):
            self.call('receipts')
        database.unlink()
        directory.chmod(0o755)
        with self.assertRaisesRegex(ValueError, 'owner-only'):
            self.call('receipts')

    def test_private_env_profiles(self):
        config = self.root / 'eventbrite/config'
        config.mkdir(parents=True, mode=0o700)
        path = config / '.env.team'
        path.write_text('EVENTBRITE_PRIVATE_TOKEN=synthetic-file-value')
        path.chmod(0o600)
        with patch.dict(os.environ, {'EVENTBRITE_PRIVATE_TOKEN': 'synthetic-env-value'}):
            self.assertEqual(cli.token('default'), 'synthetic-env-value')
            self.assertEqual(cli.token('team'), 'synthetic-file-value')
            with self.assertRaises(Error):
                cli.token('missing')
            path.chmod(0o644)
            with self.assertRaisesRegex(Error, 'owner-only'):
                cli.token('team')

    def test_default_profile_fills_a_missing_token_from_the_credentials_store(self):
        import eventbrite_api
        environment = {key: value for key, value in os.environ.items() if key != 'EVENTBRITE_PRIVATE_TOKEN'}
        with patch.dict(os.environ, environment, clear=True), patch.object(eventbrite_api, 'fill_from_credentials_store') as fill:
            with self.assertRaises(Error):
                cli.token('default')
            fill.assert_called_once_with(['EVENTBRITE_PRIVATE_TOKEN'])
            fill.reset_mock()
            with self.assertRaises(Error):
                cli.token('team')
            fill.assert_not_called()

    def test_account_switch_and_redirect(self):
        key = self.plan('create', EVENT)
        self.service.account = '9'
        with self.assertRaisesRegex(Error, 'changed'):
            self.call('apply', key)
        self.assertIsNone(NoRedirect().redirect_request(None, None, None, None, None, None))
        self.assertFalse(self.service.posts)


if __name__ == '__main__':
    unittest.main()

#!/usr/bin/env python3
"""Offline Slack checks; all account identifiers and content are synthetic."""
import contextlib
import io
import tempfile
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import slack_messages as slack
import slack_auth as support

class ConversationReadsTest(unittest.TestCase):
    def setUp(self):
        self.calls = []
        self.responses = {}
        self.acct = {'alias': 'work', 'team_id': 'T1', 'user_id': 'U1'}
        for patcher in (patch.object(support, 'account', return_value=self.acct), patch.object(support, 'call', side_effect=self.call)):
            patcher.start()
            self.addCleanup(patcher.stop)

    def call(self, acct, method, params=None, json_body=False):
        self.calls.append((method, params or {}))
        self.assertIn(method, ('auth.test', 'conversations.list', 'conversations.members', 'conversations.history', 'search.messages', 'chat.getPermalink'))
        response = self.responses.get(method, {'team_id': 'T1', 'user_id': 'U1'} if method == 'auth.test' else {})
        if isinstance(response, Exception):
            raise response
        return response(params or {}) if callable(response) else response

    def run_cli(self, command, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = slack.main([command, 'work', *args], load_config=False)
        return code, out.getvalue(), err.getvalue()

    def test_discovery_pages_and_filters_existing_dm_and_group(self):
        self.responses['conversations.list'] = lambda p: ({'channels': [{'id': 'D1', 'is_im': True, 'user': 'U2'}, {'id': 'D2', 'is_im': True, 'user': 'U3'}], 'response_metadata': {'next_cursor': 'next'}} if not p.get('cursor') else {'channels': [{'id': 'G1', 'is_mpim': True, 'name': 'group'}, {'id': 'C1', 'name': 'general'}]})
        self.responses['conversations.members'] = {'members': ['U1', 'U2']}
        code, out, err = self.run_cli('conversations', '--types', 'im,mpim', '--user', 'U2')
        self.assertEqual(code, 0, err)
        self.assertIn('DM with U2 | id: D1', out)
        self.assertIn('group DM group | id: G1', out)
        self.assertNotIn('D2', out)
        self.assertNotIn('#general', out)
        self.assertEqual(self.calls[1][1]['types'], 'im,mpim')
        self.assertEqual(self.calls[2][1]['cursor'], 'next')

    def test_discovery_refuses_partial_results(self):
        self.responses['conversations.list'] = {'channels': [], 'has_more': True}
        code, out, err = self.run_cli('conversations')
        self.assertEqual(code, 1)
        self.assertEqual(out, '')
        self.assertIn('without a cursor', err)

    def test_history_bounds_cursor_thread_metadata_and_end(self):
        self.responses['conversations.history'] = {'messages': [{'ts': '1700000001.000001', 'user': 'U2', 'text': 'hello', 'reply_count': 2}], 'has_more': True, 'response_metadata': {'next_cursor': 'older'}}
        code, out, err = self.run_cli('history', '--channel', 'D1', '--limit', '20', '--cursor', 'start', '--oldest', '1700000000', '--latest', '1800000000', '--inclusive')
        self.assertEqual(code, 0, err)
        self.assertIn('Next cursor: older', out)
        self.assertIn('replies: 2', out)
        self.assertEqual(self.calls[-1][1], {'channel': 'D1', 'limit': 20, 'cursor': 'start', 'oldest': '1700000000', 'latest': '1800000000', 'inclusive': 'true'})
        self.responses['conversations.history'] = {'messages': []}
        self.assertIn('End of accessible history', self.run_cli('history', '--channel', 'D1')[1])

    def test_history_refuses_missing_cursor(self):
        self.responses['conversations.history'] = {'messages': [{'text': 'hidden partial'}], 'has_more': True}
        code, out, err = self.run_cli('history', '--channel', 'D1')
        self.assertEqual(code, 1)
        self.assertEqual(out, '')
        self.assertIn('narrow the time range', err)

    def test_search_page_and_permalink(self):
        self.responses['search.messages'] = {'messages': {'total': 30, 'paging': {'pages': 3}, 'matches': [{'channel': {'id': 'D1', 'name': 'U2'}, 'ts': '1700000001.000001', 'user': 'U2', 'text': 'hello', 'permalink': 'https://example.slack.com/actual-link'}]}}
        code, out, err = self.run_cli('search', 'from:<@U2>', '--page', '2', '--limit', '10')
        self.assertEqual(code, 0, err)
        self.assertIn('page 2 of 3; total 30', out)
        self.assertIn('https://example.slack.com/actual-link', out)
        self.assertEqual(self.calls[-1][1], {'query': 'from:<@U2>', 'count': 10, 'page': 2, 'sort': 'timestamp', 'sort_dir': 'desc', 'highlight': 'false'})
        self.responses['chat.getPermalink'] = {'permalink': 'https://example.slack.com/actual-link'}
        self.assertEqual(self.run_cli('permalink', '--channel', 'D1', '--ts', '1700000001.000001')[1].strip(), 'https://example.slack.com/actual-link')

    def test_missing_scope_reported_once_without_writes(self):
        for command, method, args in [('search', 'search.messages', ['hello']), ('history', 'conversations.history', ['--channel', 'D1']), ('conversations', 'conversations.list', [])]:
            self.calls.clear()
            self.responses[method] = support.SlackError('missing_scope (needed: read-scope)')
            code, _, err = self.run_cli(command, *args)
            self.assertEqual(code, 1)
            self.assertIn('needed: read-scope', err)
            self.assertEqual(sum(m == method for m, _ in self.calls), 1)

    def test_identity_mismatch_blocks_content_reads(self):
        self.responses['auth.test'] = {'team_id': 'T2', 'user_id': 'U1'}
        self.assertEqual(self.run_cli('history', '--channel', 'D1')[0], 1)
        self.assertEqual([m for m, _ in self.calls], ['auth.test'])

    def test_argument_bounds_before_api_calls(self):
        for args in (['history', 'work', '--channel', 'D1', '--limit', '0'], ['search', 'work', 'hello', '--page', '101'], ['conversations', 'work', '--types', 'invalid']):
            with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                slack.main(args)
        self.assertEqual(self.calls, [])

class SchedulingTest(unittest.TestCase):
    def setUp(self):
        self.acct = {'alias': 'work', 'team_id': 'T1', 'user_id': 'U1'}
        self.at = '2030-01-15T08:32:00-06:00'
        self.epoch = int(slack.schedule_time(self.at).timestamp())
        self.calls = []
        self.response = {'scheduled_message_id': 'Q1', 'channel': 'C1', 'post_at': self.epoch}
        for patcher in (patch.object(support, 'account', return_value=self.acct), patch.object(support, 'call', side_effect=self.call), patch.object(slack.time, 'time', return_value=self.epoch - 3600)):
            patcher.start()
            self.addCleanup(patcher.stop)

    def call(self, acct, method, params=None, json_body=False):
        self.calls.append((method, params, json_body))
        if method == 'auth.test':
            return {'team_id': 'T1', 'user_id': 'U1'}
        if method == 'conversations.info':
            return {'channel': {'name': 'general'}}
        if method == 'chat.scheduleMessage':
            if isinstance(self.response, Exception):
                raise self.response
            return self.response
        if method == 'chat.scheduledMessages.list':
            return {'scheduled_messages': [{'id': 'Q1', 'channel_id': 'C1', 'post_at': self.epoch, 'text': 'hello'}]}
        self.fail(f'Unexpected API method: {method}')

    def run_cli(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = slack.main(list(args), load_config=False)
        return code, out.getvalue(), err.getvalue()

    def schedule(self, *extra):
        return self.run_cli('schedule', 'work', '--channel', 'C1', '--at', self.at, '--text', 'hello', *extra)

    def test_preview_never_writes_and_shows_utc_conversion(self):
        code, out, err = self.schedule()
        self.assertEqual(code, 0, err)
        self.assertIn('2030-01-15T14:32:00+00:00', out)
        self.assertIn('nothing was scheduled', out)
        self.assertNotIn('chat.scheduleMessage', [m for m, _, _ in self.calls])

    def test_execute_schedules_once_with_exact_payload(self):
        code, out, err = self.schedule('--execute')
        self.assertEqual(code, 0, err)
        self.assertEqual(self.calls[-1], ('chat.scheduleMessage', {'channel': 'C1', 'text': 'hello', 'post_at': self.epoch}, True))
        self.assertIn('id=Q1', out)
        self.assertIn('Queued, not delivered', out)

    def test_missing_timezone_fails_before_api_or_payload(self):
        self.at = '2030-01-15T08:32:00'
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), self.assertRaises(SystemExit):
            slack.main(['schedule', 'work', '--channel', 'C1', '--at', self.at, '--text', 'hello', '--execute'], load_config=False)
        self.assertEqual(self.calls, [])
        self.assertEqual(out.getvalue(), '')
        self.assertIn('explicit UTC offset', err.getvalue())

    def test_past_and_over_limit_fail_before_api_or_payload(self):
        for now in (self.epoch, self.epoch + 1, self.epoch - 120 * 86400 - 1):
            with patch.object(slack.time, 'time', return_value=now):
                code, out, err = self.schedule('--execute')
            self.assertEqual(code, 1)
            self.assertEqual(out, '')
            self.assertIn('within 120 days', err)
        self.assertEqual(self.calls, [])

    def test_identity_failure_prevents_write(self):
        with patch.object(support, 'verify_identity', side_effect=support.SlackError('identity mismatch')):
            self.assertEqual(self.schedule('--execute')[0], 1)
        self.assertEqual(self.calls, [])

    def test_failure_does_not_retry_and_preserves_recovery_guidance(self):
        for response in (support.SlackError('network request failed'), {'scheduled_message_id': 'Q1', 'channel': 'C2', 'post_at': self.epoch}):
            self.calls.clear()
            self.response = response
            code, out, err = self.schedule('--execute')
            self.assertEqual(code, 1)
            self.assertIn('before retrying', err)
            self.assertEqual(sum(m == 'chat.scheduleMessage' for m, _, _ in self.calls), 1)

    def test_pending_readback(self):
        code, out, err = self.run_cli('scheduled', 'work', '--channel', 'C1')
        self.assertEqual(code, 0, err)
        self.assertIn('"id": "Q1"', out)
        self.assertIn('excludes messages scheduled in Slack', out)
        self.assertNotIn('chat.scheduleMessage', [m for m, _, _ in self.calls])


class ChannelMembershipTest(unittest.TestCase):
    def setUp(self):
        self.acct = {"alias": "work", "team_id": "T1", "user_id": "U1"}
        self.channel = {"id": "C1", "name": "project", "is_channel": True}
        self.members = ["U1", "U2"]
        self.calls = []
        self.fail_write = False
        self.apply_write = True
        self.partial_page = False
        for patcher in (patch.object(support, "account", return_value=self.acct), patch.object(support, "call", side_effect=self.call)):
            patcher.start()
            self.addCleanup(patcher.stop)

    def call(self, acct, method, params=None, json_body=False):
        self.calls.append((method, params, json_body))
        if method == "auth.test":
            return {"team_id": "T1", "user_id": "U1"}
        if method == "conversations.info":
            return {"channel": self.channel}
        if method == "users.info":
            return {"user": {"id": params["user"], "team_id": "T1", "name": "test-user"}}
        if method == "conversations.members":
            if self.partial_page:
                if not params.get("cursor"):
                    return {"members": ["U1"], "response_metadata": {"next_cursor": "more"}}
                return {}
            return {"members": list(self.members)}
        if method in {"conversations.invite", "conversations.kick"}:
            if self.fail_write:
                raise support.SlackError("missing_scope")
            if self.apply_write:
                if method == "conversations.invite":
                    self.members.append(params["users"])
                else:
                    self.members.remove(params["user"])
            return {"ok": True}
        self.fail(f"Unexpected API method: {method}")

    def run_cli(self, command, user, *extra):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = slack.main([command, "work", "--channel", "C1", "--user", user, *extra], load_config=False)
        return code, out.getvalue(), err.getvalue()

    def writes(self):
        return [c for c in self.calls if c[0] in {"conversations.invite", "conversations.kick"}]

    def test_preview_noop_and_both_verified_writes(self):
        code, out, err = self.run_cli("channel-invite", "U3")
        self.assertEqual(code, 0, err)
        self.assertIn("DRY RUN", out)
        self.assertEqual(self.writes(), [])
        for command, user, method, field in (
            ("channel-invite", "U3", "conversations.invite", "users"),
            ("channel-remove", "U2", "conversations.kick", "user"),
        ):
            with self.subTest(command=command):
                self.calls.clear()
                code, out, err = self.run_cli(command, user, "--execute")
                self.assertEqual(code, 0, err)
                self.assertIn("Verified", out)
                self.assertEqual(self.writes(), [(method, {"channel": "C1", field: user}, True)])
                self.assertEqual(self.calls[-1][0], "conversations.members")
                self.run_cli(command, user, "--execute")
                self.assertEqual(len(self.writes()), 1)

    def test_group_dm_and_malformed_member_page_are_refused(self):
        self.channel["is_mpim"] = True
        code, out, err = self.run_cli("channel-remove", "U2", "--execute")
        self.assertEqual((code, out, self.writes()), (1, "", []))
        self.assertIn("using the channels command", err)
        self.channel["is_mpim"] = False
        self.partial_page = True
        code, out, err = self.run_cli("channel-remove", "U2", "--execute")
        self.assertEqual((code, out, self.writes()), (1, "", []))
        self.assertIn("invalid members page", err)

    def test_slack_connect_requires_local_channel_context_and_local_user(self):
        self.channel["is_ext_shared"] = True
        code, out, err = self.run_cli("channel-invite", "U3", "--execute")
        self.assertEqual((code, out, self.writes()), (1, "", []))
        self.assertIn("home workspace", err)
        self.channel["context_team_id"] = "T1"
        code, out, err = self.run_cli("channel-invite", "U3", "--execute")
        self.assertEqual(code, 0, err)
        self.assertIn("Verified", out)

    def test_rejection_or_unverified_result_never_retries(self):
        for self.fail_write in (True, False):
            with self.subTest(api_rejected=self.fail_write):
                self.calls.clear()
                self.apply_write = False
                code, out, err = self.run_cli("channel-remove", "U2", "--execute")
                self.assertEqual(code, 1)
                self.assertIn("before retrying", err)
                self.assertIn("missing_scope" if self.fail_write else "readback did not confirm", err)
                self.assertEqual(len(self.writes()), 1)
                self.assertNotIn("Verified", out)


if __name__ == "__main__":
    unittest.main()

import contextlib
import copy
import io
import sys
from pathlib import Path
import types
import unittest
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).parents[1] / 'scripts'))
import docs
import anchored_comments as m


def fixture():
    return {'revisionId': 'v1', 'comments': [], 'tabs': [{'tabProperties': {'tabId': 't1'}, 'documentTab': {'body': {'content': [{'startIndex': 1, 'endIndex': 10, 'paragraph': {'elements': [{'startIndex': 1, 'endIndex': 10, 'textRun': {'content': 'A 😀 cat\n'}}]}}]}}}]}


class AnchorTests(unittest.TestCase):
    def run_case(self, execute=True, stale=False, wrong_anchor=False, failed=False):
        before = fixture()
        expected = m.plan(vars(docs), before, 'doc', ['t1'], 'cat', 'Question')
        self.assertEqual(expected['range'], {'tabId': 't1', 'startIndex': 6, 'endIndex': 9})
        thread = {'commentId': 'c1', 'anchorId': 'a1', 'headPost': {'content': 'Question'}, 'plainTextQuote': 'cat'}
        after = copy.deepcopy(before)
        after['comments'] = [thread]
        after['tabs'][0]['documentTab']['commentAnchors'] = {'a1': {'ranges': [dict(expected['range'], startIndex=2) if wrong_anchor else expected['range']]}}
        live = copy.deepcopy(before)
        if stale: live['revisionId'] = 'v2'
        args = types.SimpleNamespace(document_id='doc', body='Question', body_file=None, quote='cat', tab_id=['t1'], execute=execute, expect=m.fingerprint(expected))
        response = {'commentUpdateState': 'ALL_FAILED_UNKNOWN_REASON' if failed else 'ALL_SAVED', 'replies': [{'insertComment': {'commentThread': thread}}]}
        with patch.object(m, 'read', side_effect=[before, live, after]), patch.dict('os.environ', GOOGLE_ACCESS_TOKEN='test'), patch.object(docs, 'api_json', return_value=response) as request, contextlib.redirect_stdout(io.StringIO()):
            if stale or wrong_anchor or failed:
                with self.assertRaises((ValueError, RuntimeError)): m.run(args, vars(docs))
            else: self.assertEqual(m.run(args, vars(docs)), 0)
            self.assertEqual(request.call_count, int(execute and not stale))
            if request.called:
                self.assertEqual(request.call_args.args[3]['writeControl'], {'requiredRevisionId': 'v1'})
    def test_native_anchor_and_utf16(self): self.run_case()
    def test_preview_never_writes(self): self.run_case(execute=False)
    def test_stale_never_writes(self): self.run_case(stale=True)
    def test_wrong_saved_anchor_fails(self): self.run_case(wrong_anchor=True)
    def test_partial_not_retried(self): self.run_case(failed=True)
    def test_ambiguous_selection(self):
        with self.assertRaises(ValueError): m.plan(vars(docs), fixture(), 'doc', [], 'A missing', 'Question')
    def test_content_limits(self):
        for body in ['', ' ', '😀' * 513]:
            with self.assertRaises(ValueError): m.plan(vars(docs), fixture(), 'doc', [], 'cat', body)
    def test_existing_comment_retained(self):
        before = fixture(); before['comments'] = [{'commentId': 'old', 'headPost': {'content': 'Original'}}]
        after = copy.deepcopy(before); after['comments'][0]['headPost']['content'] = 'changed'
        expected = m.plan(vars(docs), before, 'doc', [], 'cat', 'Question')
        thread = {'commentId': 'new', 'anchorId': 'a', 'headPost': {'content': 'Question'}, 'plainTextQuote': 'cat'}
        after['comments'].append(thread)
        after['tabs'][0]['documentTab']['commentAnchors'] = {'a': {'ranges': [expected['range']]}}
        with self.assertRaisesRegex(ValueError, 'history'): m.verify(vars(docs), before, after, expected, thread)

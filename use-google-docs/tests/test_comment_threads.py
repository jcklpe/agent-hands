import copy
import contextlib
import importlib.util
import io
from pathlib import Path
import types
import unittest
from unittest.mock import Mock, patch
spec = importlib.util.spec_from_file_location('comment_threads', Path(__file__).parents[1]/'scripts/comment_threads.py')
m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)

class ThreadTests(unittest.TestCase):
    def run_case(self, action='comment-reply', execute=True, stale=False, changed_history=False, uncertain=False):
        thread = {'comment': {'id':'c1', 'content':'Question', 'resolved':action == 'comment-reopen'}, 'replies':[{'id':'r0', 'content':'Earlier reply'}]}
        payload = {'content':'Answer'}
        if action != 'comment-reply': payload['action'] = 'resolve' if action == 'comment-resolve' else 'reopen'
        saved = copy.deepcopy(thread)
        saved['replies'].append(dict(id='r1', **payload))
        if action != 'comment-reply': saved['comment']['resolved'] = action == 'comment-resolve'
        if changed_history: saved['replies'][0]['content'] = 'Changed'
        args = types.SimpleNamespace(command=action, comment_id='c1', body='Answer', body_file=None, execute=execute, expect=m.fingerprint('doc','c1',thread,payload))
        api = {'document_id_from':lambda a:'doc', 'access_token':lambda:'token', 'text_argument':lambda a,b,c:a, 'DRIVE_FILES_API':'https://example.invalid/files', 'api_json':Mock(return_value={'id':'r1'})}
        if uncertain: api['api_json'].side_effect = RuntimeError('connection lost')
        preflight = copy.deepcopy(thread)
        if stale: preflight['replies'].append({'id':'r2','content':'Human reply'})
        with patch.object(m, 'read_thread', side_effect=[thread, preflight, saved]), contextlib.redirect_stdout(io.StringIO()):
            if stale or changed_history or uncertain:
                with self.assertRaisesRegex((ValueError,RuntimeError),'changed|do not resend'): m.command(args,api)
            else: m.command(args,api)
        return api['api_json']
    def test_preview_no_write(self): self.run_case(execute=False).assert_not_called()
    def test_reply_verified(self): self.assertEqual(self.run_case().call_args.args[3], {'content':'Answer'})
    def test_resolve_verified(self): self.assertEqual(self.run_case('comment-resolve').call_args.args[3]['action'],'resolve')
    def test_reopen_verified(self): self.assertEqual(self.run_case('comment-reopen').call_args.args[3]['action'],'reopen')
    def test_concurrent_reply_prevents_write(self): self.run_case(stale=True).assert_not_called()
    def test_history_change_detected(self): self.assertEqual(self.run_case(changed_history=True).call_count,1)
    def test_uncertain_write_not_retried(self): self.assertEqual(self.run_case(uncertain=True).call_count,1)
    def test_fingerprint_binds_payload_and_thread(self):
        self.assertNotEqual(m.fingerprint('d','c',{}, {'content':'a'}),m.fingerprint('d','c',{}, {'content':'b'}))
    def test_pages_include_deleted_reply_markers(self):
        call=Mock(side_effect=[{'id':'c'}, {'replies':[{'id':'a','deleted':True}], 'nextPageToken':'next'}, {'replies':[{'id':'b'}]}])
        result=m.read_thread({'api_json':call,'DRIVE_FILES_API':'https://example.invalid/files'},'token','d','c')
        self.assertEqual([x['id'] for x in result['replies']],['a','b'])
        self.assertIn('pageToken=next',call.call_args.args[1])
    def test_deleted_parent_refused(self):
        call=Mock(return_value={'id':'c','deleted':True})
        with self.assertRaisesRegex(ValueError,'deleted'):m.read_thread({'api_json':call,'DRIVE_FILES_API':'https://example.invalid/files'},'token','d','c')
        self.assertEqual(call.call_count,1)
    def test_repeated_page_refused(self):
        call=Mock(side_effect=[{'id':'c'}, {'nextPageToken':'x'}, {'nextPageToken':'x'}])
        with self.assertRaisesRegex(ValueError,'incomplete'):m.read_thread({'api_json':call,'DRIVE_FILES_API':'https://example.invalid/files'},'token','d','c')

if __name__ == '__main__': unittest.main()

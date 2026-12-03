import hashlib
import importlib.util
from pathlib import Path
import unittest
P=Path(__file__).parents[1]/'scripts'
def load(name):
 s=importlib.util.spec_from_file_location(name,P/(name+'.py'));m=importlib.util.module_from_spec(s);s.loader.exec_module(m);return m
r=load('revision_plan');d=load('docs')
def fixture(text):
 return {'revisionId':'rev1','tabs':[{'tabProperties':{'tabId':'t.0'},'documentTab':{'body':{'content':[{'paragraph':{'elements':[{'startIndex':1,'endIndex':1+d.utf16_length(text),'textRun':{'content':text}}]}}]}}}]}
def plan(source,start,end,new):
 target=source[:start]+new+source[end:]
 return dict(version=1,offset_unit='unicode-code-point',source=source,target=target,source_sha256=r.sha(source),target_sha256=r.sha(target),edits=[dict(start=start,end=end,old=source[start:end],new=new)])
class PlanTests(unittest.TestCase):
 def test_unicode_mapping(self):
  text='😀 red balloon\n';p=plan(text,2,5,'blue');req=r.prepare(fixture(text),'t.0',p,vars(d))
  self.assertEqual(req[1]['deleteContentRange']['range']['startIndex'],4)
  self.assertEqual(req[1]['deleteContentRange']['range']['endIndex'],7)
 def test_replacement_old_before_new(self):
  req=r.prepare(fixture('red balloon\n'),'t.0',plan('red balloon\n',0,3,'blue'),vars(d))
  self.assertEqual(req[0],{'insertText':{'location':{'tabId':'t.0','index':4},'text':'blue'}})
  self.assertEqual(req[1],{'deleteContentRange':{'range':{'tabId':'t.0','startIndex':1,'endIndex':4}}})
 def test_stale(self):
  with self.assertRaisesRegex(ValueError,'differs'):r.prepare(fixture('human\n'),'t.0',plan('old\n',0,3,'new'),vars(d))
 def test_existing_suggestion(self):
  doc=fixture('old\n');doc['tabs'][0]['documentTab']['body']['content'][0]['paragraph']['elements'][0]['textRun']['suggestedDeletionIds']=['existing']
  with self.assertRaisesRegex(ValueError,'pending'):r.prepare(doc,'t.0',plan('old\n',0,3,'new'),vars(d))
 def test_terminal_newline(self):
  with self.assertRaisesRegex(ValueError,'terminator'):r.prepare(fixture('old\n'),'t.0',plan('old\n',0,4,'new\n'),vars(d))
 def test_insertion(self):
  req=r.prepare(fixture('old\n'),'t.0',plan('old\n',3,3,' text'),vars(d))
  self.assertEqual(len(req),1);self.assertIn('insertText',req[0])
 def test_gap(self):
  doc=fixture('ab\n');doc['tabs'][0]['documentTab']['body']['content'][0]['paragraph']['elements']=[{'startIndex':1,'endIndex':2,'textRun':{'content':'a'}},{'startIndex':3,'endIndex':5,'textRun':{'content':'b\n'}}]
  with self.assertRaisesRegex(ValueError,'native object'):r.prepare(doc,'t.0',plan('ab\n',0,2,'x'),vars(d))
 def test_fingerprint(self):
  p=plan('old\n',0,3,'new')
  self.assertNotEqual(r.fingerprint('doc','r1','t.0',p),r.fingerprint('doc','r2','t.0',p))
 def test_bad_preimage(self):
  p=plan('old\n',0,3,'new');p['edits'][0]['old']='lie'
  with self.assertRaises(ValueError):r.validate(p)

class OngoingReviewTests(unittest.TestCase):
 def document(self):
  doc=fixture('Old proposal.\n')
  content=doc['tabs'][0]['documentTab']['body']['content']
  content[0]['paragraph']['elements'][0]['textRun']['suggestedDeletionIds']=['existing']
  content.append({'paragraph':{'elements':[{'startIndex':15,'endIndex':33,'textRun':{'content':'A clean sentence.\n'}}]}})
  return doc
 def test_unrelated_paragraph_allowed(self):
  doc=self.document();text=d.document_tabs(doc)[0]['text'];start=text.index('clean')
  self.assertEqual(len(r.prepare(doc,'t.0',plan(text,start,start+5,'clear'),vars(d))),2)
 def test_boundary_refused(self):
  doc=self.document();text=d.document_tabs(doc)[0]['text']
  with self.assertRaisesRegex(ValueError,'pending'):r.prepare(doc,'t.0',plan(text,14,14,'New '),vars(d))
 def test_formatting_suggestion_protected(self):
  doc=fixture('Old proposal.\n');paragraph=doc['tabs'][0]['documentTab']['body']['content'][0]['paragraph']
  paragraph['suggestedParagraphStyleChanges']={'style-id':{'paragraphStyle':{'alignment':'CENTER'}}}
  with self.assertRaisesRegex(ValueError,'pending'):r.prepare(doc,'t.0',plan('Old proposal.\n',0,3,'New'),vars(d))
 def test_shifted_indices_preserved(self):
  import copy
  before=r.review_regions(self.document());after=copy.deepcopy(before)
  after['t.0'][0]['start']+=10;after['t.0'][0]['end']+=10
  r.verify_existing_regions(before,after)
 def test_changed_existing_proposal_refused(self):
  import copy
  before=r.review_regions(self.document());after=copy.deepcopy(before)
  after['t.0'][0]['content']['elements'][0]['textRun']['suggestedDeletionIds']=['replacement']
  with self.assertRaisesRegex(ValueError,'Existing suggested'):r.verify_existing_regions(before,after)

class DispatchTests(unittest.TestCase):
 def run_command(self,execute=False,fail=False):
  import tempfile,types,contextlib,io,json
  from unittest.mock import Mock
  text='red\n';p=plan(text,0,3,'blue');doc=fixture(text)
  saved=fixture('redblue\n');saved['tabs'][0]['documentTab']['body']['content'][0]['paragraph']['elements']=[{'startIndex':1,'endIndex':4,'textRun':{'content':'red','suggestedDeletionIds':['s1']}},{'startIndex':4,'endIndex':8,'textRun':{'content':'blue','suggestedInsertionIds':['s1']}},{'startIndex':8,'endIndex':9,'textRun':{'content':'\n'}}]
  post=Mock(side_effect=RuntimeError('network uncertain')) if fail else Mock(return_value={'suggestionResponses':[{'createdSuggestionIds':['s1']}],'commentUpdateState':'ALL_SAVED'})
  api=dict(vars(d),access_token=lambda:'synthetic',get_document=Mock(side_effect=[doc,saved]),api_json=post)
  with tempfile.TemporaryDirectory() as directory:
   root=Path(directory);f=root/'plan.json';f.write_text(json.dumps(p))
   args=types.SimpleNamespace(plan=str(f),document_id='syntheticdoc',tab_id='t.0',execute=execute,expect=r.fingerprint('syntheticdoc','rev1','t.0',p),record=str(root/'record.json'))
   with contextlib.redirect_stdout(io.StringIO()):
    if fail:
     with self.assertRaisesRegex(RuntimeError,'do not resend'):r.command(args,api)
     self.assertEqual(json.loads((root/'record.json').read_text())['state'],'inspect-before-retry')
    else:r.command(args,api)
   if execute and not fail:self.assertEqual(json.loads((root/'record.json').read_text())['state'],'verified')
  return post
 def test_preview_never_posts(self):self.run_command().assert_not_called()
 def test_dispatch_is_guarded_suggest_only(self):
  post=self.run_command(True);self.assertEqual(post.call_count,1)
  self.assertEqual(post.call_args.args[3]['writeControl'],{'requiredRevisionId':'rev1','writeMode':'SUGGEST'})
 def test_uncertain_not_retried(self):self.assertEqual(self.run_command(True,True).call_count,1)

if __name__=='__main__':unittest.main()

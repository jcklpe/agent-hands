"""Consume explicit revision plans; never compute a diff or mutate outside Suggest mode."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile


def sha(text):
    return hashlib.sha256(text.encode('utf-8')).hexdigest()


def validate(plan):
    if plan.get('version') != 1 or plan.get('offset_unit') != 'unicode-code-point':
        raise ValueError('Expected version-1 Unicode-code-point revision plan')
    source, target = plan['source'], plan['target']
    if sha(source) != plan['source_sha256'] or sha(target) != plan['target_sha256']:
        raise ValueError('Revision plan hashes do not match text')
    if not 1 <= len(plan['edits']) <= 100:
        raise ValueError('Use 1–100 reviewed edits per plan')
    cursor = 0;last = -1;parts = []
    for op in plan['edits']:
        start,end = op['start'],op['end']
        if type(start) is not int or type(end) is not int or not cursor <= start <= end <= len(source) or start == last:
            raise ValueError('Invalid, overlapping, or duplicate revision range')
        if source[start:end] != op['old'] or op['old'] == op['new']:
            raise ValueError('Revision preimage mismatch or unchanged edit')
        parts.extend([source[cursor:start],op['new']]);cursor=end;last=start
    parts.append(source[cursor:])
    if ''.join(parts) != target:
        raise ValueError('Plan edits do not produce its target')


def has_suggestion(node):
    if isinstance(node, dict):
        return any((key.startswith('suggested') and bool(value)) or has_suggestion(value) for key, value in node.items())
    return isinstance(node, list) and any(has_suggestion(value) for value in node)


def review_regions(document):
    """Protect whole paragraphs carrying pending text or formatting suggestions."""
    regions = {}
    def clean(node):
        if isinstance(node, dict):
            return {k: clean(v) for k,v in node.items() if k not in ('startIndex','endIndex')}
        return [clean(v) for v in node] if isinstance(node,list) else node
    def visit(node, found):
        if isinstance(node,dict):
            if 'paragraph' in node and has_suggestion(node['paragraph']):
                elements=node['paragraph'].get('elements',[])
                start=node.get('startIndex', min((e['startIndex'] for e in elements if 'startIndex' in e),default=None))
                end=node.get('endIndex', max((e['endIndex'] for e in elements if 'endIndex' in e),default=None))
                if start is None or end is None:
                    raise ValueError('Pending suggestion has no bounded paragraph range')
                found.append({'start':start,'end':end,'content':clean(node['paragraph'])})
                return
            for value in node.values():visit(value,found)
        elif isinstance(node,list):
            for value in node:visit(value,found)
    def tabs(items):
        for tab in items:
            yield tab
            yield from tabs(tab.get('childTabs',[]))
    for tab in tabs(document.get('tabs',[])):
        native=tab.get('documentTab',{})
        if any(has_suggestion(v) or (k.startswith('suggested') and v) for k,v in native.items() if k not in ('body','headers','footers','footnotes','inlineObjects','positionedObjects')):
            raise ValueError('Unbounded document-level suggestion requires reconciliation')
        found=[];visit(native.get('body',{}),found)
        regions[tab['tabProperties']['tabId']]=found
    return regions


def verify_existing_regions(before, after):
    # Indices may shift as new text is inserted; existing paragraph text, styles and suggestion IDs must remain identical.
    for tab_id, regions in before.items():
        remaining=[r['content'] for r in after.get(tab_id,[])]
        for region in regions:
            if region['content'] not in remaining:
                raise ValueError('Existing suggested paragraph changed; inspect before retrying')
            remaining.remove(region['content'])


def prepare(document, tab_id, plan, api):
    validate(plan)
    tab = next((x for x in api['document_tabs'](document) if x['id']==tab_id),None)
    if tab is None or tab['text'] != plan['source']:
        raise ValueError('Live tab differs from baseline; capture current text and review a fresh plan')
    protected=review_regions(document).get(tab_id,[])
    requests=[]
    for op in reversed(plan['edits']):
        start,end=op['start'],op['end'];spans=tab['spans']
        if end >= len(tab['text']):
            raise ValueError('Preserve the final paragraph terminator; edit before it')
        if any(x[1]!=y[0] for x,y in zip(spans[start:end],spans[start+1:end])):
            raise ValueError('Edit crosses a native object; select a plain-text range')
        if start==end and start and spans[start-1][1]!=spans[start][0]:
            raise ValueError('Insertion touches a native object boundary; select another anchor')
        first=spans[start][0];last=spans[end-1][1] if end>start else first
        if any(first <= region['end'] and last >= region['start'] for region in protected):
            raise ValueError('Edit touches a paragraph with pending suggestions; resolve overlap explicitly or choose another paragraph')
        # Insert after the preimage before suggesting its deletion, keeping old wording first in native review order.
        if op['new']:
            requests.append({'insertText':{'location':{'tabId':tab_id,'index':last},'text':op['new']}})
        if op['old']:
            requests.append({'deleteContentRange':{'range':{'tabId':tab_id,'startIndex':first,'endIndex':last}}})
    return requests


def fingerprint(document_id,revision,tab_id,plan):
    return sha(json.dumps([document_id,revision,tab_id,plan],sort_keys=True,ensure_ascii=False))


def command(args,api):
    plan=json.loads(Path(args.plan).read_text())
    token=api['access_token']();document=api['get_document'](args.document_id,token)
    requests=prepare(document,args.tab_id,plan,api)
    fp=fingerprint(args.document_id,document['revisionId'],args.tab_id,plan)
    print(json.dumps({'preview':fp,'document_id':args.document_id,'tab_id':args.tab_id,'edits':plan['edits'],'moves':plan.get('moves',[]),'note':'Plain-text suggestions; inserted text inherits host formatting. No move-native representation.'},ensure_ascii=False,indent=2))
    if not args.execute:
        return 0
    if args.expect != fp:
        raise ValueError('Preview fingerprint changed or missing; review a fresh preview before executing')
    if not args.record:
        raise ValueError('--record requires a new private recovery JSON path outside Git')
    path=Path(args.record).absolute();parent=path.parent
    if not parent.is_dir() or parent.stat().st_mode & 0o077:
        raise ValueError('Recovery directory must exist with mode 0700')
    probe=subprocess.run(['git','-C',str(parent),'rev-parse','--is-inside-work-tree'],capture_output=True,text=True)
    if probe.returncode==0:
        raise ValueError('Recovery record must be outside Git worktrees')
    prior_regions=review_regions(document)
    record={'existing_suggested_paragraphs':prior_regions,'state':'prepared','document_id':args.document_id,'tab_id':args.tab_id,'preview':fp,'plan':plan,'revision':document['revisionId']}
    fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
    with os.fdopen(fd,'w') as out:
        json.dump(record,out);out.flush();os.fsync(out.fileno())
    def save():
        temporary = None
        try:
            with tempfile.NamedTemporaryFile(mode='w', dir=parent, prefix='.revision-record-', delete=False) as out:
                temporary = out.name
                json.dump(record,out);out.flush();os.fsync(out.fileno())
            os.replace(temporary,path)
        finally:
            if temporary and os.path.exists(temporary):
                os.unlink(temporary)
    record['state']='dispatching';save()
    try:
        result=api['api_json']('POST',f"{api['DOCS_API']}/{args.document_id}:batchUpdate",token,{'requests':requests,'writeControl':{'requiredRevisionId':document['revisionId'],'writeMode':'SUGGEST'}})
        record['response']=result;record['state']='submitted';save()
        ids={x for r in result.get('suggestionResponses',[]) for x in r.get('createdSuggestionIds',[])}
        if not ids or result.get('commentUpdateState')!='ALL_SAVED':
            raise ValueError('Suggestion persistence unconfirmed')
        saved=api['get_document'](args.document_id,token)
        before={x['id']:x['text'] for x in api['document_tabs'](document)}
        after=dict(before);after[args.tab_id]=plan['target']
        if api['suggestion_projection'](saved,ids,False)!=before or api['suggestion_projection'](saved,ids,True)!=after:
            raise ValueError('Acceptance/rejection readback differs')
        verify_existing_regions(prior_regions, review_regions(saved))
        record['state']='verified';record['suggestion_ids']=sorted(ids);save()
        print('Verified text endpoints. Inspect native review presentation; no existing suggestion was accepted or rejected.')
    except Exception as exc:
        record['state']='inspect-before-retry';record['error']=str(exc);save()
        raise RuntimeError(f'Write may have saved changes. Inspect {path} and the live document; do not resend automatically: {exc}') from exc
    return 0

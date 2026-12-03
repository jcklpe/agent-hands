"""Native Docs range comments; exact preview, revision guard and anchor readback."""
import hashlib
import json
import urllib.parse


def read(api, document_id, token):
    url = f"{api['DOCS_API']}/{urllib.parse.quote(document_id)}?includeTabsContent=true&suggestionsViewMode=SUGGESTIONS_INLINE&commentsViewMode=COMMENTS_VIEW_MODE_INCLUDED"
    return api['api_json']('GET', url, token)


def plan(api, document, document_id, tab_ids, quote, content):
    if not quote or not content.strip() or len(content.encode('utf-8')) > 2048:
        raise ValueError('Select nonempty exact text and provide a nonempty comment of at most 2048 UTF-8 bytes')
    if not document.get('revisionId'):
        raise ValueError('Missing document revision; cannot guard comment insertion')
    match = api['exact_text_range'](document, tab_ids, quote)
    api['check_suggestion_range'](document, match, quote)
    target = {'tabId': match['tab_id'], 'startIndex': match['start_index'], 'endIndex': match['end_index']}
    return {'document_id': document_id, 'revision': document['revisionId'], 'quote': quote, 'range': target, 'content': content}


def fingerprint(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def anchors(document):
    result = {}
    def visit(tabs):
        for tab in tabs:
            tab_id = tab.get('tabProperties', {}).get('tabId')
            for key, value in tab.get('documentTab', {}).get('commentAnchors', {}).items():
                result[(tab_id, key)] = value
            visit(tab.get('childTabs', []))
    visit(document.get('tabs', []))
    return result


def verify(api, before, after, expected, thread):
    comment_id = thread.get('commentId')
    saved = next((c for c in after.get('comments', []) if c.get('commentId') == comment_id), None)
    if not saved or saved.get('headPost', {}).get('content') != expected['content']:
        raise ValueError('Saved comment content is missing or differs')
    anchor = anchors(after).get((expected['range']['tabId'], saved.get('anchorId')), {})
    ranges = [dict(r, tabId=r.get('tabId', expected['range']['tabId'])) for r in anchor.get('ranges', [])]
    if ranges != [expected['range']] or saved.get('plainTextQuote') != expected['quote']:
        raise ValueError('Saved native anchor or quoted text differs from selected range')
    if api['document_tabs'](before) != api['document_tabs'](after):
        raise ValueError('Document text or text positions changed during comment insertion')
    old_comments = {c['commentId']: c for c in before.get('comments', [])}
    new_comments = {c['commentId']: c for c in after.get('comments', [])}
    if any(new_comments.get(k) != v for k, v in old_comments.items()):
        raise ValueError('Existing comment history changed during insertion')


def run(args, api):
    document_id, token = api['document_id_from'](args), api['access_token']()
    content = api['text_argument'](args.body, args.body_file, 'Comment')
    before = read(api, document_id, token)
    expected = plan(api, before, document_id, args.tab_id, args.quote, content)
    digest = fingerprint(expected)
    print(json.dumps(dict(expected, fingerprint=digest), ensure_ascii=False, indent=2))
    if not args.execute:
        return 0
    if args.expect != digest:
        raise ValueError('Preview fingerprint missing or stale; preview again')
    live = read(api, document_id, token)
    if fingerprint(plan(api, live, document_id, args.tab_id, args.quote, content)) != digest:
        raise ValueError('Document changed before dispatch; preview again')
    payload = {'requests': [{'insertComment': {'range': expected['range'], 'content': content}}], 'writeControl': {'requiredRevisionId': expected['revision']}}
    try:
        response = api['api_json']('POST', f"{api['DOCS_API']}/{urllib.parse.quote(document_id)}:batchUpdate", token, payload)
        thread = response.get('replies', [{}])[0].get('insertComment', {}).get('commentThread', {})
        print('Comment ID: ' + thread.get('commentId', '<not returned>'))
        if response.get('commentUpdateState') != 'ALL_SAVED' or not thread.get('commentId'):
            raise ValueError('Comment persistence was not confirmed')
        after = read(api, document_id, token)
        verify(api, live, after, expected, thread)
    except Exception as exc:
        raise RuntimeError(f'Comment outcome may be partial or uncertain. Inspect this document and reported ID before retrying; no automatic retry. {exc}') from exc
    print('Verified native comment anchor, exact quote, unchanged document text and retained comment history.')
    return 0

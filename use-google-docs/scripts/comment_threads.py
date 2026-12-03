"""Read and act on one exact Drive comment thread; no document text edits."""
import hashlib
import json
from urllib.parse import quote, urlencode

COMMENT_FIELDS = 'id,content,quotedFileContent,author(displayName),createdTime,modifiedTime,resolved,deleted'
REPLY_FIELDS = 'id,content,action,author(displayName),createdTime,modifiedTime,deleted'


def endpoint(api, document_id, comment_id):
    if not comment_id or not comment_id.strip():
        raise ValueError('An exact comment ID is required; list comments first')
    return f"{api['DRIVE_FILES_API']}/{quote(document_id, safe='')}/comments/{quote(comment_id, safe='')}"


def read_thread(api, token, document_id, comment_id):
    base = endpoint(api, document_id, comment_id)
    comment = api['api_json']('GET', base + '?' + urlencode({'fields': COMMENT_FIELDS, 'includeDeleted': 'true'}), token)
    if comment.get('id') != comment_id or comment.get('deleted'):
        raise ValueError('Comment is missing, deleted, or not the requested ID; inspect the current thread')
    replies = []
    params = {'fields': f'replies({REPLY_FIELDS}),nextPageToken', 'pageSize': '100', 'includeDeleted': 'true'}
    seen = set()
    while True:
        page = api['api_json']('GET', base + '/replies?' + urlencode(params), token)
        replies.extend(page.get('replies', []))
        cursor = page.get('nextPageToken')
        if not cursor:
            break
        if cursor in seen:
            raise ValueError('Repeated reply page token; thread capture incomplete')
        seen.add(cursor)
        params['pageToken'] = cursor
    return {'comment': comment, 'replies': replies}


def fingerprint(document_id, comment_id, thread, payload):
    return hashlib.sha256(json.dumps([document_id, comment_id, thread, payload], sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def command(args, api):
    document_id = api['document_id_from'](args)
    token = api['access_token']()
    thread = read_thread(api, token, document_id, args.comment_id)
    if args.command == 'comment-thread':
        print(json.dumps(thread, ensure_ascii=False, indent=2))
        return 0
    payload = {}
    if args.body is not None or args.body_file is not None:
        body = api['text_argument'](args.body, args.body_file, 'Reply')
        if not body.strip():
            raise ValueError('Reply body must not be empty')
        payload['content'] = body
    action = {'comment-resolve': 'resolve', 'comment-reopen': 'reopen'}.get(args.command)
    if action:
        if bool(thread['comment'].get('resolved')) == (action == 'resolve'):
            raise ValueError('Thread already has the requested state; no action needed')
        payload['action'] = action
    elif not payload.get('content'):
        raise ValueError('Reply body is required')
    fp = fingerprint(document_id, args.comment_id, thread, payload)
    print(json.dumps({'preview': fp, 'document_id': document_id, 'comment_id': args.comment_id, 'thread': thread, 'payload': payload}, ensure_ascii=False, indent=2))
    if not args.execute:
        return 0
    if args.expect != fp:
        raise ValueError('Thread or payload changed, or --expect missing; review a fresh preview')
    if read_thread(api, token, document_id, args.comment_id) != thread:
        raise ValueError('Thread changed before dispatch; review a fresh preview')
    base = endpoint(api, document_id, args.comment_id)
    reply_id = None
    try:
        result = api['api_json']('POST', base + '/replies?' + urlencode({'fields': REPLY_FIELDS}), token, payload)
        reply_id = result.get('id')
        if not reply_id:
            raise ValueError('No reply ID returned')
        saved = read_thread(api, token, document_id, args.comment_id)
        reply = next((r for r in saved['replies'] if r.get('id') == reply_id), None)
        if reply is None or reply.get('deleted') or any(reply.get(k) != v for k, v in payload.items()):
            raise ValueError('New reply does not match the requested content/action')
        if action and bool(saved['comment'].get('resolved')) != (action == 'resolve'):
            raise ValueError('Thread state does not match requested action')
        if not action and bool(saved['comment'].get('resolved')) != bool(thread['comment'].get('resolved')):
            raise ValueError('Thread state changed while replying')
        for key in ('id', 'content', 'quotedFileContent', 'author', 'createdTime', 'deleted'):
            if saved['comment'].get(key) != thread['comment'].get(key):
                raise ValueError('Parent comment changed during operation')
        by_id = {r['id']: r for r in saved['replies']}
        if any(by_id.get(r['id']) != r for r in thread['replies']):
            raise ValueError('Existing reply history changed during operation')
    except Exception as exc:
        raise RuntimeError(f'Write may have saved. Inspect document {document_id}, comment {args.comment_id}, reply {reply_id or "unknown"}; do not resend automatically: {exc}') from exc
    print(json.dumps({'verified': True, 'reply_id': reply_id, 'resolved': bool(saved['comment'].get('resolved'))}))
    return 0

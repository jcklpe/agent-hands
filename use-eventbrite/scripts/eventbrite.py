#!/usr/bin/env python3
"""Preview bounded draft operations, apply once, and verify with separate reads."""
import argparse
from contextlib import contextmanager
import fcntl
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import sys

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'setup-eventbrite/scripts'))
from eventbrite_api import API, Error, identifier, token
from media import upload
from drafts import prepare, verify, selected, require, check_target
sys.path.insert(0, str(ROOT / 'setup-agent-hands/scripts'))
from private_settings import private, safe

ACTIONS = ('create', 'copy', 'edit', 'description', 'upload-image', 'cover', 'inline-photo', 'add-ticket', 'edit-ticket')


def canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(',', ':'))


def state_directory():
    home = Path(os.environ.get('AGENT_HANDS_STATE_DIR', Path.home() / '.agent-hands'))
    directory = home / 'eventbrite'
    private(directory)
    return directory


@contextmanager
def dispatch_lock():
    path = safe(state_directory() / 'dispatch.lock')
    with path.open('a') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise Error("Another Eventbrite write is running. Retry this same receipt when it finishes.") from None
        yield


def journal():
    path = safe(state_directory() / 'drafts.sqlite3')
    if path.exists():
        require(path.is_file() and path.stat().st_uid == os.getuid() and path.stat().st_mode & 0o077 == 0,
                "Receipt database must be an owner-only file.")
    db = sqlite3.connect(path, timeout=10)
    db.row_factory = sqlite3.Row
    db.execute('CREATE TABLE IF NOT EXISTS requests (id TEXT PRIMARY KEY, profile TEXT, plan TEXT, state TEXT, result_id TEXT)')
    return db


def preview(db, profile, plan, intent):
    data = canonical(plan)
    key = hashlib.sha256(canonical([profile, plan, intent]).encode()).hexdigest()
    with db:
        db.execute("INSERT OR IGNORE INTO requests VALUES (?, ?, ?, 'preview', NULL)", (key, profile, data))
    state = db.execute('SELECT state FROM requests WHERE id=?', (key,)).fetchone()[0]
    return {'receipt': key, 'state': state, 'intent': intent, 'review': plan}


def apply(db, api, profile, key, *, reconcile=False):
    record = db.execute('SELECT * FROM requests WHERE id=? AND profile=?', (key, profile)).fetchone()
    require(record, "Unknown receipt or wrong profile. Preview the operation first.")
    plan = json.loads(record['plan'])
    state, result_id = record['state'], record['result_id']
    if state == 'preview':
        require(not reconcile, "This operation has only been previewed.")
        current = prepare(api, *[plan[k] for k in ('action', 'org', 'eid', 'tid', 'spec')])
        require(current == plan, "The target changed after preview. Review a fresh preview.")
        with db:
            claim = db.execute("UPDATE requests SET state='dispatched' WHERE id=? AND state='preview'", (key,))
            require(claim.rowcount == 1, "Receipt claimed concurrently. Run check.")
        try:
            if plan['action'] == 'upload-image':
                response = upload(api, plan)
            else:
                response = api.call(plan['path'], plan['body'])
            if plan['action'] in ('description', 'inline-photo'):
                result_id = plan['eid']
            else:
                result_id = identifier(response.get('id'))
        except (Error, KeyError, ValueError) as exc:
            raise Error(f"Write outcome unverified for receipt {key}. {exc} Inspect the target before making a new preview.") from None
        with db:
            db.execute("UPDATE requests SET state='unverified', result_id=? WHERE id=?", (result_id, key))
    else:
        require(identifier(api.call('users/me/')['id']) == plan['before']['account'], "Account changed.")
        if not result_id:
            known = {'cover': plan['eid'], 'inline-photo': plan['eid'], 'edit': plan['eid'], 'description': plan['eid'], 'edit-ticket': plan['tid']}
            result_id = known.get(plan['action'])
            require(result_id, "Outcome unknown. Inspect the organization's events or draft ticket list. No request was resent.")
    try:
        saved = verify(api, plan, result_id)
    except (ValueError, KeyError, TypeError) as exc:
        with db:
            db.execute("UPDATE requests SET state='unverified' WHERE id=?", (key,))
        raise Error(f"Readback unverified for receipt {key}, returned ID {result_id}. Run check. {exc}") from None
    with db:
        db.execute("UPDATE requests SET state='verified', result_id=? WHERE id=?", (result_id, key))
    return {'receipt': key, 'state': 'verified', **saved}


def parser():
    root = argparse.ArgumentParser(description=__doc__)
    root.add_argument('--profile', default='default', help='Local .env profile name')
    cmds = root.add_subparsers(dest='command', required=True)
    cmds.add_parser('whoami')
    cmds.add_parser('organizations')
    cmds.add_parser('receipts')
    for name in ('members', 'roles'):
        cmds.add_parser(name).add_argument('organization', type=identifier)
    for name in ('events', 'show', *ACTIONS):
        cmd = cmds.add_parser(name)
        cmd.add_argument('organization', type=identifier)
        if name not in ('create', 'events'):
            cmd.add_argument('event', type=identifier)
        if name == 'edit-ticket':
            cmd.add_argument('ticket', type=identifier)
        if name in ACTIONS:
            if name != 'copy':
                cmd.add_argument('spec', type=Path, help='JSON fields for this one operation')
            cmd.add_argument('--intent', default='', help='Label a deliberately distinct operation')
    for name in ('apply', 'check'):
        cmds.add_parser(name).add_argument('receipt')
    return root


def run(args, api):
    cmd = args.command
    if cmd == 'whoami':
        return selected(api.call('users/me/'), ('id', 'name'))
    if cmd == 'organizations':
        return [selected(o, ('id', 'name')) for o in api.items('users/me/organizations/', 'organizations')]
    if cmd in ('members', 'roles'):
        path = f'organizations/{args.organization}/{cmd}/'
        if cmd == 'members':
            return [selected(row, ('user_id', 'role_summary')) for row in api.items(path, cmd, 'user_id')]
        return [selected(row, ('id', 'name', 'permissions', 'permission_type', 'is_event_scoped', 'grantable'))
                for row in api.items(path, cmd)]
    if cmd == 'events':
        return [selected(e, ('id', 'name', 'start', 'status')) for e in api.items(
            f'organizations/{args.organization}/events/', 'events')]
    if cmd == 'show':
        event = check_target(api, args.organization, args.event, False)
        base = f'events/{args.event}/'
        return {'event': selected(event, ('id', 'name', 'summary', 'start', 'end', 'venue_id', 'currency',
                                          'status', 'capacity', 'organization_id', 'online_event')),
                'tickets': [selected(t, ('id', 'name', 'free', 'cost', 'quantity_total'))
                            for t in api.items(base + 'ticket_classes/', 'ticket_classes')]}
    db = journal()
    try:
        if cmd == 'receipts':
            return [dict(row) for row in db.execute(
                'SELECT id, state, result_id FROM requests WHERE profile=? ORDER BY rowid DESC', (args.profile,))]
        if cmd in ('apply', 'check'):
            with dispatch_lock():
                return apply(db, api, args.profile, args.receipt, reconcile=cmd == 'check')
        spec = json.loads(args.spec.read_text()) if hasattr(args, 'spec') else {}
        plan = prepare(api, cmd, args.organization, getattr(args, 'event', None), getattr(args, 'ticket', None), spec)
        return preview(db, args.profile, plan, args.intent)
    finally:
        db.close()


def main():
    os.umask(0o077)
    args = parser().parse_args()
    try:
        result = run(args, None if args.command == 'receipts' else API(token(args.profile)))
        print(json.dumps(result, indent=2, ensure_ascii=False))
    except (ValueError, OSError, sqlite3.Error, TypeError, KeyError) as exc:
        print(json.dumps({'error': str(exc)}), file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())

"""Build fixed Eventbrite requests and check independently fetched results."""
from collections import Counter
from datetime import datetime
from html import escape
import hashlib
import json
import re
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from eventbrite_api import Error, ProviderError, identifier


def require(condition, message):
    if not condition:
        raise Error(message)


def fields(obj, allowed, required=()):
    require(isinstance(obj, dict) and bool(obj) and not set(obj).difference(allowed),
            "Empty object or unsupported fields in the specification.")
    require(not set(required).difference(obj), "Missing required fields: " + ', '.join(sorted(set(required).difference(obj))))


def nonempty(value):
    require(isinstance(value, str) and value.strip(), "Supply a nonempty string.")
    return value


def positive(value):
    require(type(value) is int and value > 0, "Supply a positive integer.")
    return value


def timefield(value):
    fields(value, {'utc', 'timezone'}, {'utc', 'timezone'})
    stamp = nonempty(value['utc'])
    require(re.fullmatch(r'\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ', stamp), "Use an explicit UTC timestamp ending in Z.")
    datetime.strptime(stamp, '%Y-%m-%dT%H:%M:%SZ')
    try:
        ZoneInfo(nonempty(value['timezone']))
    except ZoneInfoNotFoundError:
        raise Error("Unknown IANA timezone.") from None
    return value


EVENT_FIELDS = ('name', 'summary', 'start', 'end', 'currency', 'capacity', 'venue_id', 'online_event')
TICKET_FIELDS = ('name', 'quantity_total', 'free', 'cost')


def event_payload(spec, previous):
    allowed = set(EVENT_FIELDS)
    if previous:
        allowed.remove('currency')
    fields(spec, allowed, () if previous else ('name', 'currency', 'start', 'end'))
    body = dict(spec)
    if 'name' in body:
        body['name'] = {'html': escape(nonempty(body['name']))}
    if 'summary' in body:
        require(isinstance(body['summary'], str) and len(body['summary']) <= 140, "Summary limit is 140 characters.")
    if 'currency' in body:
        require(re.fullmatch('[A-Z]{3}', nonempty(body['currency'])), "Use a three-letter currency code.")
    if 'venue_id' in body:
        identifier(body['venue_id'])
    if 'online_event' in body:
        require(type(body['online_event']) is bool, "online_event must be boolean.")
    if 'venue_id' in body and body.get('online_event'):
        raise Error("Choose a venue or an online event.")
    if 'capacity' in body:
        positive(body['capacity'])
    for key in ('start', 'end'):
        if key in body:
            timefield(body[key])
    if 'start' in body or 'end' in body:
        dates = {**(previous or {}), **body}
        require(dates['end']['utc'] > dates['start']['utc'], "Event end must follow its start.")
    return {'event': body}


def ticket_payload(spec, new, currency):
    fields(spec, TICKET_FIELDS, ('name', 'quantity_total') if new else ())
    if 'name' in spec:
        nonempty(spec['name'])
    if 'quantity_total' in spec:
        positive(spec['quantity_total'])
    if 'free' in spec:
        require(spec['free'] is True and 'cost' not in spec, "Use free:true or a paid cost.")
    if 'cost' in spec:
        require(re.fullmatch(re.escape(currency) + r',[1-9]\d*', nonempty(spec['cost'])),
                "Use event currency and a positive integer price in minor units, for example USD,1000.")
    if new:
        require('free' in spec or 'cost' in spec, "Specify free:true or cost.")
    return {'ticket_class': spec}


def selected(row, keys):
    return {key: row.get(key) for key in keys}


def inherited_settings(event):
    """Retain comparison fingerprints rather than raw payout and tax details."""
    fingerprints = {}
    for field in ('payment_options', 'payout_method', 'refund_policy', 'tax_settings'):
        value = event.get(field)
        if value is not None:
            encoded = json.dumps(value, sort_keys=True, separators=(',', ':')).encode()
            fingerprints[field] = hashlib.sha256(encoded).hexdigest()
    return fingerprints


def check_target(api, org, eid, draft):
    event = api.call(f'events/{eid}/')
    require(event.get('id') == eid and event.get('organization_id') == org, "Event or organization mismatch.")
    require(event.get('is_series') is False and not event.get('is_series_parent') and not event.get('series_id'), "Select a standalone event.")
    if draft:
        require(event.get('status') == 'draft', "Select an unpublished draft.")
    return event


def read_ticket(api, eid, tid):
    row = api.call(f'events/{eid}/ticket_classes/{tid}/')
    require(row.get('id') == tid and row.get('event_id') == eid, "Ticket or parent event mismatch.")
    return row


def normalized(row, key):
    value = row.get(key)
    if key == 'name' and isinstance(value, dict):
        return value.get('text')
    if key in ('start', 'end') and isinstance(value, dict):
        return selected(value, ('utc', 'timezone'))
    if key == 'cost' and isinstance(value, dict):
        return f"{value.get('currency')},{value.get('value')}"
    return value


def description_page(api, eid):
    try:
        page = api.call(f'events/{eid}/structured_content/edit/')
    except ProviderError as exc:
        if exc.status != 404:
            raise
        # The owning event has already been read. A first insert targets version 1 only.
        return {'page_version_number': '0', 'modules': [], 'widgets': []}
    require(isinstance(page.get('modules'), list) and not page.get('pagination', {}).get('has_more_items'),
            "Cannot verify the complete description.")
    return page


def text_page(plan_page, spec):
    fields(spec, {'html'}, {'html'})
    html = nonempty(spec['html'])
    modules = plan_page['modules']
    require(not plan_page.get('widgets') and (not modules or
            (len(modules) == 1 and modules[0].get('type') == 'text')),
            "This command edits a plain text-module page. Rich layouts and widgets require preservation.")
    body = modules[0]['data']['body'] if modules else {'alignment': 'left'}
    require(not set(body).difference({'text', 'alignment'}), "Unsupported text module settings.")
    if modules:
        module = modules[0]
        require(not set(module['data']).difference({'body', 'type'}) and
                not any(module.get(k) for k in ('layout', 'timed_display', 'semantic_purpose')),
                "This module has additional presentation settings.")
    version = plan_page.get('page_version_number')
    require(str(version).isascii() and str(version).isdigit(), "Missing working description version.")
    data = {'type': 'text', 'body': {**body, 'text': html}}
    return int(version) + 1, {'modules': [{'type': 'text', 'data': data}], 'publish': True}


def prepare(api, action, org, eid, tid, spec):
    identifier(org)
    account = identifier(api.call('users/me/')['id'])
    orgs = api.items('users/me/organizations/', 'organizations')
    require(any(o['id'] == org for o in orgs), "Organization missing from this account.")
    before = {'account': account}
    base = f'organizations/{org}/events/'
    event = None
    if action != 'create':
        identifier(eid)
        base = f'events/{eid}/'
        event = check_target(api, org, eid, action != 'copy')
        before['event'] = selected(event, ('id', 'status', 'changed', *EVENT_FIELDS))
    if action in ('create', 'edit'):
        body = event_payload(spec, event)
    elif action == 'description':
        page = description_page(api, eid)
        version, body = text_page(page, spec)
        before['description'] = selected(page, ('page_version_number', 'modules', 'widgets'))
        base += f'structured_content/{version}/'
    elif action == 'copy':
        require(not spec, "Copy takes no spec. Edit the returned draft ID.")
        base += 'copy/'
        body = {}
        before['inherited_setting_fingerprints'] = inherited_settings(event)
        before['tickets'] = [selected(t, ('id', *TICKET_FIELDS)) for t in api.items(f'events/{eid}/ticket_classes/', 'ticket_classes')]
    elif action in ('add-ticket', 'edit-ticket'):
        base += 'ticket_classes/'
        if action == 'edit-ticket':
            identifier(tid)
            before['ticket'] = selected(read_ticket(api, eid, tid), ('id', *TICKET_FIELDS))
            base += tid + '/'
        body = ticket_payload(spec, action == 'add-ticket', event['currency'])
    else:
        raise Error("Unknown draft action.")
    return {'action': action, 'org': org, 'eid': eid, 'tid': tid, 'spec': spec,
            'before': before, 'path': base, 'body': body}


def verify(api, plan, result_id):
    action, eid, tid = plan['action'], plan['eid'], plan['tid']
    if action in ('create', 'copy'):
        if action == 'copy':
            require(result_id != eid, "Copy returned the source ID.")
        eid = result_id
    elif action == 'edit':
        require(eid == result_id, "Update returned another event ID.")
    if action == 'edit-ticket':
        require(tid == result_id, "Update returned another ticket ID.")
    event = check_target(api, plan['org'], eid, True)
    if action in ('add-ticket', 'edit-ticket'):
        row = read_ticket(api, eid, result_id)
    else:
        row = event
    if action == 'description':
        page = description_page(api, eid)
        require(str(page.get('page_version_number')) == plan['path'].split('/')[-2], 'Unexpected saved description version.')
        require(len(page['modules']) == 1 and page['modules'][0]['type'] == 'text', 'Saved description layout changed.')
        row = {'html': page['modules'][0]['data']['body']['text']}
    if 'cost' in plan['spec']:
        require(row.get('free') is False, "Saved paid ticket is not verified as paid.")
    for field, expected in plan['spec'].items():
        require(normalized(row, field) == expected, f"Saved {field} differs from the preview.")
    result = {'event_id': eid, 'status': 'draft', 'verified': list(plan['spec'])}
    if action in ('add-ticket', 'edit-ticket'):
        result['ticket_id'] = result_id
    if action == 'copy':
        result['copied_from'] = plan['eid']
        result['tickets'] = [selected(t, ('id', *TICKET_FIELDS)) for t in api.items(f'events/{eid}/ticket_classes/', 'ticket_classes')]
        def ticket_signature(ticket):
            return tuple(normalized(ticket, field) for field in TICKET_FIELDS)
        require(Counter(map(ticket_signature, plan['before']['tickets'])) ==
                Counter(map(ticket_signature, result['tickets'])),
                "The copied ticket classes differ from the source preview. Inspect the draft.")
        inherited = plan['before']['inherited_setting_fingerprints']
        copied = inherited_settings(event)
        for key, digest in inherited.items():
            require(copied.get(key) == digest, f"Copied {key} was not verified.")
        result['verified_inherited_settings'] = sorted(inherited)
    return result

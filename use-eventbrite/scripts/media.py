"""Local image inspection and Eventbrite's signed multipart upload."""
import hashlib
from pathlib import Path
import re
import secrets
from urllib.error import URLError
from urllib.request import Request

from eventbrite_api import Error, identifier

KINDS = {'cover': 'image-event-logo', 'inline-photo': 'image-structured-content'}
UPLOAD_URLS = {
    "https://www.eventbrite.com/image-bff/api/upload/",
    'https://s3.amazonaws.com/eventbrite-uploader-incoming-prod/',
    'https://eventbrite-uploader-incoming-prod.s3.amazonaws.com/',
}


def image_file(spec):
    if set(spec) != {'file', 'placement'} or spec['placement'] not in KINDS:
        raise Error("Specify file and placement (cover or inline-photo).")
    path = Path(spec['file'])
    if not path.is_absolute() or not path.is_file():
        raise Error("Specify an absolute path to a local image file.")
    with path.open('rb') as source:
        data = source.read(10_000_001)
    if len(data) > 10_000_000:
        raise Error("Image exceeds the 10 MB upload limit.")
    if data.startswith(b'\x89PNG\r\n\x1a\n'):
        mime = 'image/png'
    elif data.startswith(b'\xff\xd8\xff'):
        mime = 'image/jpeg'
    else:
        raise Error("Supply a PNG or JPEG.")
    return data, {'sha256': hashlib.sha256(data).hexdigest(), 'bytes': len(data), 'mime': mime}


def upload(api, plan):
    data, info = image_file(plan['spec'])
    if info != plan['body']:
        raise Error("Image file changed after preview.")
    kind = KINDS[plan['spec']['placement']]
    ticket = api.call('media/upload/?type=' + kind)
    url = ticket['upload_url']
    if url.rstrip('/') + '/' not in UPLOAD_URLS or ticket['upload_method'].upper() != 'POST':
        raise Error("Unrecognized Eventbrite upload destination or method.")
    boundary = secrets.token_hex(24)
    parts = []
    def header(name):
        if not re.fullmatch(r'[\w.-]+', name, re.ASCII):
            raise Error("Invalid upload form field.")
        return f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"'
    for name, value in ticket['upload_data'].items():
        parts.append((header(name) + '\r\n\r\n' + value + '\r\n').encode())
    extension = 'png' if info['mime'] == 'image/png' else 'jpg'
    parts.append((header(ticket['file_parameter_name']) + f'; filename="image.{extension}"\r\nContent-Type: {info["mime"]}\r\n\r\n').encode())
    parts.extend((data, f'\r\n--{boundary}--\r\n'.encode()))
    request = Request(url, data=b''.join(parts), headers={'Content-Type': 'multipart/form-data; boundary=' + boundary})
    try:
        with api.opener.open(request, timeout=60):
            pass
    except (URLError, OSError) as exc:
        raise Error(f"Photo transfer failed ({type(exc).__name__}).") from None
    return api.call('media/upload/', {'upload_token': ticket['upload_token']})


def photo_module(image_id):
    return {'type': 'image', 'data': {'image': {'type': 'image', 'image_id': identifier(image_id)}}}


def module_content(module):
    """Compare saved content without per-version module IDs or generated upload URLs."""
    result = {k: v for k, v in module.items() if k not in ('id', 'resource_uris') and v is not None}
    if result.get('type') == 'image':
        image = result['data']['image']
        kept = {k: v for k, v in image.items() if k not in ('url', 'original', 'id', 'type')}
        kept['image_id'] = identifier(image.get('image_id') or image.get('id'))
        result = {**result, 'data': {**result['data'], 'image': kept}}
    return result

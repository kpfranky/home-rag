"""Small, fixed-endpoint OpenAI evidence client; no secrets in reports or retries."""
import json
import os
from pathlib import Path
import stat
import time
import urllib.error
import urllib.request

MODELS = ('gpt-4.1-mini-2025-04-14', 'gpt-5.4-mini-2026-03-17')


def read_key(path=None):
    path = Path(path or Path.home() / '.config/wiednik/openai.env')
    if path.is_symlink():
        raise ValueError('Credential file must not be a symlink')
    fd = os.open(path, os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0))
    with os.fdopen(fd, encoding='utf-8') as handle:
        info = os.fstat(handle.fileno())
        if (not stat.S_ISREG(info.st_mode) or stat.S_IMODE(info.st_mode) != 0o600
                or info.st_uid != os.getuid() or info.st_size > 4096):
            raise ValueError('Credential file must be owned by you, regular, and mode 600')
        lines = handle.read().splitlines()
    if len(lines) != 1 or not lines[0].startswith('OPENAI_API_KEY='):
        raise ValueError('Invalid credential file format')
    key = lines[0].split('=', 1)[1].strip()
    if not key.startswith('sk-') or any(c.isspace() for c in key):
        raise ValueError('Invalid credential format')
    return key


def payload(model, messages, catalog):
    if model not in MODELS or not catalog:
        raise ValueError('Unsupported model or empty evidence catalog')
    # Keep uniqueness and list-length checks in the existing local validator.
    # uniqueItems is not part of the supported strict Structured Outputs subset.
    field = {'type': 'array', 'items': {'type': 'string',
             'enum': [e['evidence_id'] for e in catalog]}}
    schema = {'type': 'object', 'additionalProperties': False,
              'required': ['direct_ids', 'context_ids'],
              'properties': {'direct_ids': field, 'context_ids': field}}
    value = dict(model=model, input=messages, store=False, max_output_tokens=768,
                 text={'format': {'type': 'json_schema', 'name': 'evidence_selection',
                                   'strict': True, 'schema': schema}})
    if model.startswith('gpt-5.4-mini'):
        value['reasoning'] = {'effort': 'none'}
    else:
        value['temperature'] = 0
    return value


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def request_selection(key, request_body, timeout=60):
    request = urllib.request.Request('https://api.openai.com/v1/responses',
        data=json.dumps(request_body, ensure_ascii=False).encode(), method='POST',
        headers={'Authorization': 'Bearer ' + key, 'Content-Type': 'application/json'})
    started = time.monotonic()
    try:
        with urllib.request.build_opener(NoRedirect()).open(request, timeout=timeout) as response:
            raw = response.read(2 * 1024**2 + 1)
            if len(raw) > 2 * 1024**2:
                raise ValueError('OpenAI response exceeds size limit')
            data = json.loads(raw)
            request_id = response.headers.get('x-request-id')
    except urllib.error.HTTPError as error:
        # Deliberately do not log body, request headers, or raw exception text.
        raise RuntimeError(f'OpenAI HTTP {error.code}; no automatic retry') from None
    except (TimeoutError, urllib.error.URLError):
        raise RuntimeError('OpenAI connection failed or timed out; no automatic retry') from None
    except (json.JSONDecodeError, UnicodeDecodeError):
        raise ValueError('OpenAI returned invalid JSON') from None
    return data, dict(api_wall_seconds=round(time.monotonic()-started, 3), request_id=request_id)


def parse_response(data, requested_model):
    if data.get('status') != 'completed' or data.get('error'):
        raise ValueError('Incomplete or failed OpenAI response')
    if data.get('model') != requested_model:
        raise ValueError('Returned model differs from pinned snapshot')
    texts = []
    for item in data.get('output', []):
        if item.get('type') == 'message':
            if item.get('role') != 'assistant' or item.get('status') != 'completed':
                raise ValueError('Incomplete OpenAI message')
            for part in item.get('content', []):
                if part.get('type') == 'refusal':
                    raise ValueError('OpenAI safety refusal; not a source-based abstention')
                if part.get('type') != 'output_text':
                    raise ValueError('Unexpected OpenAI output type')
                texts.append(part['text'])
        elif item.get('type') != 'reasoning':
            raise ValueError('Unexpected OpenAI output item')
    if len(texts) != 1:
        raise ValueError('Expected exactly one structured selection')
    return json.loads(texts[0])

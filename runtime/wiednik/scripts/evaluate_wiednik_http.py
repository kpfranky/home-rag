"""Dated public HTTP regression; never sends reference answers or API keys."""
import argparse
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
import hashlib
import json
from pathlib import Path
import re
import time
import urllib.error
import urllib.request
from urllib.parse import urlsplit
import uuid


def checks(case, data):
    text = data.get('rendered_answer', '')
    sources = data.get('sources', [])
    quotes = '\n'.join(q for s in sources for q in s.get('quotes', []))
    pages = {p for s in sources for p in s.get('pdf_pages', [])}
    result = dict(query=data.get('query') == case['question'],
        request_id=bool(data.get('request_id')),
        answerability=data.get('answerable') is case['answerable'],
        answer_patterns=all(re.search(p, text, re.I) for p in case['answer_patterns']),
        source_patterns=all(re.search(p, quotes, re.I) for p in case['source_patterns']),
        pages=set(case.get('required_pdf_pages', [])) <= pages,
        presentation=all(re.search(p, text, re.I) for p in case.get('presentation_patterns', [])))
    if case['answerable']:
        result['citations'] = bool(sources) and all(
            s.get('title') and '28/2023' in s['title'] and s['title'] in text
            and s.get('publisher') and s.get('pdf_pages') and s.get('quotes')
            and all(q in text for q in s['quotes']) for s in sources)
    else:
        result['refusal'] = not sources and 'Brak odpowiedzi' in text
    calculation = data.get('calculation')
    try:
        result['calculation'] = (Decimal(str((calculation or {}).get('difference_pp')))
            == Decimal(case['expected_difference_pp'])) if 'expected_difference_pp' in case else calculation is None
    except (InvalidOperation, ValueError, TypeError):
        result['calculation'] = False
    return result


def save(output, report):
    (output / 'evaluation.json').write_text(json.dumps(report, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')
    lines = ['# Wiednik PL — publiczna regresja HTTP', '',
        'Kontrole automatyczne; wymagany przegląd semantyczny. Bez wglądu w wewnętrzny retrieval.', '']
    for row in report['cases']:
        lines += ['## '+row['id'], '', row['question'], '',
            f"Status: {row['status']}; czas: {row['elapsed_seconds']} s", '',
            json.dumps(row.get('checks', {}), ensure_ascii=False), '',
            row.get('response', {}).get('rendered_answer', ''), '']
    lines += ['Podsumowanie: '+json.dumps(report.get('summary', {})), '']
    (output/'evaluation.md').write_text('\n'.join(lines), encoding='utf-8')


def run(args):
    root = Path(__file__).resolve().parents[1]
    endpoint = args.base_url.rstrip('/')
    parsed = urlsplit(endpoint)
    if parsed.scheme not in ('http', 'https') or not parsed.netloc or parsed.username or parsed.path or parsed.query or parsed.fragment:
        raise ValueError('Expected origin URL without credentials or path')
    if args.interval < 11 or not 1 <= args.timeout <= 180:
        raise ValueError('Interval must be >=11 seconds; timeout 1..180')
    suite_raw = (root/args.suite).read_bytes()
    baseline_raw = (root/args.baseline).read_bytes()
    suite, baseline = json.loads(suite_raw), json.loads(baseline_raw)
    sha = lambda raw: hashlib.sha256(raw).hexdigest()
    if (baseline.get('status') != 'completed' or baseline['summary']['errors'] != 0
            or baseline['summary']['signal_alerts'] != 0 or len(baseline['cases']) != 9
            or len(suite['cases']) != 9 or baseline.get('suite_sha256') != sha(suite_raw)):
        raise ValueError('Expected matching baseline 9/9')
    output = root/'data/evaluations/wiednik_pl'/('public_regression_'+
        datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')+'_'+uuid.uuid4().hex[:8])
    output.mkdir(parents=True, exist_ok=False)
    report = dict(schema_name='wiednik-public-http-regression', schema_version=1,
        created_at=datetime.now(timezone.utc).isoformat(), endpoint=endpoint, status='running',
        human_verified=False, baseline_sha256=sha(baseline_raw), suite_sha256=sha(suite_raw),
        baseline_summary=baseline['summary'], cases=[])
    for number, case in enumerate(suite['cases'], 1):
        started = time.monotonic()
        print(f"[{number}/9] {case['id']}", flush=True)
        row = dict(id=case['id'], question=case['question'])
        try:
            request = urllib.request.Request(endpoint+'/api/ask',
                data=json.dumps({'question':case['question']}).encode(),
                headers={'Content-Type':'application/json'}, method='POST')
            with urllib.request.urlopen(request, timeout=args.timeout) as response:
                row['http_status'] = response.status
                raw = response.read(1024**2+1)
                if len(raw) > 1024**2: raise ValueError('Response too large')
                data = json.loads(raw)
            result = checks(case, data)
            row.update(checks=result, response=data,
                status='passed' if row['http_status'] == 200 and all(result.values()) else 'failed')
        except Exception as error:
            row.update(status='error', error_type=type(error).__name__)
            if isinstance(error, urllib.error.HTTPError): row['http_status'] = error.code
        row['elapsed_seconds'] = round(time.monotonic()-started, 3)
        report['cases'].append(row)
        save(output, report)
        print(f"  {row['status']}; {row['elapsed_seconds']} s", flush=True)
        if number < 9: time.sleep(max(0, args.interval-(time.monotonic()-started)))
    passed = sum(c['status'] == 'passed' for c in report['cases'])
    report.update(status='completed', summary=dict(passed=passed, failed=9-passed,
        total=9, baseline_passed=9, manual_review=9))
    save(output, report)
    print('Summary:', json.dumps(report['summary']))
    print('Saved:', output)
    return int(passed != 9)


def parser():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--base-url', default='https://wiednik-demo.57element.com')
    p.add_argument('--suite', type=Path, default=Path('config/evaluation/wiednik_pl_eca_2023_28_v1.json'))
    p.add_argument('--baseline', type=Path, default=Path('data/evaluations/wiednik_pl/eca_2023_28_baseline_v012/evaluation.json'))
    p.add_argument('--timeout', type=int, default=70)
    p.add_argument('--interval', type=float, default=11)
    return p


if __name__ == '__main__':
    try: raise SystemExit(run(parser().parse_args()))
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise SystemExit(str(error))

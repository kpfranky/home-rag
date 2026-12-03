"""Evaluate PL demo pipeline and displayed answer; signals require human review."""
import argparse
from contextlib import redirect_stdout
from datetime import datetime, timezone
from decimal import Decimal
import hashlib
import json
from pathlib import Path
import re
import time
import ask
import ask_wiednik
from evaluate_rag import inspect_result, load_suite, normalized
from wiednik_language import LANGUAGES


def inspect(case, presentation, answer, search):
    checks = inspect_result(case, answer, search)
    text = normalized(presentation['rendered_answer'])
    checks['missing_presentation_patterns'] = [p for p in case.get('presentation_patterns', [])
        if re.search(p, text) is None]
    ids = presentation.get('displayed_source_ids')
    if ids is None:
        ids = {e['source_id'] for c in answer['answer']['claims'] for e in c['evidence']}
    sources = {s['source_id']:s for s in answer['sources']}
    pages = {p for sid in ids if sid in sources for p in sources[sid]['chunk'].get('page_numbers', [])}
    checks['missing_pdf_pages'] = [p for p in case.get('required_pdf_pages', []) if p not in pages]
    checks['presentation_query_matches'] = presentation.get('query') == case['question']
    checks['no_unexpected_calculation'] = (case['answerable'] or presentation.get('calculation') is None)
    calculation_ok = True
    if 'expected_difference_pp' in case:
        calculated = (presentation.get('calculation') or {}).get('difference_pp')
        calculation_ok = calculated is not None and Decimal(calculated) == Decimal(case['expected_difference_pp'])
        checks['calculation_matches'] = calculation_ok
    checks['signals_ok'] = bool(checks['signals_ok'] and calculation_ok
        and checks['presentation_query_matches'] and checks['no_unexpected_calculation']
        and not checks['missing_pdf_pages'] and not checks['missing_presentation_patterns'])
    return checks


def save(output, report):
    ask.write(output/'evaluation.json', report)
    lines = ['# Wiednik PL — test regresyjny demo', '',
        'Kontrole automatyczne są sygnałami, nie oceną semantyczną. Wszystkie przypadki wymagają przeglądu.', '',
        'Status: '+report['status'], '']
    for item in report['cases']:
        lines += ['## '+item['id'], '', '**Pytanie:** '+item['question'], '',
            '**Wzorzec do przeglądu:** '+item['expected_answer'], '', 'Status: '+item['status'], '']
        if item.get('error'):
            lines += ['Błąd: '+item['error'], '']
        if 'checks' in item:
            lines += ['Kontrole: '+json.dumps(item['checks'], ensure_ascii=False), '',
                'Odpowiedź:', '', item['rendered_answer'], '']
    if 'summary' in report:
        lines += ['Podsumowanie: '+json.dumps(report['summary'], ensure_ascii=False), '']
    (output/'evaluation.md').write_text('\n'.join(lines).rstrip()+'\n', encoding='utf-8')


def evaluate(args, root=None, executor=None):
    root = Path(root or Path(__file__).resolve().parents[1]).resolve()
    executor = executor or ask_wiednik.run
    suite_path = ask.within(root, args.suite)
    suite_raw = suite_path.read_bytes()
    suite = load_suite(suite_path)
    selected = set(args.case or [])
    known = {c['id'] for c in suite['cases']}
    if selected - known:
        raise ValueError('Unknown case IDs')
    for case in suite['cases']:
        if any(type(p) is not int or p < 1 for p in case.get('required_pdf_pages', [])):
            raise ValueError('Invalid expected PDF page')
        for pattern in case.get('presentation_patterns', []):
            re.compile(pattern)
        if 'expected_difference_pp' in case:
            value = Decimal(case['expected_difference_pp'])
            if not value.is_finite():
                raise ValueError('Invalid reference difference')
    cases = [c for c in suite['cases'] if not selected or c['id'] in selected]
    output = ask.within(root, args.output_dir)
    if output.exists():
        raise ValueError('Evaluation output directory already exists')
    profile = ask.within(root, args.profile)
    profile_raw = profile.read_bytes()
    profile_data = json.loads(profile_raw)
    report = dict(schema_name='wiednik-pl-evaluation', schema_version=1, status='running',
        created_at=datetime.now(timezone.utc).isoformat(), suite=suite,
        suite_sha256=hashlib.sha256(suite_raw).hexdigest(), profile_sha256=hashlib.sha256(profile_raw).hexdigest(),
        model=args.model, cases=[], human_verified=False, selected_cases=[c['id'] for c in cases])
    output.mkdir(parents=True, exist_ok=False)
    review = []
    for number, case in enumerate(cases, 1):
        print(f"[{number}/{len(cases)}] {case['id']}: {case['question']}", flush=True)
        destination = output/case['id']
        item = dict(id=case['id'], question=case['question'], expected_answer=case['expected_answer'],
            status='running', run_dir=str(destination.relative_to(root)))
        started = time.perf_counter()
        try:
            if suite_path.read_bytes() != suite_raw or profile.read_bytes() != profile_raw:
                raise ValueError('Suite or profile changed during evaluation')
            # Only question/runtime settings enter the pipeline, never the expected answer or reference patterns.
            config = ask_wiednik.parser().parse_args(['--profile', str(profile),
                '--answer-language', args.answer_language, '--model', args.model,
                '--output-dir', str(destination), '--', case['question']])
            with (output/(case['id']+'.log')).open('w', encoding='utf-8') as log, redirect_stdout(log):
                executor(config, root=root)
            presentation = json.loads((destination/'answer.json').read_bytes())
            answer = json.loads((destination/'pipeline/answer.json').read_bytes())
            search = json.loads((destination/'pipeline/search.json').read_bytes())
            if (answer.get('query') != case['question'] or search.get('query') != case['question']
                    or presentation.get('index_sha256') != profile_data['index_sha256']
                    or answer.get('index_sha256') != profile_data['index_sha256']
                    or search.get('index_sha256') != profile_data['index_sha256']):
                raise ValueError('Result question or pinned index differs')
            item.update(status='completed', checks=inspect(case, presentation, answer, search),
                rendered_answer=presentation['rendered_answer'], presentation_status=presentation['status'],
                index_sha256=answer['index_sha256'])
        except Exception as error:
            item.update(status='error', error=str(error))
        item['elapsed_seconds'] = round(time.perf_counter()-started, 3)
        report['cases'].append(item)
        review.append(dict(id=case['id'], verdict='pending', comment='', criteria=case['manual_criteria']))
        save(output, report)
        ask.write(output/'review.json', review)
    report['summary'] = dict(errors=sum(c['status'] == 'error' for c in report['cases']),
        signal_alerts=sum(c.get('checks', {}).get('signals_ok') is False for c in report['cases']),
        manual_review=len(cases))
    report['inputs_unchanged'] = suite_path.read_bytes() == suite_raw and profile.read_bytes() == profile_raw
    report['status'] = 'completed'
    save(output, report)
    s = report['summary']
    print(f"Errors: {s['errors']}; signal alerts: {s['signal_alerts']}; manual review: {s['manual_review']}")
    print('Saved:', output)
    return report


def parser():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--suite', type=Path, default=Path('config/evaluation/wiednik_pl_eca_2023_28_v1.json'))
    p.add_argument('--profile', type=Path, default=Path('config/demo/wiednik_pl/eca_2023_28.json'))
    p.add_argument('--answer-language', choices=LANGUAGES, default='pl')
    p.add_argument('--output-dir', type=Path, default=Path('data/evaluations/wiednik_pl/eca_2023_28_baseline_v010'))
    p.add_argument('--case', action='append')
    p.add_argument('--model', default='qwen3.5:4b')
    return p


if __name__ == '__main__':
    try:
        report = evaluate(parser().parse_args())
        raise SystemExit(1 if not report['inputs_unchanged'] or report['summary']['errors']
            or report['summary']['signal_alerts'] else 0)
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise SystemExit(str(error))

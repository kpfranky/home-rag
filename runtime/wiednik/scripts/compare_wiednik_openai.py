"""Compare OpenAI assessors on validated saved retrieval, never a live E2E claim."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import time

from answer_question import (evidence_catalog, grounded_answer, load_sources,
                             render_answer, select_assessed_sources)
from assessment_prompt import prompt_metrics, wiednik_prompt
from evaluate_wiednik import inspect
from grounded_evidence import validate_selection
from native_evidence_policy import refine_selection
from openai_evidence_client import MODELS, parse_response, payload, read_key, request_selection
from wiednik_language import LANGUAGES, document_language, language, validate_model, validate_sources
from wiednik_presentation import present


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')


def inside(root, path):
    value = (root / path).resolve()
    value.relative_to(root)
    return value


def prepare(root, args):
    profile_path = inside(root, args.profile)
    suite_path = inside(root, args.suite)
    baseline = inside(root, args.baseline)
    tracked = {p: p.read_bytes() for p in (profile_path, suite_path, baseline/'evaluation.json')}
    profile, suite = (json.loads(tracked[p]) for p in (profile_path, suite_path))
    previous = json.loads(tracked[baseline/'evaluation.json'])
    if (previous.get('status') != 'completed' or previous.get('summary', {}).get('errors') != 0
            or previous.get('summary', {}).get('signal_alerts') != 0
            or len(previous.get('cases', [])) != 9):
        raise ValueError('Expected completed baseline 9/9 without automatic alerts')
    if previous.get('suite_sha256') != sha(tracked[suite_path]):
        raise ValueError('Suite differs from baseline; comparison would not be controlled')
    if previous.get('profile_sha256') != sha(tracked[profile_path]):
        raise ValueError('Profile differs from baseline')
    index = inside(root, Path(profile['index_dir'])/'embeddings.jsonl')
    embedding_report = index.with_name('embedding_report.json')
    tracked.update({p: p.read_bytes() for p in (index, embedding_report)})
    if sha(tracked[index]) != profile['index_sha256']:
        raise ValueError('Index differs from pinned demo profile')
    selected = set(args.case or ([] if args.all_cases else ['CHG01', 'GEO01', 'MISS01']))
    known = {c['id'] for c in suite['cases']}
    if selected - known:
        raise ValueError('Unknown case ID')
    cases = [c for c in suite['cases'] if not selected or c['id'] in selected]
    prepared = []
    for case in cases:
        path = baseline/case['id']/'pipeline/search.json'
        tracked[path] = path.read_bytes()
        query, sources, search_hash, report = load_sources(path, index, embedding_report, 8)
        if query != case['question']:
            raise ValueError('Saved retrieval question differs from suite')
        catalog = [e for source in sources for e in evidence_catalog(source)]
        validate_sources(sources, profile)
        validate_model(report, profile)
        messages, metrics = wiednik_prompt(query, sources, catalog, document_language(profile),
                                          args.answer_language)
        prepared.append(dict(case=case, query=query, sources=sources, catalog=catalog,
                             messages=messages, metrics=metrics, search_hash=search_hash,
                             search=tracked[path], index=index, report=report))
    return profile, previous, prepared, tracked


def unchanged(tracked):
    if any(p.read_bytes() != raw for p, raw in tracked.items()):
        raise ValueError('Baseline, retrieval, suite, profile or index changed')


def one(item, model, profile, destination, key, timeout, sender=None, *, answer_language='pl'):
    edition = document_language(profile)
    language(answer_language)
    validate_sources(item['sources'], profile)
    validate_model(item.get('report', {}), profile)
    destination.mkdir(parents=True, exist_ok=False)
    search_path = destination/'search.json'
    search_path.write_bytes(item['search'])
    request = payload(model, item['messages'], item['catalog'])
    write(destination/'request.json', request)
    data, timing = (sender or request_selection)(key, request, timeout)
    write(destination/'response.json', data)
    write(destination/'timing.json', timing)
    raw_selection = validate_selection(parse_response(data, model), item['catalog'])
    selection, policy = refine_selection(item['query'], item['sources'], item['catalog'], raw_selection,
                                         document_language=edition)
    validate_selection(selection, item['catalog'])
    lookup = {e['evidence_id']:e for e in item['catalog']}
    ids = {lookup[eid]['source_id'] for eid in selection['direct_ids']}
    assessment = dict(schema_name='home-rag-answerability', schema_version=1,
        assessor_version='openai-probe-0.1.0', assessment_mode='evidence-selection',
        assessment_prompt='compact', provider='openai', model=model,
        returned_model=data['model'], response_id=data.get('id'), usage=data.get('usage'),
        query=item['query'], sources=item['sources'], search_sha256=item['search_hash'],
        index_sha256=profile['index_sha256'], status='assessed',
        evidence_selection=selection, native_evidence_policy=policy,
        prompt_projection=item['metrics'], decision=dict(sufficient=bool(ids),
        source_ids=[s['source_id'] for s in item['sources'] if s['source_id'] in ids],
        reason='Wybrano bezpośrednie dowody.' if ids else 'Brak bezpośrednich dowodów.'))
    assessment_path = destination/'assessment.json'
    write(assessment_path, assessment)
    selected, audit = select_assessed_sources(assessment_path, item['query'], item['sources'],
                                              item['search_hash'], profile['index_sha256'])
    answer = grounded_answer(item['query'], item['sources'], selected, assessment,
                             item['index'], profile['index_sha256'])
    report = dict(schema_name='home-rag-answer', schema_version=1,
        status='answered' if answer['answerable'] else 'insufficient_evidence',
        query=item['query'], index_sha256=profile['index_sha256'], search_sha256=item['search_hash'],
        sources=selected, assessment=audit, answer=answer, presentation='compact',
        rendered_answer=render_answer(answer, selected, item['query']))
    write(destination/'answer.json', report)
    presentation = present((destination/'answer.json').read_bytes(), assessment_path.read_bytes(),
                           profile, answer_language)
    write(destination/'presentation.json', presentation)
    (destination/'answer.md').write_text(presentation['rendered_answer']+'\n', encoding='utf-8')
    checks = inspect(item['case'], presentation, report, json.loads(item['search'])) if 'case' in item else None
    return dict(checks=checks, rendered_answer=presentation['rendered_answer'],
                evidence_selection=selection, usage=data.get('usage'), **timing)


def run(args):
    root = Path(__file__).resolve().parents[1]
    profile, previous, items, tracked = prepare(root, args)
    models = args.model or list(MODELS)
    if len(set(models)) != len(models):
        raise ValueError('Duplicate model')
    if not 5 <= args.timeout <= 120:
        raise ValueError('Timeout must be 5..120 seconds')
    output = inside(root, args.output_dir or Path('data/evaluations/wiednik_pl') /
        ('openai_assessment_' + datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S_%fZ')))
    if output.exists():
        raise ValueError('Output already exists; never overwrite previous results')
    key = read_key() if args.execute else None
    output.mkdir(parents=True, exist_ok=False)
    report = dict(schema_name='wiednik-openai-saved-retrieval-comparison', schema_version=1,
        created_at=datetime.now(timezone.utc).isoformat(), status='running',
        scope='assessment and deterministic answer replay; saved retrieval, not live end-to-end',
        baseline_summary=previous['summary'], baseline_case_count=len(previous['cases']),
        baseline_sha256=sha(tracked[inside(root, args.baseline)/'evaluation.json']),
        selected_cases=[i['case']['id'] for i in items], models=models,
        planned_api_calls=len(items)*len(models), api_calls_attempted=0,
        complimentary_billing_confirmed=False, human_verified=False,
        inputs={str(p.relative_to(root)):sha(raw) for p, raw in tracked.items()}, runs=[])
    write(output/'comparison.json', report)
    if not args.execute:
        for item in items:
            for model in models:
                write(output/model/item['case']['id']/'request.json',
                      payload(model, item['messages'], item['catalog']))
        report.update(status='prepared', inputs_unchanged=True)
        unchanged(tracked)
        write(output/'comparison.json', report)
        print('Prepared; no API calls. Use --execute for the declared comparison.')
    else:
        for model in models:
            for item in items:
                unchanged(tracked)
                case_id = item['case']['id']
                print(model, '/', case_id, flush=True)
                started = time.monotonic()
                row = dict(model=model, case_id=case_id, status='running')
                report['api_calls_attempted'] += 1
                try:
                    row.update(one(item, model, profile, output/model/case_id, key, args.timeout,
                                   answer_language=args.answer_language))
                    row['status'] = 'completed'
                except (OSError, ValueError, KeyError, TypeError, RuntimeError) as error:
                    # Never stringify arbitrary remote errors, which may echo a credential.
                    row.update(status='error', error_type=type(error).__name__)
                    if isinstance(error, RuntimeError):
                        row['error'] = str(error) if 'OpenAI ' in str(error) else 'Runtime failure'
                    elif isinstance(error, ValueError):
                        row['error'] = str(error)
                row['elapsed_seconds'] = round(time.monotonic()-started, 3)
                report['runs'].append(row)
                write(output/'comparison.json', report)
        unchanged(tracked)
        report.update(status='completed', inputs_unchanged=True,
            summary=dict(errors=sum(r['status']=='error' for r in report['runs']),
                         signal_alerts=sum(r.get('checks', {}).get('signals_ok') is False for r in report['runs']),
                         manual_review=len(report['runs'])))
        write(output/'comparison.json', report)
        lines = ['# Wiednik — OpenAI assessment na zapisanym retrievalu', '',
                 'Wyniki wymagają przeglądu semantycznego. To nie jest test publicznego endpointu.', '']
        for row in report['runs']:
            lines += [f"## {row['model']} / {row['case_id']}", '',
                      f"Status: {row['status']}; czas: {row['elapsed_seconds']} s", '',
                      json.dumps(row.get('checks', {}), ensure_ascii=False), '',
                      row.get('rendered_answer', row.get('error', row.get('error_type', ''))), '']
        (output/'comparison.md').write_text('\n'.join(lines).rstrip()+'\n', encoding='utf-8')
        print('Summary:', json.dumps(report['summary']))
    print('Saved:', output)
    return report


def parser():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--baseline', type=Path, default=Path('data/evaluations/wiednik_pl/eca_2023_28_baseline_v012'))
    p.add_argument('--profile', type=Path, default=Path('config/demo/wiednik_pl/eca_2023_28.json'))
    p.add_argument('--answer-language', choices=LANGUAGES, default='pl')
    p.add_argument('--suite', type=Path, default=Path('config/evaluation/wiednik_pl_eca_2023_28_v1.json'))
    p.add_argument('--model', action='append', choices=MODELS)
    group = p.add_mutually_exclusive_group()
    group.add_argument('--case', action='append')
    group.add_argument('--all-cases', action='store_true')
    p.add_argument('--output-dir', type=Path)
    p.add_argument('--execute', action='store_true')
    p.add_argument('--timeout', type=int, default=60)
    return p


if __name__ == '__main__':
    try:
        result = run(parser().parse_args())
        summary = result.get('summary', {})
        raise SystemExit(int(bool(summary.get('errors') or summary.get('signal_alerts'))))
    except KeyboardInterrupt:
        raise SystemExit('Interrupted; completed cases remain in comparison.json')
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise SystemExit('Preflight or input validation failed: ' + str(error))

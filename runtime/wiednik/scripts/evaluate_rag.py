"""Run a small local RAG evaluation; lexical checks are signals, not semantic grading."""
from __future__ import annotations
import argparse
from contextlib import redirect_stdout
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import subprocess
import time
import uuid
import ask

VERSION = '0.2.1'


def normalized(value):
    return ' '.join(value.casefold().split())


CITATION_KEYS={'book_id','pdf_page','chunk_type','report_number','chart_number','diagram_number',
               'diagram_segment','photo_number','photo_basis','context_pdf_page'}
ANNOTATION_COLLECTIONS={'chart_annotations','diagram_annotations','photo_annotations'}


def validate_extended_case(case):
    for key in ('rendered_patterns','manual_criteria'):
        values=case.get(key,[])
        if not isinstance(values,list) or any(not isinstance(v,str) or not v for v in values):
            raise ValueError('Invalid '+key)
        if key=='rendered_patterns':
            for value in values:re.compile(value)
    if not isinstance(case.get('required_citations',[]),list):raise ValueError('Invalid citation requirements')
    if not isinstance(case.get('annotation_requirements',[]),list):raise ValueError('Invalid annotation requirements')
    for spec in case.get('required_citations',[]):
        if (not isinstance(spec,dict) or not spec or not set(spec)<=CITATION_KEYS
                or any(type(v) not in (str,int) or not str(v) for v in spec.values())):
            raise ValueError('Invalid citation requirement')
        for key in ('pdf_page','report_number','chart_number','diagram_number','photo_number','context_pdf_page'):
            if key in spec and (type(spec[key]) is not int or spec[key]<1):raise ValueError('Invalid citation number')
    if not isinstance(case.get('required_citations',[]),list):raise ValueError('Invalid citation requirements')
    for spec in case.get('annotation_requirements',[]):
        if (not isinstance(spec,dict) or spec.get('collection') not in ANNOTATION_COLLECTIONS
                or not set(spec)<={'collection','classification','code'} or len(spec)<2
                or any(not isinstance(v,str) or not v for v in spec.values())):
            raise ValueError('Invalid annotation requirement')
    if not isinstance(case.get('annotation_requirements',[]),list):raise ValueError('Invalid annotation requirements')
    required=case.get('required_output',{})
    if not isinstance(required,dict) or not set(required)<={'book_id','index_chunks','presentation'}:
        raise ValueError('Invalid required output')
    if 'index_chunks' in required and (type(required['index_chunks']) is not int or required['index_chunks']<1):
        raise ValueError('Invalid expected index size')
    if 'presentation' in required and required['presentation'] not in {'compact','detailed'}:
        raise ValueError('Invalid expected presentation')
    if 'book_id' in required and (not isinstance(required['book_id'],str) or not required['book_id']):
        raise ValueError('Invalid expected book')


def extended_checks(case,answer,search,cited):
    def citation_matches(spec,source):
        c=source['chunk'];photo=c.get('photo_context') or {}
        facts=dict(book_id=c.get('book_id'),chunk_type=c.get('chunk_type'),
            report_number=(c.get('report_context') or {}).get('number'),
            chart_number=(c.get('chart_context') or {}).get('number'),
            diagram_number=(c.get('diagram_context') or {}).get('number'),
            diagram_segment=(c.get('diagram_context') or {}).get('segment'),
            photo_number=photo.get('number'),photo_basis=photo.get('basis'))
        for key,value in spec.items():
            if key=='pdf_page':
                if value not in c.get('book_page_numbers',[]):return False
            elif key=='context_pdf_page':
                if value not in {x['book_pdf_page'] for x in photo.get('record',{}).get('context_links',[])}:return False
            elif facts.get(key)!=value:return False
        return True
    result={}
    if 'required_citations' in case:
        result['missing_citation_requirements']=[spec for spec in case['required_citations'] if not any(citation_matches(spec,s) for s in cited)]
    if 'annotation_requirements' in case:
        result['missing_annotation_requirements']=[spec for spec in case['annotation_requirements']
            if not any(all(item.get(k)==v for k,v in spec.items() if k!='collection')
                for item in answer.get(spec['collection'],[]))]
    if 'rendered_patterns' in case:
        text=normalized(answer.get('rendered_answer',''))
        result['missing_rendered_patterns']=[p for p in case['rendered_patterns'] if re.search(p,text) is None]
    if 'required_output' in case:
        facts=dict(book_id=(answer.get('book') or {}).get('book_id'),index_chunks=search.get('index_chunks'),presentation=answer.get('presentation'))
        result['output_mismatches']=[dict(field=k,expected=v,actual=facts.get(k)) for k,v in case['required_output'].items() if facts.get(k)!=v]
    return result


def load_suite(path):
    suite = json.loads(path.read_text(encoding='utf-8'))
    if suite.get('schema_name') != 'home-rag-evaluation-suite' or suite.get('schema_version') != 1:
        raise ValueError('Invalid suite schema')
    if 'require_single_index_snapshot' in suite and type(suite['require_single_index_snapshot']) is not bool:
        raise ValueError('Invalid index snapshot requirement')
    cases = suite.get('cases')
    if not isinstance(cases, list) or not cases:
        raise ValueError('Suite must contain cases')
    ids = set()
    for case in cases:
        ident = case.get('id', '')
        if not re.fullmatch(r'[A-Za-z0-9_-]+', ident) or ident in ids:
            raise ValueError('Invalid or duplicate case ID')
        ids.add(ident)
        validate_extended_case(case)
        if not isinstance(case.get('question'), str) or not 1 <= len(case['question'].strip()) <= 2000:
            raise ValueError('Invalid question')
        if type(case.get('answerable')) is not bool:
            raise ValueError('Missing expected answerability')
        if not isinstance(case.get('expected_answer'), str):
            raise ValueError('Missing reference answer')
        for field in ('answer_patterns', 'source_patterns'):
            if not isinstance(case.get(field), list) or not all(isinstance(p, str) and p for p in case[field]):
                raise ValueError('Invalid check patterns')
            for pattern in case[field]:
                re.compile(pattern)
    return suite


def inspect_result(case, answer, search):
    claims = answer['answer']['claims']
    text = normalized(' '.join(claim['text'] for claim in claims))
    sources = {source['source_id']: source for source in answer['sources']}
    quotes_valid = not answer['answer']['answerable'] or bool(claims)
    cited = []
    for claim in claims:
        if not claim.get('evidence'):
            quotes_valid = False
        for evidence in claim.get('evidence', []):
            source = sources.get(evidence.get('source_id'))
            quote = evidence.get('quote')
            if (source is None or not isinstance(quote, str) or not quote.strip()
                    or ' '.join(quote.split()) not in ' '.join(source['chunk']['text'].split())):
                quotes_valid = False
            elif source not in cited:
                cited.append(source)
    def missing(patterns, value):
        return [p for p in patterns if re.search(p, value) is None]
    retrieved_text = normalized(' '.join(s['chunk']['text'] for s in search['results']))
    cited_text = normalized(' '.join(s['chunk']['text'] for s in cited))
    expected = case['answerable']
    decision_ok = answer['answer']['answerable'] is expected
    if not expected and claims:
        decision_ok = False
    checks = {'answerability_matches': decision_ok,
              'quotes_present_in_sources': quotes_valid,
              'missing_answer_patterns': missing(case['answer_patterns'], text),
              'missing_retrieval_patterns': missing(case['source_patterns'], retrieved_text),
              'missing_cited_source_patterns': missing(case['source_patterns'], cited_text)}
    checks['signals_ok'] = (decision_ok and quotes_valid and not any(checks[key] for key in
        ('missing_answer_patterns', 'missing_retrieval_patterns', 'missing_cited_source_patterns')))
    extra=extended_checks(case,answer,search,cited)
    checks.update(extra)
    checks['signals_ok']=checks['signals_ok'] and not any(extra.values())
    return checks


def write_report(output, report):
    ask.write(output / 'evaluation.json', report)
    lines = ['# Home RAG — ewaluacja', '',
             f"Wersja: {VERSION}. Przypadki: {len(report['cases'])}.", '',
             'Sprawdzenia leksykalne i obecność cytatów nie dowodzą poprawności znaczenia.',
             'Każdą odpowiedź należy ocenić w review.json: pass / fail oraz komentarz.', '']
    for item in report['cases']:
        lines += [f"## {item['id']}", '', item['question'], '',
                  '**Wzorzec:** ' + item['expected_answer'], '',
                  f"**Czas:** {item['elapsed_seconds']:.2f} s. **Status:** {item['status']}", '']
        if item.get('manual_criteria'):
            lines += ['**Kryteria przeglądu:**','']+['- '+c for c in item['manual_criteria']]+['']
        if 'checks' in item:
            lines += ['**Sprawdzenia:** ' + json.dumps(item['checks'], ensure_ascii=False), '',
                      '**Czasy etapów:** ' + json.dumps(item['stage_seconds']), '',
                      '**Odpowiedź:**', '', item['rendered_answer'], '']
        else:
            lines += ['**Błąd:** ' + item['error'], '']
    (output / 'evaluation.md').write_text('\n'.join(lines), encoding='utf-8')


def evaluate(args, root=None, pipeline=None):
    root = (root or Path(__file__).resolve().parents[1]).resolve()
    suite_path = ask.within(root, args.suite)
    suite = load_suite(suite_path)
    selected = set(args.case or [])
    unknown = selected - {c['id'] for c in suite['cases']}
    if unknown:
        raise ValueError('Unknown case IDs: ' + ', '.join(sorted(unknown)))
    cases = [c for c in suite['cases'] if not selected or c['id'] in selected]
    output = ask.within(root, args.output_dir or Path('data/evaluations') / (
        datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S') + '_' + uuid.uuid4().hex[:8]))
    output.mkdir(parents=True, exist_ok=False)
    report = {'schema_name': 'home-rag-evaluation', 'schema_version': 1,
              'evaluator_version': VERSION, 'suite_sha256': hashlib.sha256(suite_path.read_bytes()).hexdigest(),
              'suite': suite, 'config': {k: str(v) if isinstance(v, Path) else v for k, v in vars(args).items()},
              'created_at': datetime.now(timezone.utc).isoformat(), 'status': 'running', 'cases': []}
    pipeline = pipeline or ask.run_pipeline
    review = []
    for number, case in enumerate(cases, 1):
        print(f"[{number}/{len(cases)}] {case['id']}: {case['question']}", flush=True)
        run = output / case['id']
        item = {**case, 'run_dir': str(run)}
        started = time.perf_counter()
        stages = []
        def timed_runner(command, **kwargs):
            before = time.perf_counter()
            try:
                return subprocess.run(command, **kwargs)
            finally:
                stages.append(round(time.perf_counter() - before, 3))
        config = ask.parser().parse_args([case['question'], '--output-dir', str(run),
            '--index-dir', str(args.index_dir), '--model', args.model, '--think', args.think,
            '--top-k', str(args.top_k), '--api-url', args.api_url, '--timeout', str(args.timeout),
            '--embedding-image', args.embedding_image,
            '--answer-mode', getattr(args, 'answer_mode', 'evidence-first')])
        if getattr(args,'retriever_container',None):config.retriever_container=args.retriever_container
        config.assessment_prompt=getattr(args,'assessment_prompt','legacy');config.rerank=getattr(args,'rerank',False)
        try:
            with (output / (case['id'] + '.log')).open('w', encoding='utf-8') as handle, redirect_stdout(handle):
                pipeline(config, root=root, runner=timed_runner)
            answer = json.loads((run / 'answer.json').read_text(encoding='utf-8'))
            search = json.loads((run / 'search.json').read_text(encoding='utf-8'))
            if answer.get('query') != case['question'] or search.get('query') != case['question']:
                raise ValueError('Result question mismatch')
            item.update(status='completed', checks=inspect_result(case, answer, search),
                        rendered_answer=answer['rendered_answer'], index_sha256=answer.get('index_sha256'),
                        stage_seconds=dict(zip(('retrieval', 'assessment', 'answer'), stages)))
        except Exception as error:
            item.update(status='error', error=str(error))
        item['elapsed_seconds'] = round(time.perf_counter() - started, 3)
        report['cases'].append(item)
        review.append({'id': case['id'], 'verdict': 'pending', 'comment': '',
                       'criteria': 'Odpowiedź poprawna, kompletna, w zakresie pytania; cytaty ją uzasadniają; poprawne kolumny i liczności.',
                       'case_criteria':case.get('manual_criteria',[])})
        write_report(output, report)
        ask.write(output / 'review.json', review)
    errors = sum(c['status'] == 'error' for c in report['cases'])
    alerts = sum(c.get('checks', {}).get('signals_ok') is False for c in report['cases'])
    snapshots=sorted({c.get('index_sha256') for c in report['cases'] if c.get('index_sha256')})
    if suite.get('require_single_index_snapshot') is True:
        consistent=(len(snapshots)==1 and all(c.get('index_sha256')==snapshots[0] for c in report['cases'] if c['status']=='completed'))
        report['index_snapshot_check']=dict(consistent=consistent,sha256=snapshots)
        if not consistent:alerts+=1
    report.update(status='completed', summary={'errors': errors, 'signal_alerts': alerts,
                                              'human_reviews_pending': len(cases)})
    write_report(output, report)
    print(f'Errors: {errors}; signal alerts: {alerts}; manual review: {len(cases)}')
    print('Saved:', output)
    return 2 if errors else (1 if alerts else 0)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--suite', type=Path, default=Path('config/evaluation/sample_book_100_v1.json'))
    parser.add_argument('--output-dir', type=Path)
    parser.add_argument('--case', action='append', help='Run only this ID (repeatable)')
    parser.add_argument('--index-dir', type=Path, default=Path(ask.DEFAULT_INDEX))
    parser.add_argument('--answer-mode', choices=('evidence-first', 'two-stage'), default='evidence-first')
    parser.add_argument('--model', default='qwen3.5:4b')
    parser.add_argument('--think', choices=('false', 'true', 'auto'), default='false')
    parser.add_argument('--top-k', type=int, default=8)
    parser.add_argument('--api-url', default='http://127.0.0.1:11434')
    parser.add_argument('--timeout', type=int, default=600)
    parser.add_argument('--rerank',action='store_true')
    parser.add_argument('--retriever-container')
    parser.add_argument('--assessment-prompt',choices=('legacy','compact'),default='legacy')
    parser.add_argument('--embedding-image', default='home-rag-embedding:0.1.0')
    args = parser.parse_args()
    if args.top_k < 1 or args.timeout < 1:
        parser.error('top-k and timeout must be positive')
    try:
        code = evaluate(args)
    except (OSError, ValueError) as error:
        parser.error(str(error))
    raise SystemExit(code)


if __name__ == '__main__':
    main()

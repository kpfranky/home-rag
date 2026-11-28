"""Dated Wiednik regression: live retrieval or offline presentation replay."""
import argparse
from contextlib import redirect_stdout
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import time
import uuid

import ask_wiednik_openai as live
from compare_wiednik_openai import write
from evaluate_rag import load_suite, normalized
from evaluate_wiednik import inspect


def public_checks(case, public, answer, search):
    checks = inspect(case,public,answer,search)
    text = normalized(public['rendered_answer'])
    checks['missing_visible_answer_patterns'] = [p for p in case['answer_patterns'] if not re.search(p,text)]
    checks['public_citations_ok'] = (not public['answerable'] or bool(public['sources']) and all(
        s.get('title') and s.get('publisher') and s.get('pdf_pages') and s.get('quotes')
        and s['title'] in public['rendered_answer'] for s in public['sources']))
    checks['no_technical_citation_fields'] = 'chunk:' not in public['rendered_answer']
    checks['signals_ok'] = bool(checks['signals_ok'] and not checks['missing_visible_answer_patterns']
        and checks['public_citations_ok'] and checks['no_technical_citation_fields'])
    return checks


def evaluate(args, root=None, executor=live.run):
    root = Path(root or Path(__file__).resolve().parents[1]).resolve()
    suite_path = live.inside(root,args.suite)
    suite_raw = suite_path.read_bytes()
    suite = load_suite(suite_path)
    baseline_path = live.inside(root,args.baseline)
    baseline_raw = baseline_path.read_bytes()
    baseline = json.loads(baseline_raw)
    if (baseline.get('status') != 'completed' or baseline.get('summary',{}).get('errors') != 0
            or baseline.get('summary',{}).get('signal_alerts') != 0
            or len(baseline.get('cases',[])) != 9
            or baseline.get('suite_sha256') != live.sha(suite_path)):
        raise ValueError('Expected matching baseline 9/9 without alerts')
    cases = suite['cases']
    if args.case:
        if set(args.case)-{c['id'] for c in cases}: raise ValueError('Unknown case')
        cases = [c for c in cases if c['id'] in args.case]
    replay = live.inside(root,args.replay_dir) if args.replay_dir else None
    # Fail before creating an output or performing any API call if inputs are absent.
    if replay:
        for case in cases:
            for name in ('answer.json','assessment.json','search.json'):
                if not (replay/case['id']/name).is_file(): raise ValueError('Missing replay file: '+name)
    mode = 'live' if args.live else 'replay'
    output = live.inside(root,args.output_dir or Path('data/evaluations/wiednik_pl') /
        ('openai_'+mode+'_regression_'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')+'_'+uuid.uuid4().hex[:8]))
    output.mkdir(parents=True,exist_ok=False)
    report = dict(schema_name='wiednik-openai-regression',schema_version=1,status='running',
        created_at=datetime.now(timezone.utc).isoformat(),mode=mode,model=args.model,
        baseline_summary=baseline['summary'],baseline_case_count=9,
        baseline_sha256=live.sha(baseline_path),suite_sha256=live.sha(suite_path),
        human_verified=False,cases=[])
    for n,case in enumerate(cases,1):
        print(f"[{n}/{len(cases)}] {case['id']}: {case['question']}",flush=True)
        if suite_path.read_bytes()!=suite_raw or baseline_path.read_bytes()!=baseline_raw:
            raise ValueError('Evaluation inputs changed')
        destination = output/case['id']
        options = ['--output-dir',str(destination),'--model',args.model,
                   '--deadline',str(args.deadline)]
        if args.retriever_container: options += ['--retriever-container',args.retriever_container]
        options += [case['question']] if args.live else ['--saved-run',str(replay/case['id'])]
        config = live.parser().parse_args(options)
        started = time.monotonic()
        row = dict(id=case['id'],question=case['question'],expected_answer=case['expected_answer'])
        try:
            with (output/(case['id']+'.log')).open('w',encoding='utf-8') as log, redirect_stdout(log):
                manifest = executor(config,root=root)
            if manifest['status'] != 'completed':
                raise RuntimeError(manifest.get('error_code','pipeline_failed'))
            public = json.loads((destination/'answer.json').read_bytes())
            pipeline = live.inside(root,Path(public['pipeline_path']))
            answer = json.loads((pipeline/'answer.json').read_bytes())
            search = json.loads((pipeline/'search.json').read_bytes())
            if public['query'] != case['question'] or search['query'] != case['question']:
                raise ValueError('Result question differs')
            row.update(status='completed',checks=public_checks(case,public,answer,search),
                rendered_answer=public['rendered_answer'],pipeline_elapsed_seconds=manifest['elapsed_seconds'])
        except (OSError,ValueError,KeyError,TypeError,RuntimeError) as error:
            row.update(status='error',error_type=type(error).__name__,error=str(error))
        row['elapsed_seconds'] = round(time.monotonic()-started,3)
        report['cases'].append(row)
        write(output/'evaluation.json',report)
    report.update(status='completed',summary=dict(errors=sum(c['status']=='error' for c in report['cases']),
        signal_alerts=sum(c.get('checks',{}).get('signals_ok') is False for c in report['cases']),
        manual_review=len(cases)),inputs_unchanged=(suite_path.read_bytes()==suite_raw and baseline_path.read_bytes()==baseline_raw))
    write(output/'evaluation.json',report)
    write(output/'review.json',[dict(id=c['id'],verdict='pending',comment='') for c in cases])
    lines = ['# Wiednik — regresja OpenAI ('+mode+')','',
        'Ocena automatyczna; wymagany przegląd semantyczny. Replay nie jest testem live.', '']
    for row in report['cases']:
        lines += ['## '+row['id'],'',f"Status: {row['status']}; czas: {row['elapsed_seconds']} s",'',
            json.dumps(row.get('checks',{}),ensure_ascii=False),'',row.get('rendered_answer',row.get('error','')),'']
    lines += ['Podsumowanie: '+json.dumps(report['summary']), '']
    (output/'evaluation.md').write_text('\n'.join(lines).rstrip()+'\n',encoding='utf-8')
    print('Summary:',json.dumps(report['summary']));print('Saved:',output)
    return report


def parser():
    p=argparse.ArgumentParser(description=__doc__)
    mode=p.add_mutually_exclusive_group(required=True)
    mode.add_argument('--live',action='store_true')
    mode.add_argument('--replay-dir',type=Path)
    p.add_argument('--suite',type=Path,default=Path('config/evaluation/wiednik_pl_eca_2023_28_v1.json'))
    p.add_argument('--baseline',type=Path,default=Path('data/evaluations/wiednik_pl/eca_2023_28_baseline_v012/evaluation.json'))
    p.add_argument('--output-dir',type=Path)
    p.add_argument('--model',choices=live.MODELS,default=live.MODEL)
    p.add_argument('--deadline',type=int,default=90)
    p.add_argument('--retriever-container')
    p.add_argument('--case',action='append')
    return p


if __name__=='__main__':
    try:
        result=evaluate(parser().parse_args())
        raise SystemExit(int(bool(result['summary']['errors'] or result['summary']['signal_alerts']
                                 or not result['inputs_unchanged'])))
    except (OSError,ValueError,KeyError,TypeError) as error:
        raise SystemExit(str(error))

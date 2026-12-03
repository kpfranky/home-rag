"""Live E5 retrieval plus OpenAI evidence selection, supervised by a total deadline."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
import time
import uuid

from answer_question import evidence_catalog, load_sources, select_assessed_sources
from assessment_prompt import wiednik_prompt
from compare_wiednik_openai import one, write
from openai_evidence_client import MODELS, read_key
from wiednik_language import LANGUAGES, document_language, language, validate_model, validate_sources
from wiednik_public_presentation import public_answer

MODEL = 'gpt-5.4-mini-2026-03-17'
TIMEOUT_MESSAGE = 'Przekroczono czas oczekiwania na odpowiedź. Spróbuj ponownie później.'
ERROR_MESSAGE = 'Nie udało się przetworzyć pytania. Spróbuj ponownie później.'


def inside(root, value):
    path = (root/value).resolve()
    path.relative_to(root)
    return path


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def retrieval_command(root, index, output, question, image, container_name, resident=None, native=False):
    mapped = lambda p: '/work/' + p.relative_to(root).as_posix()
    common = [mapped(index/'embeddings.jsonl'), '--query', question,
        '--prefer-table-rows', '--scope-report', '--scope-chart', '--scope-photo',
        '--top-k', '8', '--output', mapped(output/'search.json')]
    if native:
        if resident: raise ValueError('Native retrieval cannot use a resident container')
        return [sys.executable,str(root/'scripts/search_chunks.py'),str(index/'embeddings.jsonl'),
            '--query',question,'--prefer-table-rows','--scope-report','--scope-chart','--scope-photo',
            '--top-k','8','--output',str(output/'search.json')]
    if resident:
        return ['docker','exec',resident,'python','scripts/query_retrieval.py',*common]
    return ['docker','run','--rm','--pull','never','--name',container_name,
        '--network','none','--cpus','1','--memory','1536m','--memory-swap','1536m',
        '--pids-limit','256','--cap-drop','ALL','--security-opt','no-new-privileges',
        '--user',f'{os.getuid()}:{os.getgid()}','-e','HOME=/tmp',
        '-v',str(root)+':/work:ro','-v',str(output)+':'+mapped(output),
        '-w','/work',image,'scripts/search_chunks.py',*common]


def event(output, **value):
    value['at'] = datetime.now(timezone.utc).isoformat()
    with (output/'events.jsonl').open('a',encoding='utf-8') as handle:
        handle.write(json.dumps(value,ensure_ascii=False)+'\n')


def worker(job_path):
    root = Path(__file__).resolve().parents[1]
    job = json.loads(job_path.read_bytes())
    output = inside(root, Path(job['output']))
    profile_path = inside(root, Path(job['profile']))
    profile_raw = profile_path.read_bytes()
    profile = json.loads(profile_raw)
    edition = document_language(profile)
    answer_language = language(job.get('answer_language', 'pl'))
    index = inside(root, Path(profile['index_dir']))
    if (profile.get('schema_name') != 'wiednik-document-profile'
            or sha(index/'embeddings.jsonl') != profile['index_sha256']):
        raise ValueError('Profile or pinned index differs')
    embedding_report = index/'embedding_report.json'
    original_report_hash = sha(embedding_report)
    key = read_key(job.get('key_file')) if not job.get('saved_run') else None
    if job.get('saved_run'):
        pipeline = inside(root, Path(job['saved_run']))
        query,sources,search_hash,report = load_sources(pipeline/'search.json',
            index/'embeddings.jsonl',embedding_report,8)
        validate_sources(sources, profile)
        validate_model(report, profile)
        select_assessed_sources(pipeline/'assessment.json',query,sources,search_hash,profile['index_sha256'])
    else:
        stage = 'retrieval'
        started = time.monotonic()
        event(output,stage=stage,status='running')
        command = retrieval_command(root,index,output,job['question'],job['image'],
                                    job['container_name'],job.get('resident'),job.get('native',False))
        with (output/'retrieval.log').open('w',encoding='utf-8') as log:
            done = subprocess.run(command,cwd=root,stdout=log,stderr=subprocess.STDOUT,check=False,
                env={**os.environ,'HF_HUB_OFFLINE':'1','TRANSFORMERS_OFFLINE':'1'})
        if done.returncode:
            event(output,stage=stage,status='failed',exit_code=done.returncode,
                  elapsed_seconds=round(time.monotonic()-started,3))
            raise RuntimeError('Retrieval failed; inspect retrieval.log')
        query,sources,search_hash,report = load_sources(output/'search.json',
            index/'embeddings.jsonl',embedding_report,8)
        if query != job['question'] or report['output_sha256'] != profile['index_sha256']:
            raise ValueError('Retrieved query or index differs')
        event(output,stage=stage,status='completed',elapsed_seconds=round(time.monotonic()-started,3))
        catalog = [e for s in sources for e in evidence_catalog(s)]
        if not catalog:
            raise ValueError('Empty retrieval catalog; cannot run this assessment path')
        validate_sources(sources, profile)
        validate_model(report, profile)
        messages,metrics = wiednik_prompt(query, sources, catalog, edition, answer_language)
        item = dict(query=query,sources=sources,catalog=catalog,messages=messages,metrics=metrics,
                    search_hash=search_hash,search=(output/'search.json').read_bytes(),
                    index=index/'embeddings.jsonl',report=report)
        pipeline = output/'pipeline'
        started = time.monotonic()
        event(output,stage='assessment_and_answer',status='running')
        one(item,job['model'],profile,pipeline,key,min(60,job['deadline']),
            answer_language=answer_language)
        event(output,stage='assessment_and_answer',status='completed',
              elapsed_seconds=round(time.monotonic()-started,3))
    result = public_answer((pipeline/'answer.json').read_bytes(),
                          (pipeline/'assessment.json').read_bytes(),profile,answer_language)
    if (job.get('question') and result['query'] != job['question']):
        raise ValueError('Answer question differs')
    if (profile_path.read_bytes() != profile_raw or sha(index/'embeddings.jsonl') != profile['index_sha256']
            or sha(embedding_report) != original_report_hash):
        raise ValueError('Inputs changed during execution')
    result['pipeline_path'] = str(pipeline.relative_to(root))
    write(output/'answer.json',result)
    (output/'answer.md').write_text(result['rendered_answer']+'\n',encoding='utf-8')
    event(output,stage='presentation',status='completed')


def terminate(process):
    if process.poll() is not None:
        return
    try:
        os.killpg(process.pid,signal.SIGTERM)
    except ProcessLookupError:
        return
    try:
        process.wait(timeout=2)
    except subprocess.TimeoutExpired:
        try: os.killpg(process.pid,signal.SIGKILL)
        except ProcessLookupError: pass
        process.wait(timeout=2)


def run(args, root=None):
    root = Path(root or Path(__file__).resolve().parents[1]).resolve()
    if bool(args.question) == bool(args.saved_run):
        raise ValueError('Provide a question OR --saved-run')
    if args.question and not 1 <= len(args.question.strip()) <= 2000:
        raise ValueError('Question must have 1..2000 characters')
    if not 1 <= args.deadline <= 180:
        raise ValueError('Deadline must be 1..180 seconds')
    if args.retriever_container and not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,127}',args.retriever_container):
        raise ValueError('Invalid resident container name')
    if args.native_retrieval and args.retriever_container:
        raise ValueError('Choose native retrieval OR resident container')
    ident = uuid.uuid4().hex
    profile = inside(root,args.profile)
    if args.saved_run: inside(root,args.saved_run)
    if not profile.is_file(): raise ValueError('Profile file missing')
    edition = document_language(json.loads(profile.read_bytes()))
    answer_language = language(args.answer_language)
    output = inside(root,args.output_dir or Path('data/evaluations') / ('wiednik_'+edition) /
        ('live_openai_'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')+'_'+ident[:8]))
    output.mkdir(parents=True,exist_ok=False)
    job = dict(question=args.question,output=str(output.relative_to(root)),
        profile=str(profile.relative_to(root)),model=args.model,image=args.embedding_image,
        answer_language=answer_language,
        resident=args.retriever_container,deadline=args.deadline,
        native=args.native_retrieval,key_file=str(args.key_file) if args.key_file else None,
        container_name='wiednik-query-'+ident,
        saved_run=str(args.saved_run) if args.saved_run else None)
    write(output/'job.json',job)
    manifest = dict(schema_name='wiednik-openai-live-run',schema_version=1,
        created_at=datetime.now(timezone.utc).isoformat(),status='running',model=args.model,
        query=args.question,deadline_seconds=args.deadline,scope='presentation-only' if args.saved_run else 'live-retrieval-and-openai',
        output_dir=str(output.relative_to(root)),document_language=edition,
        answer_language=answer_language,stages=[])
    write(output/'run.json',manifest)
    started = time.monotonic()
    process = None
    try:
        with (output/'worker.log').open('w',encoding='utf-8') as log:
            process = subprocess.Popen([sys.executable,str(root/'scripts/ask_wiednik_openai.py'),
                '--_worker',str(output/'job.json')],cwd=root,stdout=log,stderr=subprocess.STDOUT,
                start_new_session=True)
            code = process.wait(timeout=args.deadline)
        if code:
            manifest.update(status='failed',error_code='pipeline_failed',message=ERROR_MESSAGE)
        else:
            value = json.loads((output/'answer.json').read_bytes())
            if value.get('schema_name') != 'wiednik-public-answer':
                raise ValueError('Invalid worker output')
            manifest.update(status='completed',answer_status=value['status'],
                index_sha256=value['index_sha256'],query=value['query'])
    except subprocess.TimeoutExpired:
        manifest.update(status='timed_out',error_code='deadline_exceeded',message=TIMEOUT_MESSAGE)
    except KeyboardInterrupt:
        manifest.update(status='interrupted',error_code='interrupted',message='Przerwano przetwarzanie.')
    except (OSError,ValueError,KeyError,TypeError):
        manifest.update(status='failed',error_code='supervisor_failed',message=ERROR_MESSAGE)
    finally:
        if process is not None: terminate(process)
        manifest['pipeline_elapsed_seconds'] = round(time.monotonic()-started,3)
        # Only a uniquely named container belonging to this request can be removed.
        if (manifest['status'] != 'completed' and not args.saved_run
                and not args.retriever_container and not args.native_retrieval):
            try:
                cleanup = subprocess.run(['docker','rm','-f',job['container_name']],
                    capture_output=True,timeout=10,check=False)
                manifest['cleanup_exit_code'] = cleanup.returncode
            except (OSError,subprocess.TimeoutExpired):
                manifest['cleanup_error'] = True
        events = output/'events.jsonl'
        if events.is_file():
            for line in events.read_text().splitlines():
                try:
                    if line: manifest['stages'].append(json.loads(line))
                except ValueError:
                    manifest['incomplete_event_log'] = True
        manifest['elapsed_seconds'] = round(time.monotonic()-started,3)
        write(output/'run.json',manifest)
    if not args.quiet:
        print(value['rendered_answer'] if manifest['status']=='completed' else manifest['message'])
        print('Status:',manifest['status'],'| czas:',manifest['elapsed_seconds'],'s')
        print('Saved:',output)
    return manifest


def parser():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('question',nargs='?')
    p.add_argument('--saved-run',type=Path)
    p.add_argument('--profile',type=Path,default=Path('config/demo/wiednik_pl/eca_2023_28.json'))
    p.add_argument('--answer-language',choices=LANGUAGES,default='pl')
    p.add_argument('--output-dir',type=Path)
    p.add_argument('--model',choices=MODELS,default=MODEL)
    p.add_argument('--deadline',type=int,default=90)
    p.add_argument('--embedding-image',default='home-rag-embedding:0.1.0')
    p.add_argument('--retriever-container')
    p.add_argument('--native-retrieval',action='store_true',help='Run inside the verified embedding runtime without Docker-in-Docker')
    p.add_argument('--key-file',type=Path,help='Credential file outside repository; path only, never the key')
    p.add_argument('--quiet',action='store_true')
    p.add_argument('--_worker',type=Path,help=argparse.SUPPRESS)
    return p


if __name__ == '__main__':
    args = parser().parse_args()
    try:
        if args._worker:
            worker(args._worker)
        else:
            result = run(args)
            raise SystemExit(0 if result['status']=='completed' else 124 if result['status']=='timed_out' else 1)
    except (OSError,ValueError,KeyError,TypeError,RuntimeError) as error:
        # Client errors contain no HTTP body or Authorization header.
        raise SystemExit(f'{type(error).__name__}: {error}')

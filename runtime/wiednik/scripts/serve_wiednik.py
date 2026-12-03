"""Small public-report demo HTTP server; the API secret stays in the backend."""
import argparse
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import secrets
import signal
import sqlite3
import threading
import time
from urllib.parse import urlsplit
import uuid

import ask_wiednik_openai as live
from openai_evidence_client import read_key
from wiednik_language import LANGUAGES, document_language, validate_model

VERSION='0.1.0'


class Limits:
    def __init__(self,path,per_minute=6,per_day=60):
        self.path=Path(path);self.per_minute=per_minute;self.per_day=per_day
        with sqlite3.connect(self.path) as db:
            db.execute('CREATE TABLE IF NOT EXISTS requests (id TEXT PRIMARY KEY, at REAL NOT NULL)')
    def reserve(self,ident,now=None):
        now=time.time() if now is None else now
        day=datetime.fromtimestamp(now,timezone.utc).replace(hour=0,minute=0,second=0,microsecond=0).timestamp()
        with sqlite3.connect(self.path,timeout=5,isolation_level=None) as db:
            db.execute('BEGIN IMMEDIATE')
            minute=db.execute('SELECT count(*) FROM requests WHERE at>=?',(now-60,)).fetchone()[0]
            daily=db.execute('SELECT count(*) FROM requests WHERE at>=?',(day,)).fetchone()[0]
            if minute>=self.per_minute or daily>=self.per_day:
                db.rollback();return False
            db.execute('INSERT INTO requests VALUES (?,?)',(ident,now))
            db.commit();return True


def safe_result(value,expected_query,edition='pl',answer_language='pl'):
    if (value.get('schema_name')!='wiednik-public-answer' or value.get('query')!=expected_query
            or type(value.get('answerable')) is not bool
            or value.get('status') not in {'answered','insufficient_evidence'}
            or not isinstance(value.get('rendered_answer'),str) or not value['rendered_answer'].strip()
            or value.get('document_language','pl')!=edition
            or value.get('answer_language','pl')!=answer_language
            or not isinstance(value.get('sources'),list)):
        raise ValueError('Invalid public answer')
    if value['answerable'] != bool(value['sources']):
        raise ValueError('Answerability and citations disagree')
    for source in value['sources']:
        if (not source.get('source_id') or not source.get('title') or not source.get('publisher')
                or not source.get('quotes') or not source.get('pdf_pages')
                or source.get('quote_language','pl')!=edition
                or any(type(p) is not int or p<1 for p in source['pdf_pages'])):
            raise ValueError('Incomplete public citation')
    # Do not expose file paths, full assessment, model request, or operational logs.
    result={k:value[k] for k in ('query','answerable','rendered_answer','status')}
    result.update(document_language=edition,answer_language=answer_language)
    result['sources']=[{**{k:s[k] for k in ('source_id','publisher','title','pdf_pages','quotes')},
                        'quote_language':edition}
                       for s in value['sources']]
    calculation=value.get('calculation')
    if calculation is not None and not isinstance(calculation,dict):raise ValueError('Invalid calculation')
    result['calculation']=None if calculation is None else {k:calculation[k] for k in
        ('source_id','quote','pdf_page','paragraph','start_year','end_year','start_percent','end_percent','difference_pp')
        if k in calculation}
    return result


class App:
    def __init__(self,root,args,executor=live.run):
        self.root=Path(root).resolve();self.args=args;self.executor=executor
        self.output=live.inside(self.root,args.output_dir)
        self.output.mkdir(parents=True,exist_ok=True)
        self.limits=Limits(self.output/'http_limits.sqlite3',args.per_minute,args.per_day)
        self.active=threading.BoundedSemaphore(1);self.log_lock=threading.Lock()
        self.profile=json.loads(live.inside(self.root,args.profile).read_bytes())
        self.edition=document_language(self.profile)
        self.profiles={self.edition:(args.profile,self.profile)}
        for path in args.additional_profile:
            profile=json.loads(live.inside(self.root,path).read_bytes())
            edition=document_language(profile)
            if edition in self.profiles:
                raise ValueError('Only one profile per document language is allowed')
            self.profiles[edition]=(path,profile)
        self.origins=set(args.origin or [])
        self.html=(self.root/'web/wiednik.html').read_text(encoding='utf-8')
        options=''.join(f'<option value="{code}"'+(' selected' if code==self.edition else '')
                        +f'>{code.upper()}</option>' for code in sorted(self.profiles,reverse=True))
        self.html=self.html.replace('{{DOCUMENT_OPTIONS}}',options)
        self.html=self.html.replace('{{ANSWER_LANGUAGE}}',args.answer_language)

    def preflight(self):
        indexes, checksums = set(), set()
        for _,profile in self.profiles.values():
            if profile.get('schema_name')!='wiednik-document-profile': raise ValueError('Invalid profile')
            index=live.inside(self.root,Path(profile['index_dir']))
            checksum=profile['index_sha256']
            if index in indexes or checksum in checksums:
                raise ValueError('Document editions must have separate indexes')
            indexes.add(index)
            checksums.add(checksum)
            if live.sha(index/'embeddings.jsonl')!=profile['index_sha256']:
                raise ValueError('Pinned index checksum differs')
            report=index/'embedding_report.json'
            if not report.is_file(): raise ValueError('Embedding report missing')
            validate_model(json.loads(report.read_bytes()), profile)
        read_key(self.args.key_file)

    def ask(self,question,ident,document_language=None,answer_language=None):
        edition=self.edition if document_language is None else document_language
        response_language=self.args.answer_language if answer_language is None else answer_language
        if edition not in LANGUAGES or edition not in self.profiles or response_language not in LANGUAGES:
            return 400,dict(status='error',error_code='invalid_language',message='Nieobsługiwany język lub profil.')
        if not isinstance(question,str) or not 1<=len(question.strip())<=2000:
            return 400,dict(status='error',error_code='invalid_question',message='Wpisz pytanie o długości od 1 do 2000 znaków.')
        question=question.strip()
        if not self.active.acquire(blocking=False):
            return 503,dict(status='error',error_code='busy',message='Trwa przetwarzanie innego pytania. Spróbuj za chwilę.')
        try:
            if not self.limits.reserve(ident):
                return 429,dict(status='error',error_code='request_limit',message='Osiągnięto limit zapytań demo. Spróbuj później.')
            destination=self.output/('http_'+ident)
            profile_path,profile=self.profiles[edition]
            options=['--output-dir',str(destination),'--profile',str(profile_path),
                '--answer-language',response_language,
                '--model',self.args.model,'--deadline',str(self.args.deadline),'--quiet',
                '--embedding-image',self.args.embedding_image]
            if self.args.native_retrieval: options.append('--native-retrieval')
            if self.args.key_file: options+=['--key-file',str(self.args.key_file)]
            config=live.parser().parse_args([*options,'--',question])
            manifest=self.executor(config,root=self.root)
            if manifest['status']=='timed_out':
                return 504,dict(status='error',error_code='deadline_exceeded',message=live.TIMEOUT_MESSAGE)
            if manifest['status']!='completed':
                return 502,dict(status='error',error_code='pipeline_failed',message=live.ERROR_MESSAGE)
            value=json.loads((destination/'answer.json').read_bytes())
            if value.get('index_sha256',profile['index_sha256'])!=profile['index_sha256']:
                raise ValueError('Returned index differs from selected profile')
            return 200,safe_result(value,question,edition,response_language)
        except Exception:
            return 500,dict(status='error',error_code='internal_error',message=live.ERROR_MESSAGE)
        finally:
            self.active.release()

    def record(self,value):
        value={'at':datetime.now(timezone.utc).isoformat(),**value}
        text=json.dumps(value,ensure_ascii=False)
        with self.log_lock:
            print(text,flush=True)
            try:
                with (self.output/'http_requests.jsonl').open('a',encoding='utf-8') as log:
                    log.write(text+'\n')
            except OSError:
                print(json.dumps({'error_code':'request_log_write_failed','request_id':value.get('request_id')}),flush=True)


class Server(ThreadingHTTPServer):
    daemon_threads=False
    allow_reuse_address=True
    def __init__(self,address,app):
        self.app=app
        super().__init__(address,Handler)
        app.origins.update({f'http://127.0.0.1:{self.server_port}',f'http://localhost:{self.server_port}'})


class Handler(BaseHTTPRequestHandler):
    server_version='Wiednik';sys_version=''
    def setup(self):
        super().setup();self.connection.settimeout(10)
    def log_message(self,*args): pass
    def send(self,status,value,content_type='application/json; charset=utf-8',nonce=None,ident=None):
        body=value if isinstance(value,bytes) else json.dumps(value,ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header('Content-Type',content_type);self.send_header('Content-Length',str(len(body)))
        self.send_header('Cache-Control','no-store');self.send_header('X-Content-Type-Options','nosniff')
        self.send_header('Referrer-Policy','no-referrer')
        self.send_header('Content-Security-Policy',"default-src 'self'; script-src 'nonce-"+(nonce or secrets.token_urlsafe(16))+"'; style-src 'unsafe-inline'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")
        if ident:self.send_header('X-Request-ID',ident)
        if status in (429,503):self.send_header('Retry-After','15')
        self.end_headers();self.wfile.write(body)
    def allowed(self):
        return self.headers.get('Host') in {urlsplit(x).netloc for x in self.server.app.origins}
    def do_GET(self):
        if not self.allowed():return self.send(403,{'error_code':'host_not_allowed'})
        app=self.server.app;path=urlsplit(self.path).path
        if path=='/health':return self.send(200,dict(status='ready',service='wiednik',upstream_api_checked=False))
        if path=='/version':return self.send(200,dict(version=VERSION,revision=app.args.revision,
            model=app.args.model,index_sha256=app.profile['index_sha256'],
            document_language=app.edition,answer_language=app.args.answer_language,
            indexes={edition:profile['index_sha256'] for edition,(_,profile) in app.profiles.items()}))
        if path=='/':
            nonce=secrets.token_urlsafe(24)
            return self.send(200,app.html.replace('{{NONCE}}',nonce).encode(),'text/html; charset=utf-8',nonce)
        return self.send(404,dict(error_code='not_found'))
    def do_POST(self):
        ident=uuid.uuid4().hex;started=time.monotonic();status=500;body={}
        try:
            if not self.allowed():
                status,body=403,dict(error_code='host_not_allowed')
            elif self.headers.get('Origin') and self.headers['Origin'] not in self.server.app.origins:
                status,body=403,dict(error_code='origin_not_allowed')
            elif self.path!='/api/ask':
                status,body=404,dict(error_code='not_found')
            elif (self.headers.get_content_type()!='application/json'
                    or self.headers.get('Transfer-Encoding')):
                status,body=415,dict(error_code='json_required',message='Wymagane żądanie JSON.')
            else:
                length=int(self.headers.get('Content-Length','0'))
                if not 1<=length<=8192:raise ValueError('Invalid request size')
                raw=self.rfile.read(length)
                if len(raw)!=length:raise ValueError('Incomplete request')
                payload=json.loads(raw)
                if (not isinstance(payload,dict) or 'question' not in payload
                        or set(payload)-{'question','document_language','answer_language'}
                        or any(payload.get(k) is None for k in ('document_language','answer_language') if k in payload)):
                    raise ValueError('Invalid JSON fields')
                status,body=self.server.app.ask(ident=ident,**payload)
        except (ValueError,UnicodeError):
            status,body=400,dict(status='error',error_code='invalid_request',message='Niepoprawne żądanie.')
        except TimeoutError:
            status,body=408,dict(status='error',error_code='request_read_timeout',message='Przekroczono czas przesyłania pytania.')
        except Exception:
            status,body=500,dict(status='error',error_code='internal_error',message=live.ERROR_MESSAGE)
        elapsed=round(time.monotonic()-started,3)
        body.update(request_id=ident,elapsed_seconds=elapsed)
        # Log status/time/error code only: no key, Authorization header, question, or raw upstream error.
        self.server.app.record(dict(request_id=ident,http_status=status,elapsed_seconds=elapsed,
            error_code=body.get('error_code'),answerable=body.get('answerable')))
        try:self.send(status,body,ident=ident)
        except (BrokenPipeError,ConnectionResetError):pass


def parser():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--host',default='127.0.0.1');p.add_argument('--port',type=int,default=8766)
    p.add_argument('--origin',action='append',help='Exact allowed external origin, e.g. https://demo.example.com')
    p.add_argument('--revision',default='uncommitted-http-preview')
    p.add_argument('--profile',type=Path,default=Path('config/demo/wiednik_pl/eca_2023_28.json'))
    p.add_argument('--additional-profile',type=Path,action='append',default=[])
    p.add_argument('--answer-language',choices=LANGUAGES,default='pl')
    p.add_argument('--output-dir',type=Path,default=Path('data/evaluations/wiednik_pl/http_demo'))
    p.add_argument('--key-file',type=Path)
    p.add_argument('--model',choices=live.MODELS,default=live.MODEL)
    p.add_argument('--deadline',type=int,default=45)
    p.add_argument('--per-minute',type=int,default=6);p.add_argument('--per-day',type=int,default=60)
    p.add_argument('--native-retrieval',action='store_true')
    p.add_argument('--embedding-image',default='home-rag-embedding:0.1.0')
    return p


def main():
    args=parser().parse_args()
    if not 1<=args.port<=65535 or not 1<=args.deadline<=90 or min(args.per_minute,args.per_day)<1:
        raise ValueError('Invalid port, deadline or limits')
    for origin in args.origin or []:
        parsed=urlsplit(origin)
        if (parsed.scheme not in ('http','https') or not parsed.netloc or parsed.path
                or parsed.query or parsed.fragment or parsed.username):raise ValueError('Invalid origin')
    app=App(Path(__file__).resolve().parents[1],args);app.preflight()
    server=Server((args.host,args.port),app)
    def stop(signum,frame): raise KeyboardInterrupt
    signal.signal(signal.SIGTERM,stop)
    print(f'Wiednik {VERSION} listening on {args.host}:{args.port}; deadline={args.deadline}s',flush=True)
    try:server.serve_forever()
    except KeyboardInterrupt:pass
    finally:server.server_close()


if __name__=='__main__':
    try:main()
    except (OSError,ValueError,KeyError,TypeError) as error:raise SystemExit(str(error))

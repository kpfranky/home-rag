from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch
import urllib.error
import urllib.request
import uuid

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import ask_wiednik_openai as live
import serve_wiednik as http
import smoke_wiednik_http as smoke

ROOT=Path(__file__).resolve().parents[1]
TITLE='Sprawozdanie specjalne 28/2023 „Zamówienia publiczne w UE”'


def answer(question,page=21,answerable=True):
    text='23,5% do 41,8%, wzrost 18,3 p.p.; Finlandii, Malcie i Szwecji. '+TITLE
    return dict(schema_name='wiednik-public-answer',query=question,answerable=answerable,
        status='answered' if answerable else 'insufficient_evidence',
        rendered_answer=text if answerable else 'Brak odpowiedzi w dostarczonych źródłach.',
        sources=[dict(source_id='S1',title=TITLE,publisher='Europejski Trybunał Obrachunkowy',
            pdf_pages=[page],quotes=['Cytat kontrolny'])] if answerable else [],
        calculation={'difference_pp':'18.3'} if answerable else None,
        pipeline_path='/private/fixture',secret='sk-fixture-not-for-client')


class HTTPTests(unittest.TestCase):
    def app(self,executor=None,**changes):
        temp=tempfile.TemporaryDirectory();self.addCleanup(temp.cleanup)
        root=Path(temp.name).resolve();(root/'web').mkdir()
        (root/'web/wiednik.html').write_text((ROOT/'web/wiednik.html').read_text())
        profile=dict(schema_name='wiednik-document-profile',index_sha256='fixture',index_dir='index')
        (root/'profile.json').write_text(json.dumps(profile))
        args=http.parser().parse_args(['--profile','profile.json','--output-dir','results'])
        for key,value in changes.items():setattr(args,key,value)
        if executor is None:
            def executor(config,root):
                destination=Path(config.output_dir);destination.mkdir()
                is_missing='2025' in config.question
                page=22 if 'państwach' in config.question else 21
                (destination/'answer.json').write_text(json.dumps(answer(config.question,page,not is_missing)))
                return {'status':'completed'}
        app=http.App(root,args,executor=executor)
        app.record=Mock()
        return app

    def server(self,app):
        server=http.Server(('127.0.0.1',0),app)
        thread=threading.Thread(target=lambda:server.serve_forever(poll_interval=.01),daemon=True)
        thread.start()
        def close():server.shutdown();server.server_close();thread.join(timeout=2)
        self.addCleanup(close)
        return 'http://127.0.0.1:'+str(server.server_port)

    def post(self,base,data=None,headers=None,path='/api/ask'):
        request=urllib.request.Request(base+path,data=json.dumps(data or {'question':'Pytanie?'}).encode(),
            headers=headers or {'Content-Type':'application/json'},method='POST')
        try:
            with urllib.request.urlopen(request,timeout=3) as response:return response.status,json.load(response),response.headers
        except urllib.error.HTTPError as error:return error.code,json.load(error),error.headers

    def test_http_success_has_title_page_quote_and_no_private_fields(self):
        base=self.server(self.app());status,data,headers=self.post(base)
        self.assertEqual(status,200)
        self.assertEqual(data['sources'][0]['title'],TITLE)
        self.assertEqual(data['sources'][0]['pdf_pages'],[21])
        self.assertTrue(data['sources'][0]['quotes'])
        self.assertEqual(data['request_id'],headers['X-Request-ID'])
        self.assertNotIn('sk-fixture',json.dumps(data))
        self.assertNotIn('/private',json.dumps(data))

    def test_http_refusal_is_200_not_an_upstream_failure(self):
        base=self.server(self.app());status,data,_=self.post(base,{'question':'Dane z 2025 roku?'})
        self.assertEqual(status,200);self.assertFalse(data['answerable']);self.assertEqual(data['sources'],[])

    def test_real_http_contract_for_three_acceptance_questions(self):
        base=self.server(self.app())
        for case in smoke.CASES:
            status,data,_=self.post(base,{'question':case[1]})
            self.assertTrue(smoke.check(case,status,data),case[0])

    def test_pipeline_timeout_maps_to_504_with_controlled_message(self):
        app=self.app(lambda *a,**k:{'status':'timed_out'})
        status,data,_=self.post(self.server(app))
        self.assertEqual(status,504)
        self.assertEqual(data['message'],live.TIMEOUT_MESSAGE)
        self.assertTrue(smoke.check(smoke.CASES[0],status,data,expect_timeout=True))

    def test_upstream_failure_is_not_source_abstention(self):
        status,data,_=self.post(self.server(self.app(lambda *a,**k:{'status':'failed'})))
        self.assertEqual(status,502)
        self.assertEqual(data['error_code'],'pipeline_failed')
        self.assertNotIn('answerable',data)

    def test_unhandled_error_does_not_expose_secret_or_exception(self):
        def fail(*a,**k):raise RuntimeError('sk-fixture-private')
        status,data,_=self.post(self.server(self.app(fail)))
        self.assertEqual(status,500);self.assertNotIn('sk-fixture',json.dumps(data))

    def test_second_concurrent_request_is_rejected_before_executor(self):
        executor=Mock();app=self.app(executor)
        app.active.acquire()
        try:status,data,headers=self.post(self.server(app))
        finally:app.active.release()
        self.assertEqual(status,503);executor.assert_not_called()
        self.assertIn('Retry-After',headers)

    def test_minute_limit_blocks_before_model_call(self):
        app=self.app(per_minute=1);base=self.server(app)
        self.assertEqual(self.post(base)[0],200)
        status,data,_=self.post(base)
        self.assertEqual(status,429);self.assertEqual(data['error_code'],'request_limit')

    def test_daily_limit_persists_after_reopening_database(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'limits.sqlite3'
            first=http.Limits(path,100,1)
            self.assertTrue(first.reserve('one',1795600000))
            second=http.Limits(path,100,1)
            self.assertFalse(second.reserve('two',1795600120))

    def test_unknown_json_fields_cannot_override_model_or_key_file(self):
        executor=Mock();app=self.app(executor)
        status,_,_=self.post(self.server(app),{'question':'Q','model':'other','key_file':'/private'})
        self.assertEqual(status,400);executor.assert_not_called()

    def test_bad_origin_is_rejected_before_executor(self):
        executor=Mock();app=self.app(executor)
        status,_,_=self.post(self.server(app),headers={'Content-Type':'application/json','Origin':'https://evil.invalid'})
        self.assertEqual(status,403);executor.assert_not_called()

    def test_form_content_type_rejected(self):
        status,_,_=self.post(self.server(self.app()),headers={'Content-Type':'application/x-www-form-urlencoded'})
        self.assertEqual(status,415)

    def test_empty_and_overlong_questions_rejected(self):
        app=self.app(Mock())
        for question in (' ', 'a'*2001):
            self.assertEqual(app.ask(question,uuid.uuid4().hex)[0],400)
        app.executor.assert_not_called()

    def test_request_can_select_answer_language_but_cannot_enable_an_index(self):
        def executor(config,root):
            self.assertEqual(config.answer_language,'en')
            self.assertEqual(config.profile,Path('profile.json'))
            out=config.output_dir
            out.mkdir()
            value=answer(config.question)
            value.update(answer_language='en',document_language='pl')
            (out/'answer.json').write_text(json.dumps(value))
            return {'status':'completed'}
        base=self.server(self.app(executor))
        status,result,_=self.post(base,{'question':'Q','document_language':'pl','answer_language':'en'})
        self.assertEqual((status,result['answer_language'],result['sources'][0]['quote_language']),
                         (200,'en','pl'))
        for field in ({'document_language':'en'},{'answer_language':'de'},{'answer_language':None}):
            status,_,_=self.post(base,{'question':'Q',**field})
            self.assertEqual(status,400)

    def test_health_version_and_frontend_do_not_call_model(self):
        executor=Mock();app=self.app(executor);base=self.server(app)
        for path in ('/health','/version','/'):
            with urllib.request.urlopen(base+path,timeout=3) as response:
                raw=response.read().decode()
                self.assertEqual(response.status,200)
                self.assertNotIn('sk-fixture',raw)
                if path=='/':
                    self.assertNotIn('{{NONCE}}',raw)
                    self.assertIn('Content-Security-Policy',response.headers)
        executor.assert_not_called()

    def test_private_paths_are_not_served(self):
        base=self.server(self.app())
        with self.assertRaises(urllib.error.HTTPError) as caught:
            urllib.request.urlopen(base+'/results/http_limits.sqlite3',timeout=3)
        self.assertEqual(caught.exception.code,404)

    def test_logs_contain_status_time_and_request_id_without_question(self):
        app=self.app();base=self.server(app)
        status,data,_=self.post(base,{'question':'Sensitive fixture question'})
        entry=app.record.call_args.args[0]
        self.assertEqual(entry['http_status'],200)
        self.assertEqual(entry['request_id'],data['request_id'])
        self.assertIn('elapsed_seconds',entry)
        self.assertNotIn('Sensitive fixture',json.dumps(entry))

    def test_native_retrieval_needs_no_docker_command(self):
        root=Path('/fixture')
        command=live.retrieval_command(root,root/'index',root/'out','Q','image','owned',native=True)
        self.assertEqual(command[0],sys.executable)
        self.assertNotIn('docker',command)
        self.assertEqual(command[-1],'/fixture/out/search.json')

    def test_native_and_resident_are_mutually_exclusive(self):
        args=live.parser().parse_args(['Q','--native-retrieval','--retriever-container','resident'])
        with self.assertRaisesRegex(ValueError,'OR'):live.run(args)

    def test_missing_title_cannot_pass_public_smoke(self):
        data=answer(smoke.CASES[0][1]);data['request_id']='fixture';data['sources'][0]['title']=''
        self.assertFalse(smoke.check(smoke.CASES[0],200,data))

    def test_private_extra_fields_in_citation_and_calculation_are_not_exposed(self):
        value=answer('Q');value['sources'][0]['private']='sk-fixture-private'
        value['calculation']['private_path']='/private/file'
        public=http.safe_result(value,'Q')
        self.assertNotIn('sk-fixture',json.dumps(public))
        self.assertNotIn('/private',json.dumps(public))

    def test_index_mismatch_stops_startup_before_key_read(self):
        app=self.app();index=app.root/'index';index.mkdir()
        (index/'embeddings.jsonl').write_bytes(b'not pinned')
        with patch.object(http,'read_key',side_effect=AssertionError('Unexpected key read')):
            with self.assertRaisesRegex(ValueError,'checksum'):app.preflight()

    def test_ui_inserts_response_as_text_not_html(self):
        html=(ROOT/'web/wiednik.html').read_text()
        self.assertIn('answer.textContent=data.rendered_answer',html)
        self.assertNotIn('innerHTML',html)


if __name__=='__main__':unittest.main()

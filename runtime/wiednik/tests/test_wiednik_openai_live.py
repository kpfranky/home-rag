import copy
from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import ask_wiednik_openai as live
import evaluate_wiednik_openai as evaluation
from compare_wiednik_openai import one
from openai_evidence_client import MODELS
from test_wiednik_openai import fixture, response
from wiednik_public_presentation import public_answer


class LiveWiednikTests(unittest.TestCase):
    def public(self, tmp, query=None, selection=None):
        profile,item=fixture()
        if query: item['query']=query
        if 'case' in item: del item['case']
        destination=Path(tmp)/'pipeline'
        result=one(item,MODELS[0],profile,destination,'sk-fixture',60,
            lambda *args:(response(selection),dict(api_wall_seconds=1,request_id='fixture')))
        self.assertIsNone(result['checks'])
        raw=(destination/'answer.json').read_bytes()
        assessment=(destination/'assessment.json').read_bytes()
        return public_answer(raw,assessment,profile),raw,assessment,profile

    def test_calculation_keeps_title_page_quote_and_decimal(self):
        with tempfile.TemporaryDirectory() as tmp:
            result,_,_,_=self.public(tmp)
            self.assertIn('18,3 p.p.',result['rendered_answer'])
            self.assertIn('s. 21 PDF, pkt 36',result['rendered_answer'])
            self.assertEqual(result['calculation']['difference_pp'],'18.3')
            self.assertTrue(result['sources'][0]['title'])

    def test_generic_citation_shows_title_without_chunk_id_or_duplicate_quote(self):
        with tempfile.TemporaryDirectory() as tmp:
            result,_,_,profile=self.public(tmp,'Co podaje raport?')
            rendered=result['rendered_answer']
            self.assertIn(profile['title'],rendered)
            self.assertIn('s. 21 PDF',rendered)
            quote=result['sources'][0]['quotes'][0]
            self.assertEqual(rendered.count(quote),1)
            self.assertNotIn('chunk:',rendered)
            self.assertNotIn('Cytaty uzasadniające:',rendered)

    def test_sources_are_unchanged_and_display_quotes_are_literal(self):
        with tempfile.TemporaryDirectory() as tmp:
            result,raw,assessment,profile=self.public(tmp,'Co podaje raport?')
            saved=json.loads(raw)
            before=copy.deepcopy(saved)
            public_answer(raw,assessment,profile)
            self.assertEqual(saved,before)
            for s in result['sources']:
                original=next(x for x in saved['sources'] if x['source_id']==s['source_id'])
                for quote in s['quotes']: self.assertIn(quote,original['chunk']['text'])

    def test_source_based_refusal_has_no_citations(self):
        with tempfile.TemporaryDirectory() as tmp:
            # Truthy dict with two empty lists; this is an actual source-based abstention.
            result,_,_,_=self.public(tmp,selection={'direct_ids':[],'context_ids':[]})
            self.assertFalse(result['answerable'])
            self.assertEqual(result['sources'],[])
            self.assertEqual(result['rendered_answer'],'Brak odpowiedzi w dostarczonych źródłach.')

    def test_changed_document_profile_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            result,raw,assessment,profile=self.public(tmp)
            profile['source_sha256']='wrong'
            with self.assertRaises(ValueError): public_answer(raw,assessment,profile)

    def test_visible_values_cannot_be_hidden_by_presentation(self):
        with tempfile.TemporaryDirectory() as tmp:
            result,raw,_,_=self.public(tmp)
            _,item=fixture()
            checks=evaluation.public_checks(item['case'],result,json.loads(raw),json.loads(item['search']))
            self.assertTrue(checks['signals_ok'])
            result['rendered_answer']='Brak wartości'
            checks=evaluation.public_checks(item['case'],result,json.loads(raw),json.loads(item['search']))
            self.assertFalse(checks['signals_ok'])
            self.assertTrue(checks['missing_visible_answer_patterns'])

    def test_retrieval_is_offline_readonly_and_secret_not_mounted(self):
        root=Path('/fixture/project')
        output=root/'data/run'
        command=live.retrieval_command(root,root/'index',output,'question','image:tag','wiednik-query-fixture')
        self.assertIn('none',command)
        self.assertIn(str(root)+':/work:ro',command)
        self.assertIn(str(output)+':/work/data/run',command)
        self.assertNotIn('OPENAI_API_KEY',' '.join(command))
        self.assertNotIn('.config/wiednik',' '.join(command))
        self.assertEqual(command[command.index('--name')+1],'wiednik-query-fixture')

    def test_resident_does_not_create_or_replace_container(self):
        root=Path('/fixture/project')
        command=live.retrieval_command(root,root/'index',root/'run','q','image','owned','resident')
        self.assertEqual(command[:3],['docker','exec','resident'])
        self.assertNotIn('run',command)

    def supervisor_fixture(self,root,worker_code):
        scripts=root/'scripts';scripts.mkdir()
        (scripts/'ask_wiednik_openai.py').write_text(worker_code,encoding='utf-8')
        (root/'profile.json').write_text('{}')
        return live.parser().parse_args(['Pytanie?','--profile','profile.json',
            '--output-dir','out','--deadline','1'])

    def test_real_supervisor_deadline_kills_worker_and_returns_controlled_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp).resolve()
            args=self.supervisor_fixture(root,'import time\ntime.sleep(10)\n')
            started=time.monotonic()
            with patch.object(live.subprocess,'run',return_value=subprocess.CompletedProcess([],0)), \
                    redirect_stdout(io.StringIO()):
                result=live.run(args,root=root)
            self.assertEqual(result['status'],'timed_out')
            self.assertEqual(result['error_code'],'deadline_exceeded')
            self.assertLess(time.monotonic()-started,5)
            self.assertFalse((root/'out/answer.json').exists())
            self.assertEqual(json.loads((root/'out/run.json').read_bytes())['message'],live.TIMEOUT_MESSAGE)

    def test_worker_failure_is_not_an_evidence_refusal(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp).resolve()
            args=self.supervisor_fixture(root,'raise SystemExit(1)\n')
            with patch.object(live.subprocess,'run',return_value=subprocess.CompletedProcess([],0)), \
                    redirect_stdout(io.StringIO()):
                result=live.run(args,root=root)
            self.assertEqual(result['status'],'failed')
            self.assertNotIn('Brak odpowiedzi',result['message'])
            self.assertFalse((root/'out/answer.json').exists())

    def test_successful_worker_output_and_timing_recorded(self):
        code=('import json,sys\nfrom pathlib import Path\n'
              'job=json.loads(Path(sys.argv[-1]).read_bytes())\n'
              'out=Path(job["output"])\n'
              'value={"schema_name":"wiednik-public-answer","status":"insufficient_evidence",'
              '"query":job["question"],"index_sha256":"fixture","rendered_answer":"Brak odpowiedzi"}\n'
              '(out/"answer.json").write_text(json.dumps(value))\n')
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp).resolve();args=self.supervisor_fixture(root,code)
            with redirect_stdout(io.StringIO()): result=live.run(args,root=root)
            self.assertEqual(result['status'],'completed')
            self.assertGreater(result['elapsed_seconds'],0)

    def test_preexisting_output_never_overwritten(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp).resolve();args=self.supervisor_fixture(root,'pass\n')
            (root/'out').mkdir()
            with self.assertRaises(FileExistsError): live.run(args,root=root)

    def test_output_escape_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp).resolve();args=self.supervisor_fixture(root,'pass\n')
            args.output_dir=Path('../outside')
            with self.assertRaises(ValueError): live.run(args,root=root)

    def test_replay_requires_no_question(self):
        args=live.parser().parse_args(['Pytanie?','--saved-run','saved'])
        with self.assertRaisesRegex(ValueError,'OR'): live.run(args)

    def test_evaluation_requires_explicit_live_or_replay(self):
        with redirect_stdout(io.StringIO()),patch('sys.stderr',io.StringIO()):
            with self.assertRaises(SystemExit): evaluation.parser().parse_args([])

    def test_worker_replay_validates_sources_and_needs_no_key_or_docker(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp).resolve()
            profile,item=fixture();del item['case']
            index=root/'index';index.mkdir();(index/'embeddings.jsonl').write_bytes(b'fixture')
            live.write(index/'embedding_report.json',{})
            profile['index_dir']='index';profile['index_sha256']=live.sha(index/'embeddings.jsonl')
            live.write(root/'profile.json',profile)
            one(item,MODELS[0],profile,root/'saved','sk-fixture',60,
                lambda *args:(response(),dict(api_wall_seconds=1,request_id='fixture')))
            (root/'out').mkdir()
            live.write(root/'job.json',dict(output='out',profile='profile.json',saved_run='saved',question=None))
            loaded=(item['query'],item['sources'],item['search_hash'],{'output_sha256':profile['index_sha256']})
            with patch.object(live,'__file__',str(root/'scripts/ask_wiednik_openai.py')), \
                    patch.object(live,'load_sources',return_value=loaded), \
                    patch.object(live,'read_key',side_effect=AssertionError('Unexpected credential read')), \
                    patch.object(live.subprocess,'run',side_effect=AssertionError('Unexpected Docker call')):
                live.worker(root/'job.json')
            value=json.loads((root/'out/answer.json').read_bytes())
            self.assertIn('18,3 p.p.',value['rendered_answer'])
            self.assertEqual(value['pipeline_path'],'saved')

    def test_overlong_or_empty_question_rejected_before_output(self):
        for question in (' ','a'*2001):
            args=live.parser().parse_args([question])
            with self.assertRaises(ValueError): live.run(args)


if __name__=='__main__': unittest.main()

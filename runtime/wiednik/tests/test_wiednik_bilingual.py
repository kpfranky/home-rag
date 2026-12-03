"""Offline selector and presentation checks for the two ETO editions."""
from contextlib import redirect_stdout
import hashlib
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'scripts'))
import ask_wiednik_openai as live
import compare_wiednik_openai as comparison
import serve_wiednik as http
from answer_question import evidence_catalog

ROOT = Path(__file__).resolve().parents[1]
CHANGE = {
    'pl': ('36 W latach 2011–2021 odsetek postępowań o udzielenie zamówienia, w których '
           'złożono tylko jedną ofertę, wzrósł znacząco na jednolitym rynku UE – z poziomu '
           '23,5% (w 2011 r.) do 41,8% (w 2021 r.).'),
    'en': ('36 Over the 2011-2021 period, the single bidding rate across the EU single market '
           'increased significantly from 23.5 % (2011) to 41.8 % (2021) of all procedures. '
           'At the same time, the number of bidders per procedure almost halved, decreasing '
           'from an average of 5.7 bidders to 3.2 bidders per procedure (see Figure 5).'),
}
GEO = ('37 We also observed significant differences between member states: '
       'the single bidding trend increased most in Austria, Denmark, Greece, the Netherlands and Slovenia. '
       'The only member states in which single bidding decreased were Croatia, following its accession '
       'to the EU and entry into the single market, Malta and Slovakia. '
       'Similarly, the data shows significant differences in the overall level of single bidding. '
       'At the end of 2021, the share of single bids lay below 20 % of all procedures in just three member states '
       '(Finland, Malta and Sweden), whereas the levels in Cyprus, Poland, and Slovenia exceeded 50 %.')
DEF = ('The share of single bidding procedures almost doubled in the past 10 years '
       '35 Single bidding means that only one company shows interest and submits a bid for '
       'a given public procurement. In such situations, as there is no competition, the contracting '
       'authority either accepts the only bid received or discontinues the procedure.')
SYNTHETIC_DEF_CONTEXT = 'Annex context follows the definition in this fixture.'
MISS_DEADLINE = 'Target implementation date: end of 2025'  # Literal ETO text, PDF p. 49.


def profile_for(edition):
    return json.loads((ROOT/f'config/demo/wiednik_{edition}/eca_2023_28.json').read_bytes())


def source_for(edition, text, page, sid='S1'):
    profile = profile_for(edition)
    return dict(source_id=sid, chunk_id=sid+'-fixture', chunk=dict(
        chunk_id=sid+'-fixture', chunk_type='text', text=text, language=edition,
        source_id=profile['document_id'], document_id=profile['document_id'],
        source_sha256=profile['source_sha256'], page_numbers=[page],
        provenance=[{'page_number':page}], quality={'content_status':'native_pdf_text'}))


def case_question(edition, ident):
    suite = json.loads((ROOT/f'config/evaluation/wiednik_{edition}_eca_2023_28_v1.json').read_bytes())
    return next(row['question'] for row in suite['cases'] if row['id']==ident)


class BilingualTests(unittest.TestCase):
    def worker(self, edition, answer_language, question, sources, selected, incompatible=False):
        profile = profile_for(edition)
        report = {'model': {'model_id':profile.get('model_id'), 'revision':profile.get('model_revision')}}
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            index = root/profile['index_dir']
            index.mkdir(parents=True)
            index_file = index/'embeddings.jsonl'
            index_file.write_text(edition)
            profile['index_sha256'] = hashlib.sha256(index_file.read_bytes()).hexdigest()
            report['output_sha256'] = profile['index_sha256']
            live.write(index/'embedding_report.json', report)
            live.write(root/'profile.json',profile)
            (root/'out').mkdir()
            live.write(root/'job.json',dict(question=question,output='out',profile='profile.json',
                model=live.MODEL,answer_language=answer_language,image='fixture',container_name='fixture',
                native=True,deadline=30))

            def retrieval(command, **kwargs):
                self.assertIn(str(index_file), command)
                self.assertIn(question, command)
                self.assertNotIn(str(root/profile_for('pl' if edition=='en' else 'en')['index_dir']), command)
                live.write(root/'out/search.json', {'query':question})
                return subprocess.CompletedProcess(command,0)

            def selector(key, request, timeout):
                self.assertEqual(key,'fixture')
                self.assertTrue(request['text']['format']['strict'])
                self.assertEqual(request['text']['format']['schema']['required'],['direct_ids','context_ids'])
                self.assertNotIn('expected_answer', json.dumps(request))
                if edition != 'pl' or answer_language != 'pl':
                    self.assertIn(f'edition language is {edition}',request['input'][0]['content'])
                selection = dict(direct_ids=selected,context_ids=[])
                return dict(status='completed',model=live.MODEL,output=[
                    dict(type='message',role='assistant',status='completed',content=[
                        dict(type='output_text',text=json.dumps(selection))])]), {'api_wall_seconds':0}

            with patch.object(live,'__file__',str(root/'scripts/ask_wiednik_openai.py')), \
                 patch.object(live,'read_key',return_value='fixture'), \
                 patch.object(live,'load_sources',return_value=(question,sources,'search',report)), \
                 patch.object(live.subprocess,'run',side_effect=retrieval), \
                 patch.object(comparison,'request_selection',side_effect=selector) as api:
                if incompatible:
                    with self.assertRaisesRegex(ValueError,'document identity'):
                        live.worker(root/'job.json')
                    api.assert_not_called()
                    return
                live.worker(root/'job.json')
                api.assert_called_once()
            answer = json.loads((root/'out/answer.json').read_bytes())
            self.assertEqual((answer['document_language'],answer['answer_language']),(edition,answer_language))
            for citation in answer['sources']:
                self.assertEqual(citation['quote_language'],edition)
                self.assertEqual(citation['title'],profile['title'])
                for quote in citation['quotes']:
                    self.assertIn(quote, sources[0]['chunk']['text'])
            return answer

    def test_percentage_change_in_all_four_modes_and_either_question_language(self):
        for edition, page in (('pl',21),('en',18)):
            source = source_for(edition,CHANGE[edition],page)
            for answer_language in ('pl','en'):
                for query_language in ('pl','en'):
                    with self.subTest(edition=edition,answer=answer_language,query=query_language):
                        result = self.worker(edition,answer_language,case_question(query_language,'CHG01'),
                                             [source],['S1:E1'])
                        self.assertEqual(result['calculation']['difference_pp'],'18.3')
                        self.assertEqual(result['sources'][0]['pdf_pages'],[page])
                        self.assertIn('18,3 p.p.' if answer_language=='pl' else '18.3 percentage points',
                                      result['rendered_answer'])

    def test_english_paraphrases_still_compute(self):
        source=source_for('en',CHANGE['en'],18)
        for ident in ('PAR01','PAR02'):
            result=self.worker('en','en',case_question('en',ident),[source],['S1:E1'])
            self.assertEqual(result['calculation']['difference_pp'],'18.3')

    def test_english_average_and_definition_use_literal_evidence(self):
        result=self.worker('en','pl',case_question('en','AVG01'),
                           [source_for('en',CHANGE['en'],18)],['S1:E1'])
        self.assertIn('spadła z 5,7 do 3,2',result['rendered_answer'])
        self.assertIsNone(result['calculation'])
        source=source_for('en',DEF,18)
        self.assertGreater(len(evidence_catalog(source)),1)
        result=self.worker('en','en',case_question('en','DEF01'),[source],['S1:E1'])
        self.assertIn('accept it or end the procedure',result['rendered_answer'])
        self.assertTrue(any('discontinues the procedure' in q for q in result['sources'][0]['quotes']))
        self.assertNotIn(SYNTHETIC_DEF_CONTEXT,result['rendered_answer'])
        self.assertTrue(all(q in DEF for citation in result['sources'] for q in citation['quotes']))

    def test_english_geography_preserves_threshold_and_croatia_qualification(self):
        source=source_for('en',GEO,19)
        low=self.worker('en','pl',case_question('en','GEO01'),[source],['S1:E3'])
        self.assertIn('poniżej 20% w Finlandii, na Malcie i w Szwecji',low['rendered_answer'])
        decline=self.worker('en','en',case_question('en','GEO02'),[source],['S1:E2'])
        self.assertIn('Croatia after its EU accession and entry into the single market',decline['rendered_answer'])
        self.assertEqual(decline['sources'][0]['pdf_pages'],[19])

    def test_missing_year_and_out_of_scope_refusals(self):
        for language in ('pl','en'):
            for ident, text, page, selected in (
                    ('MISS01',MISS_DEADLINE,49,['S1:E1']),
                    ('OOS01',CHANGE['en'],18,[])):
                with self.subTest(language=language,case=ident):
                    result=self.worker('en',language,case_question('en',ident),
                                       [source_for('en',text,page)],selected)
                    self.assertEqual(result['status'],'insufficient_evidence')
                    self.assertEqual(result['sources'],[])
                    self.assertIsNone(result['calculation'])
                    self.assertIn('Brak odpowiedzi' if language=='pl' else 'do not contain an answer',
                                  result['rendered_answer'])

    def test_foreign_context_is_rejected_before_provider(self):
        self.worker('en','en',case_question('en','CHG01'),[
            source_for('en',CHANGE['en'],18),
            source_for('pl',CHANGE['pl'],21,'S2'),
        ],['S1:E1'],incompatible=True)

    def test_synthetic_context_cannot_be_cited_as_eto(self):
        body = 'synthetic-definition-context'
        synthetic = dict(source_id='S2', chunk_id=body, chunk=dict(
            chunk_id=body, text=SYNTHETIC_DEF_CONTEXT, chunk_type='text', language='en',
            document_id=body, source_id=body,
            source_sha256=hashlib.sha256(SYNTHETIC_DEF_CONTEXT.encode()).hexdigest(),
            page_numbers=[], provenance=[], quality={'content_status':'synthetic'}))
        self.worker('en','en',case_question('en','DEF01'),[
            source_for('en',DEF,18),
            synthetic,
        ],['S2:E1'],incompatible=True)

    def test_http_routes_only_configured_profiles(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp).resolve()
            (root/'web').mkdir()
            (root/'web/wiednik.html').write_bytes((ROOT/'web/wiednik.html').read_bytes())
            for edition in ('pl','en'):
                live.write(root/f'{edition}.json',profile_for(edition))
            args=http.parser().parse_args(['--profile','pl.json','--additional-profile','en.json'])
            routed=[]
            def executor(config, root):
                routed.append((config.profile,config.answer_language))
                out=config.output_dir
                out.mkdir()
                live.write(out/'answer.json',dict(schema_name='wiednik-public-answer',
                    query=config.question,answerable=False,status='insufficient_evidence',
                    rendered_answer='Fixture',sources=[],document_language=config.profile.stem,
                    answer_language=config.answer_language))
                return {'status':'completed'}
            app=http.App(root,args,executor=executor)
            self.assertIn('value="en"',app.html)
            self.assertEqual(app.ask('Q','1',document_language='en',answer_language='pl')[0],200)
            self.assertEqual(app.ask('Q','2',answer_language='en')[0],200)
            self.assertEqual(app.ask('Q','3',document_language='../../file')[0],400)
            self.assertEqual(routed,[(Path('en.json'),'pl'),(Path('pl.json'),'en')])

import copy
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'scripts'))
import openai_evidence_client as client
import compare_wiednik_openai as comparison
from answer_question import evidence_catalog
from grounded_evidence import validate_selection

ROOT = Path(__file__).resolve().parents[1]


def response(selection=None, model=client.MODELS[0]):
    return dict(status='completed', model=model, id='resp_fixture', usage={'total_tokens': 100},
        output=[dict(type='message', role='assistant', status='completed',
            content=[dict(type='output_text', text=json.dumps(selection or
                dict(direct_ids=['S1:E1'], context_ids=[])))])])


def fixture():
    profile = json.loads((ROOT/'config/demo/wiednik_pl/eca_2023_28.json').read_bytes())
    case = json.loads((ROOT/'config/evaluation/wiednik_pl_eca_2023_28_v1.json').read_bytes())['cases'][0]
    text = ('36 W latach 2011–2021 odsetek postępowań o udzielenie zamówienia, w których '
        'złożono tylko jedną ofertę, wzrósł znacząco na jednolitym rynku UE – z poziomu 23,5% '
        '(w 2011 r.) do 41,8% (w 2021 r.).')
    sources = [dict(source_id='S1', chunk_id='fixture', chunk=dict(chunk_id='fixture',
        text=text, source_id=profile['document_id'], document_id=profile['document_id'],
        source_sha256=profile['source_sha256'], page_numbers=[21],
        provenance=[{'page_number': 21}], chunk_type='text',
        quality={'content_status': 'native_pdf_text'}))]
    catalog = [e for s in sources for e in evidence_catalog(s)]
    search = dict(query=case['question'], index_chunks=769, results=[dict(chunk=sources[0]['chunk'])])
    messages, metrics = comparison.prompt_metrics(case['question'], sources, catalog, 'compact')
    return profile, dict(case=case, query=case['question'], sources=sources, catalog=catalog,
        messages=messages, metrics=metrics, search_hash='fixture-hash',
        search=json.dumps(search).encode(), index=Path('unused'))


class OpenAIEvidenceTests(unittest.TestCase):
    def test_credentials_require_600_and_are_never_exported(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/'key.env'
            path.write_text('OPENAI_API_KEY=sk-fixture\n')
            path.chmod(0o644)
            with self.assertRaises(ValueError): client.read_key(path)
            path.chmod(0o600)
            with patch.dict(os.environ, {}, clear=True):
                self.assertEqual(client.read_key(path), 'sk-fixture')
                self.assertNotIn('OPENAI_API_KEY', os.environ)

    def test_symlink_credential_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/'link'
            path.symlink_to(Path(tmp)/'target')
            with self.assertRaises(ValueError): client.read_key(path)

    def test_malformed_credential_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/'key'
            path.write_text('OPENAI_API_KEY=sk-fixture\nEXTRA=value\n')
            path.chmod(0o600)
            with self.assertRaises(ValueError): client.read_key(path)

    def test_payload_retains_complete_compact_prompt_without_references(self):
        _, item = fixture()
        body = client.payload(client.MODELS[0], item['messages'], item['catalog'])
        self.assertEqual(body['input'], item['messages'])
        self.assertFalse(body['store'])
        self.assertNotIn('expected_answer', json.dumps(body))
        self.assertNotIn('uniqueItems', json.dumps(body))
        self.assertTrue(body['text']['format']['strict'])

    def test_model_specific_parameters(self):
        _, item = fixture()
        old = client.payload(client.MODELS[0], item['messages'], item['catalog'])
        new = client.payload(client.MODELS[1], item['messages'], item['catalog'])
        self.assertEqual(old['temperature'], 0)
        self.assertNotIn('reasoning', old)
        self.assertEqual(new['reasoning'], {'effort': 'none'})
        self.assertNotIn('temperature', new)

    def test_incomplete_response_rejected(self):
        value = response(); value['status'] = 'incomplete'
        with self.assertRaises(ValueError): client.parse_response(value, client.MODELS[0])

    def test_snapshot_mismatch_rejected(self):
        with self.assertRaises(ValueError): client.parse_response(response(), client.MODELS[1])

    def test_safety_refusal_is_error_not_evidence_abstention(self):
        value = response()
        value['output'][0]['content'] = [{'type':'refusal', 'refusal':'No'}]
        with self.assertRaises(ValueError): client.parse_response(value, client.MODELS[0])

    def test_unknown_and_duplicate_ids_rejected_locally(self):
        _, item = fixture()
        for selection in (dict(direct_ids=['S99:E1'], context_ids=[]),
                          dict(direct_ids=['S1:E1'], context_ids=['S1:E1'])):
            with self.assertRaises(ValueError):
                validate_selection(client.parse_response(response(selection), client.MODELS[0]), item['catalog'])

    def test_full_answer_replay_calculates_and_preserves_citation(self):
        profile, item = fixture()
        before = copy.deepcopy(item)
        with tempfile.TemporaryDirectory() as tmp:
            result = comparison.one(item, client.MODELS[0], profile, Path(tmp)/'case', 'sk-fixture',
                60, lambda *args: (response(), dict(api_wall_seconds=1.1, request_id='req_fixture')))
            self.assertTrue(result['checks']['signals_ok'])
            self.assertIn('18,3 p.p.', result['rendered_answer'])
            self.assertIn('s. 21 PDF, pkt 36', result['rendered_answer'])
            for path in Path(tmp).rglob('*'):
                if path.is_file(): self.assertNotIn('sk-fixture', path.read_text())
        self.assertEqual(item, before)

    def test_unsupported_2025_is_refused_after_same_native_policy(self):
        profile, item = fixture()
        suite = json.loads((ROOT/'config/evaluation/wiednik_pl_eca_2023_28_v1.json').read_bytes())
        item['case'] = next(c for c in suite['cases'] if c['id']=='MISS01')
        item['query'] = item['case']['question']
        search = json.loads(item['search']); search['query'] = item['query']
        item['search'] = json.dumps(search).encode()
        with tempfile.TemporaryDirectory() as tmp:
            result = comparison.one(item, client.MODELS[0], profile, Path(tmp)/'case', 'sk-fixture',
                60, lambda *args: (response(), dict(api_wall_seconds=1.1, request_id='req_fixture')))
            self.assertTrue(result['checks']['signals_ok'])
            self.assertEqual(result['evidence_selection']['direct_ids'], [])
            self.assertIn('Brak odpowiedzi', result['rendered_answer'])

    def test_redirects_are_not_followed(self):
        self.assertIsNone(client.NoRedirect().redirect_request(None, None, 302, '', {}, 'https://other.invalid'))

    def test_http_error_body_is_not_logged(self):
        import urllib.error
        opener = unittest.mock.Mock()
        opener.open.side_effect = urllib.error.HTTPError('https://api.openai.com', 401,
            'sk-fixture', {}, io.BytesIO(b'sk-fixture'))
        with patch('urllib.request.build_opener', return_value=opener):
            with self.assertRaisesRegex(RuntimeError, 'HTTP 401') as caught:
                client.request_selection('sk-fixture', {}, 5)
        self.assertNotIn('sk-fixture', str(caught.exception))
        self.assertEqual(opener.open.call_count, 1)

    def test_timeout_is_controlled_without_retry(self):
        opener = unittest.mock.Mock(); opener.open.side_effect = TimeoutError('sk-fixture')
        with patch('urllib.request.build_opener', return_value=opener):
            with self.assertRaisesRegex(RuntimeError, 'timed out') as caught:
                client.request_selection('sk-fixture', {}, 5)
        self.assertNotIn('sk-fixture', str(caught.exception))
        self.assertEqual(opener.open.call_count, 1)

    def test_inputs_mutation_detected(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp)/'input'; p.write_bytes(b'new')
            with self.assertRaises(ValueError): comparison.unchanged({p:b'old'})

    def test_default_plan_has_three_cases_and_requires_execute(self):
        args = comparison.parser().parse_args([])
        self.assertFalse(args.execute)
        self.assertFalse(args.all_cases)
        self.assertIsNone(args.case)

    def prepared_project(self, root):
        profile, item = fixture()
        suite = json.loads((ROOT/'config/evaluation/wiednik_pl_eca_2023_28_v1.json').read_bytes())
        args = comparison.parser().parse_args([])
        baseline = root/args.baseline
        comparison.write(root/args.suite, suite)
        comparison.write(root/args.profile, profile)
        index = root/profile['index_dir']/'embeddings.jsonl'
        index.parent.mkdir(parents=True)
        index.write_bytes(b'fixture index')
        profile['index_sha256'] = comparison.sha(index.read_bytes())
        comparison.write(root/args.profile, profile)
        comparison.write(index.with_name('embedding_report.json'), {})
        comparison.write(baseline/'evaluation.json', dict(status='completed',
            summary=dict(errors=0, signal_alerts=0, manual_review=9),
            cases=[{'id':c['id']} for c in suite['cases']],
            suite_sha256=comparison.sha((root/args.suite).read_bytes()),
            profile_sha256=comparison.sha((root/args.profile).read_bytes())))
        for case in suite['cases']:
            comparison.write(baseline/case['id']/'pipeline/search.json', {'query':case['question']})
        def loader(path, *unused):
            return (json.loads(path.read_bytes())['query'], item['sources'],
                    comparison.sha(path.read_bytes()), {'output_sha256':profile['index_sha256']})
        return args, loader

    def test_dry_run_checks_baseline_and_never_reads_key_or_calls_api(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            args, loader = self.prepared_project(root)
            with patch.object(comparison, '__file__', str(root/'scripts/probe.py')), \
                    patch.object(comparison, 'load_sources', side_effect=loader), \
                    patch.object(comparison, 'read_key', side_effect=AssertionError('Key read')), \
                    patch.object(comparison, 'request_selection', side_effect=AssertionError('API call')), \
                    redirect_stdout(io.StringIO()):
                result = comparison.run(args)
            self.assertEqual(result['planned_api_calls'], 6)
            self.assertEqual(result['api_calls_attempted'], 0)
            self.assertEqual(result['selected_cases'], ['CHG01','GEO01','MISS01'])
            self.assertEqual(result['status'], 'prepared')

    def test_wrong_baseline_is_rejected_before_api(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            args, loader = self.prepared_project(root)
            p = root/args.baseline/'evaluation.json'
            value = json.loads(p.read_bytes()); value['summary']['signal_alerts'] = 1
            comparison.write(p, value)
            with self.assertRaisesRegex(ValueError, 'baseline 9/9'):
                comparison.prepare(root, args)

    def test_changed_suite_is_rejected_before_api(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            args, loader = self.prepared_project(root)
            p = root/args.suite; p.write_bytes(p.read_bytes()+b' ')
            with self.assertRaisesRegex(ValueError, 'Suite differs'):
                comparison.prepare(root, args)

    def test_unknown_case_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            args, loader = self.prepared_project(root)
            args.case = ['UNKNOWN']
            with self.assertRaisesRegex(ValueError, 'Unknown case'):
                comparison.prepare(root, args)


if __name__ == '__main__':
    unittest.main()

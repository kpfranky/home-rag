from contextlib import redirect_stdout
from copy import deepcopy
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'scripts'))
from answer_question import evidence_catalog
from grounded_evidence import selected_answer
import wiednik_presentation as wp
import ask_wiednik

ROOT = Path(__file__).resolve().parents[1]
QUERY = 'Jak zmienił się udział postępowań z jedną ofertą między 2011 a 2021 rokiem?'


def fixture(start='23,5', end='41,8', years=(2011,2021), page=21, direction='wzrósł', extra=None):
    profile = json.loads((ROOT/'config/demo/wiednik_pl/eca_2023_28.json').read_bytes())
    text = (f'36 W latach {years[0]}–{years[1]} odsetek postępowań o udzielenie zamówienia, w których '
        f'złożono tylko jedną ofertę, {direction} znacząco na jednolitym rynku UE – z poziomu {start}% '
        f'(w {years[0]} r.) do {end}% (w {years[1]} r.).')
    source = dict(source_id='S1', chunk_id='fixture-one', chunk=dict(chunk_id='fixture-one',
        document_id=profile['document_id'], source_id=profile['document_id'],
        source_sha256=profile['source_sha256'], chunk_type='text', text=text,
        page_numbers=[page], provenance=[dict(page_number=page)]))
    sources = [source]
    if extra:
        other = deepcopy(source)
        other['source_id'] = 'S2'
        other['chunk_id'] = other['chunk']['chunk_id'] = 'fixture-two'
        other['chunk']['text'] = extra
        sources.append(other)
    catalog = [e for s in sources for e in evidence_catalog(s)]
    selection = dict(direct_ids=[e['evidence_id'] for e in catalog], context_ids=[])
    assessment = dict(schema_name='home-rag-answerability', status='assessed',
        assessment_mode='evidence-selection', sources=sources, evidence_selection=selection,
        query=QUERY, index_sha256=profile['index_sha256'], search_sha256='search')
    return profile, sources, catalog, assessment


def encoded(assessment):
    raw = json.dumps(assessment, ensure_ascii=False).encode()
    catalog = [e for s in assessment['sources'] for e in evidence_catalog(s)]
    value = dict(schema_name='home-rag-answer', status='answered', query=assessment['query'],
        index_sha256=assessment['index_sha256'], search_sha256=assessment['search_sha256'],
        answer=selected_answer(assessment['evidence_selection'], catalog),
        sources=assessment['sources'], assessment=dict(sha256=wp.sha(raw), report=assessment),
        rendered_answer='Original fallback answer.')
    return json.dumps(value, ensure_ascii=False).encode(), raw


class WiednikPresentationTests(unittest.TestCase):
    def render(self, **kwargs):
        profile, _, _, assessment = fixture(**kwargs)
        a, b = encoded(assessment)
        return wp.present(a,b,profile)

    def test_decimal_difference_citation_and_separate_computation(self):
        result = self.render(extra='110 Niemal 40% postępowań miało jednego oferenta.')
        self.assertEqual(result['calculation']['difference_pp'], '18.3')
        self.assertIn('41,8 − 23,5 = 18,3 p.p.', result['rendered_answer'])
        self.assertIn('s. 21 PDF, pkt 36', result['rendered_answer'])
        self.assertNotIn('[S2]', result['rendered_answer'])
        self.assertEqual(len(result['original_answer']['claims']), 2)

    def test_changed_numbers_years_and_page_are_computed_from_evidence(self):
        profile, _, _, assessment = fixture(start='12,4', end='30,2', years=(2010,2020), page=17)
        assessment['query'] = QUERY.replace('2011','2010').replace('2021','2020')
        result = wp.present(*encoded(assessment), profile)
        self.assertEqual(result['calculation']['difference_pp'], '17.8')
        self.assertIn('s. 17 PDF', result['rendered_answer'])

    def test_decrease_uses_signed_subtraction_and_correct_direction(self):
        result = self.render(start='50', end='30', direction='zmalał')
        self.assertEqual(result['calculation']['difference_pp'], '-20')
        self.assertIn('spadł', result['rendered_answer'])

    def test_small_decimal_has_no_float_artifact(self):
        self.assertEqual(self.render(start='33,33', end='33,34')['calculation']['difference_pp'], '0.01')

    def test_contradictory_direction_and_out_of_range_percentages_abstain(self):
        self.assertEqual(self.render(start='50',end='30')['status'], 'unchanged_fallback')
        self.assertEqual(self.render(end='101')['status'], 'unchanged_fallback')

    def test_relative_other_country_and_unrelated_questions_abstain(self):
        profile, _, _, assessment = fixture()
        for query in ('O ile procent wzrósł udział?', QUERY.replace('między','w Polsce między'),
                      'Jaka jest średnia liczba oferentów?'):
            assessment['query'] = query
            result = wp.present(*encoded(assessment), profile)
            self.assertEqual(result['status'], 'unchanged_fallback')
            self.assertEqual(result['rendered_answer'], 'Original fallback answer.')

    def test_approximate_or_mismatched_years_abstain(self):
        profile, _, _, assessment = fixture()
        assessment['sources'][0]['chunk']['text'] = assessment['sources'][0]['chunk']['text'].replace('z poziomu', 'z poziomu około')
        result = wp.present(*encoded(assessment), profile)
        self.assertEqual(result['status'], 'unchanged_fallback')
        profile, _, _, assessment = fixture(years=(2010,2020))
        self.assertEqual(wp.present(*encoded(assessment), profile)['status'], 'unchanged_fallback')

    def test_conflicting_selected_pairs_abstain(self):
        _, other_sources, _, _ = fixture(end='45,0')
        result = self.render(extra=other_sources[0]['chunk']['text'])
        self.assertEqual(result['status'], 'unchanged_fallback')

    def test_assessment_hash_and_index_identity_are_required(self):
        profile, _, _, assessment = fixture()
        a,b = encoded(assessment)
        with self.assertRaises(ValueError):
            wp.present(a,b+b' ',profile)
        profile['index_sha256'] = 'other-index'
        with self.assertRaises(ValueError):
            wp.present(a,b,profile)

    def test_changed_claims_or_source_content_are_rejected(self):
        profile, _, _, assessment = fixture()
        a,b = encoded(assessment)
        value = json.loads(a)
        value['answer']['claims'][0]['text'] = 'Invented answer'
        with self.assertRaises(ValueError):
            wp.present(json.dumps(value).encode(),b,profile)
        value = json.loads(a)
        value['sources'][0]['chunk']['source_sha256'] = 'other-file'
        with self.assertRaises(ValueError):
            wp.present(json.dumps(value).encode(),b,profile)

    def test_offline_cli_preserves_inputs_and_refuses_overwrite(self):
        profile, _, _, assessment = fixture()
        a,b = encoded(assessment)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            saved = root/'saved'
            saved.mkdir()
            (saved/'answer.json').write_bytes(a)
            (saved/'assessment.json').write_bytes(b)
            (root/'profile.json').write_text(json.dumps(profile))
            args = ask_wiednik.parser().parse_args(['--saved-run','saved','--profile','profile.json','--output-dir','out'])
            with redirect_stdout(io.StringIO()):
                result = ask_wiednik.run(args, root)
            self.assertEqual(result['status'], 'derived_percentage_change')
            self.assertEqual((saved/'answer.json').read_bytes(),a)
            self.assertEqual((saved/'assessment.json').read_bytes(),b)
            with self.assertRaisesRegex(ValueError, 'New output'):
                ask_wiednik.run(args,root)

    def test_live_wrapper_uses_demo_index_and_keeps_pipeline_audit(self):
        profile, _, _, assessment = fixture()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            index = root/profile['index_dir']/'embeddings.jsonl'
            index.parent.mkdir(parents=True)
            index.write_bytes(b'fixture index')
            profile['index_sha256'] = assessment['index_sha256'] = wp.sha(index.read_bytes())
            (root/'profile.json').write_text(json.dumps(profile))
            a,b = encoded(assessment)
            def pipeline(command, **kwargs):
                self.assertEqual(command[command.index('--index-dir')+1], str(index.parent))
                destination = Path(command[command.index('--output-dir')+1])
                destination.mkdir(parents=True)
                (destination/'answer.json').write_bytes(a)
                (destination/'assessment.json').write_bytes(b)
                return SimpleNamespace(returncode=0)
            args = ask_wiednik.parser().parse_args([QUERY,'--profile','profile.json','--output-dir','live'])
            with patch.object(ask_wiednik.subprocess,'run',side_effect=pipeline), redirect_stdout(io.StringIO()):
                result = ask_wiednik.run(args,root)
            self.assertEqual(result['calculation']['difference_pp'], '18.3')
            self.assertEqual((root/'live/pipeline/answer.json').read_bytes(),a)
            self.assertTrue((root/'live/answer.md').exists())


if __name__ == '__main__':
    unittest.main()

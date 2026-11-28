"""Regression cases reconstructed from the user's AVG01/GEO01 terminal diagnostic."""
import copy
import json
from pathlib import Path
import sys
import unittest
sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'scripts'))
from answer_question import evidence_catalog, validate_answer
from grounded_evidence import selected_answer
from native_evidence_policy import refine_selection


class YearContextTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = json.loads((Path(__file__).parent/'fixtures/wiednik_year_context_v1.json').read_text())

    def refine(self, case, query=None, sources=None, selection=None):
        a = copy.deepcopy(self.data[case])
        sources = a['sources'] if sources is None else sources
        selection = a['evidence_selection'] if selection is None else selection
        catalog = [e for s in sources for e in evidence_catalog(s)]
        original = copy.deepcopy((sources, catalog, selection))
        result, audit = refine_selection(query or a['query'], sources, catalog, selection)
        self.assertEqual((sources, catalog, selection), original)
        answer = selected_answer(result, catalog)
        validate_answer(answer, sources, allow_source_brackets=True)
        return answer, result, audit

    def test_average_uses_same_block_year_context(self):
        answer, selection, audit = self.refine('AVG01')
        self.assertTrue(answer['answerable'])
        self.assertEqual(selection['direct_ids'], ['S3:E2', 'S2:E1'])
        self.assertIn('S3:E1', selection['context_ids'])
        self.assertEqual(audit['year_context_ids'], ['S3:E1'])
        self.assertEqual(audit['missing_requested_years'], [])

    def test_countries_use_previous_fragment_with_year(self):
        answer, selection, audit = self.refine('GEO01')
        self.assertTrue(answer['answerable'])
        self.assertEqual(selection['direct_ids'], ['S1:E3'])
        self.assertEqual(audit['year_context_ids'], ['S1:E2'])
        self.assertEqual(len(selection['context_ids']), len(set(selection['context_ids'])))

    def test_date_context_is_recorded_when_model_omitted_it(self):
        answer, selection, audit = self.refine('GEO01', selection=dict(direct_ids=['S1:E3'], context_ids=[]))
        self.assertTrue(answer['answerable'])
        self.assertEqual(selection['context_ids'], ['S1:E2'])
        self.assertEqual(audit['year_context_ids'], ['S1:E2'])

    def test_missing_future_year_still_refuses(self):
        for case in ('AVG01', 'GEO01'):
            with self.subTest(case=case):
                answer, _, audit = self.refine(case, query='Jakie były dane w 2025 roku?')
                self.assertFalse(answer['answerable'])
                self.assertEqual(audit['missing_requested_years'], ['2025'])

    def test_intermediate_year_is_not_inferred_from_range(self):
        answer, _, audit = self.refine('AVG01', query='Jaka była średnia w 2015 roku?')
        self.assertFalse(answer['answerable'])
        self.assertEqual(audit['missing_requested_years'], ['2015'])

    def test_year_in_unselected_other_block_does_not_rescue_answer(self):
        sources = copy.deepcopy(self.data['GEO01']['sources'])
        sources.append(dict(source_id='S9', chunk=dict(chunk_type='text',text='Dane za 2025 rok.',quality=dict(content_status='native_pdf_text'))))
        answer, _, audit = self.refine('GEO01', query='Jakie były dane w 2025 roku?', sources=sources)
        self.assertFalse(answer['answerable'])
        self.assertEqual(audit['year_context_ids'], [])

    def test_context_does_not_create_direct_evidence(self):
        answer, selection, audit = self.refine('GEO01', selection=dict(direct_ids=[],context_ids=['S1:E2','S1:E3']))
        self.assertFalse(answer['answerable'])
        self.assertFalse(audit['applied'])
        self.assertEqual(selection['direct_ids'], [])

    def test_unbounded_long_block_context_is_not_accepted(self):
        sources=copy.deepcopy(self.data['AVG01']['sources'])
        sources[1]['chunk']['text'] += ' Dodatkowy tekst.' * 70
        answer, _, audit = self.refine('AVG01', sources=sources)
        self.assertFalse(answer['answerable'])
        self.assertEqual(audit['missing_requested_years'], ['2021'])


if __name__ == '__main__':
    unittest.main()

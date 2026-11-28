import copy
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'scripts'))
from answer_question import evidence_catalog, validate_answer
from grounded_evidence import selected_answer
from native_evidence_policy import refine_selection
from wiednik_presentation import calculate


class NativeEvidenceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = json.loads((Path(__file__).parent/'fixtures/wiednik_native_evidence_v1.json').read_text())

    def run_case(self, name, query=None):
        a = copy.deepcopy(self.data[name])
        catalog = [e for s in a['sources'] for e in evidence_catalog(s)]
        original = copy.deepcopy(a)
        selection, audit = refine_selection(query or a['query'], a['sources'], catalog, a['evidence_selection'])
        self.assertEqual(a, original)
        answer = selected_answer(selection, catalog)
        validate_answer(answer, a['sources'], allow_source_brackets=True)
        return a, answer, selection, audit

    def test_missing_year_refuses_actual_saved_selection(self):
        _, answer, selection, audit = self.run_case('MISS01')
        self.assertFalse(answer['answerable'])
        self.assertEqual(selection['direct_ids'], [])
        self.assertEqual(audit['missing_requested_years'], ['2025'])

    def test_definition_includes_literal_continuation(self):
        _, answer, _, audit = self.run_case('DEF01')
        quotes = ' '.join(e['quote'] for c in answer['claims'] for e in c['evidence'])
        self.assertIn('zamówieniem i składa ofertę.', quotes)
        self.assertIn('albo unieważnia', quotes)
        self.assertEqual(audit['added_ids'], ['S2:E2'])

    def test_paraphrase_calculates_actual_source_values(self):
        a, answer, _, _ = self.run_case('PAR01')
        self.assertEqual(calculate(a['query'], answer, a['sources'])['difference_pp'], '18.3')

    def test_unsupported_intermediate_year_does_not_infer_observation(self):
        _, answer, _, audit = self.run_case('PAR01', 'Jaki był odsetek w 2015 roku?')
        self.assertFalse(answer['answerable'])
        self.assertEqual(audit['missing_requested_years'], ['2015'])

    def test_matching_years_do_not_force_refusal(self):
        _, answer, _, audit = self.run_case('PAR01')
        self.assertTrue(answer['answerable'])
        self.assertEqual(audit['missing_requested_years'], [])

    def test_direction_and_reversed_years_are_not_silently_corrected(self):
        a, answer, _, _ = self.run_case('PAR01')
        for q in (a['query'].replace('wzrósł', 'spadł'), a['query'].replace('2011 do 2021', '2021 do 2011')):
            self.assertIsNone(calculate(q, answer, a['sources']))

    def test_specialized_source_is_unchanged(self):
        a = copy.deepcopy(self.data['MISS01'])
        for s in a['sources']: s['chunk']['chunk_type'] = 'table'
        # Use saved text catalog, without invoking typed table dispatch.
        original = self.data['MISS01']
        catalog = [e for s in original['sources'] for e in evidence_catalog(s)]
        selection, audit = refine_selection(a['query'], a['sources'], catalog, a['evidence_selection'])
        self.assertEqual(selection, a['evidence_selection'])
        self.assertFalse(audit['applied'])

    def test_empty_selection_does_not_promote_context(self):
        a = self.data['DEF01']
        catalog = [e for s in a['sources'] for e in evidence_catalog(s)]
        original = dict(direct_ids=[], context_ids=['S2:E1'])
        selection, _ = refine_selection(a['query'], a['sources'], catalog, original)
        self.assertEqual(selection, original)


if __name__ == '__main__':
    unittest.main()

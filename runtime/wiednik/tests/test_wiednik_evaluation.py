from contextlib import redirect_stdout
from copy import deepcopy
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'scripts'))
import ask
import evaluate_wiednik as evaluation
from evaluate_rag import load_suite
import wiednik_presentation as wp
from test_wiednik_presentation import fixture, encoded

ROOT = Path(__file__).resolve().parents[1]
SUITE = ROOT/'config/evaluation/wiednik_pl_eca_2023_28_v1.json'


class WiednikEvaluationTests(unittest.TestCase):
    def sample(self):
        suite = load_suite(SUITE)
        case = deepcopy(suite['cases'][0])
        profile, sources, _, assessment = fixture()
        a,b = encoded(assessment)
        raw = json.loads(a)
        raw['presentation'] = 'compact'
        rendered = wp.present(a,b,profile)
        search = dict(query=case['question'], results=sources, index_chunks=769,
            index_sha256=profile['index_sha256'])
        return case, rendered, raw, search

    def test_suite_has_nine_distinct_cases_and_two_refusals(self):
        suite = load_suite(SUITE)
        self.assertEqual(len(suite['cases']), 9)
        self.assertEqual(sum(not c['answerable'] for c in suite['cases']), 2)
        self.assertEqual(sum(c['category']=='paraphrase' for c in suite['cases']), 2)

    def test_correct_saved_presentation_passes_reference_signals(self):
        self.assertTrue(evaluation.inspect(*self.sample())['signals_ok'])

    def test_missing_calculation_is_not_accepted_as_complete(self):
        case,presentation,raw,search = self.sample()
        presentation['calculation'] = None
        presentation['rendered_answer'] = '23,5% i 41,8%'
        checks = evaluation.inspect(case,presentation,raw,search)
        self.assertFalse(checks['signals_ok'])
        self.assertFalse(checks['calculation_matches'])
        self.assertTrue(checks['missing_presentation_patterns'])

    def test_wrong_page_is_reported_even_when_numbers_are_correct(self):
        case,presentation,raw,search = self.sample()
        raw['sources'][0]['chunk']['page_numbers'] = [55]
        checks = evaluation.inspect(case,presentation,raw,search)
        self.assertEqual(checks['missing_pdf_pages'],[21])
        self.assertFalse(checks['signals_ok'])

    def test_only_displayed_citation_pages_count(self):
        case,presentation,raw,search = self.sample()
        presentation['displayed_source_ids'] = []
        self.assertEqual(evaluation.inspect(case,presentation,raw,search)['missing_pdf_pages'],[21])

    def test_refusal_cannot_carry_unexpected_calculation(self):
        case,presentation,raw,search = self.sample()
        case = deepcopy(load_suite(SUITE)['cases'][-1])
        raw['answer'] = dict(answerable=False,claims=[])
        presentation['query'] = case['question']
        checks = evaluation.inspect(case,presentation,raw,search)
        self.assertTrue(checks['answerability_matches'])
        self.assertFalse(checks['no_unexpected_calculation'])
        self.assertFalse(checks['signals_ok'])

    def test_evaluator_writes_reports_and_never_passes_reference_to_pipeline(self):
        case,presentation,raw,search = self.sample()
        profile,_,_,_ = fixture()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            suite = load_suite(SUITE)
            suite['cases'] = [case]
            ask.write(root/'suite.json',suite)
            ask.write(root/'profile.json',profile)
            seen = []
            def executor(config, root):
                seen.append(vars(config))
                destination = Path(config.output_dir)
                (destination/'pipeline').mkdir(parents=True)
                ask.write(destination/'answer.json',presentation)
                ask.write(destination/'pipeline/answer.json',raw)
                ask.write(destination/'pipeline/search.json',search)
            args = evaluation.parser().parse_args(['--suite','suite.json','--profile','profile.json','--output-dir','out'])
            with redirect_stdout(io.StringIO()):
                report = evaluation.evaluate(args,root,executor)
            self.assertEqual(report['summary'], dict(errors=0,signal_alerts=0,manual_review=1))
            self.assertTrue(report['inputs_unchanged'])
            self.assertEqual(set(seen[0]),{'question','saved_run','profile','output_dir','model','answer_language'})
            self.assertEqual(seen[0]['answer_language'],'pl')
            self.assertFalse(report['human_verified'])
            self.assertEqual(json.loads((root/'out/review.json').read_bytes())[0]['verdict'],'pending')
            with self.assertRaisesRegex(ValueError,'already exists'):
                evaluation.evaluate(args,root,executor)

    def test_unknown_case_is_rejected_before_output_creation(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            ask.write(root/'suite.json',load_suite(SUITE))
            args = evaluation.parser().parse_args(['--suite','suite.json','--case','UNKNOWN','--output-dir','out'])
            with self.assertRaisesRegex(ValueError,'Unknown'):
                evaluation.evaluate(args,root,lambda *a: self.fail('Unexpected pipeline'))
            self.assertFalse((root/'out').exists())


if __name__ == '__main__':
    unittest.main()

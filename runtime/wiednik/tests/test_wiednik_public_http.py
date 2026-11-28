import copy
import importlib.util
from pathlib import Path
import unittest

spec = importlib.util.spec_from_file_location('public_http', Path(__file__).resolve().parents[1]/'scripts/evaluate_wiednik_http.py')
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)


class PublicHTTPTests(unittest.TestCase):
    def setUp(self):
        self.case = dict(question='Q', answerable=True, answer_patterns=['23,5%'],
            source_patterns=['23,5%'], required_pdf_pages=[21], expected_difference_pp='18.3')
        self.data = dict(query='Q', request_id='r', answerable=True,
            rendered_answer='23,5% T28/2023', sources=[dict(title='T28/2023', publisher='ETO',
                pdf_pages=[21], quotes=['23,5%'])], calculation=dict(difference_pp='18.3'))

    def test_valid(self):
        self.assertTrue(all(m.checks(self.case, self.data).values()))

    def test_wrong_page(self):
        self.data['sources'][0]['pdf_pages'] = [22]
        self.assertFalse(m.checks(self.case, self.data)['pages'])

    def test_wrong_calculation(self):
        for value in ['bad', '18.2', None]:
            self.data['calculation']['difference_pp'] = value
            self.assertFalse(m.checks(self.case, self.data)['calculation'])

    def test_missing_quote_in_visible_answer(self):
        self.data['rendered_answer'] = 'T28/2023'
        self.assertFalse(m.checks(self.case, self.data)['citations'])

    def test_refusal(self):
        case = dict(question='Q', answerable=False, answer_patterns=[], source_patterns=[])
        data = dict(query='Q', request_id='r', answerable=False, sources=[],
            rendered_answer='Brak odpowiedzi w dostarczonych źródłach.', calculation=None)
        self.assertTrue(all(m.checks(case, data).values()))
        data['answerable'] = True
        self.assertFalse(m.checks(case, data)['answerability'])

    def test_wrong_query(self):
        self.data['query'] = 'other'
        self.assertFalse(m.checks(self.case, self.data)['query'])

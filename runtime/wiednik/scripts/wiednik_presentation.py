"""Conservative, evidence-derived percentage-point presentation for the PL demo."""
from copy import deepcopy
from decimal import Decimal
import hashlib
import json
import re
from answer_question import evidence_catalog, validate_answer
from grounded_evidence import selected_answer

QUESTION = re.compile(
    r'jak zmienił się (?:udział|odsetek) postępowań z jedną ofertą '
    r'(?:w ue )?między (?P<start>\d{4}) a (?P<end>\d{4}) rokiem\??', re.I)
QUESTION_PP = re.compile(
    r'o ile punktów procentowych (?P<direction>wzrósł|spadł) (?:w ue )?'
    r'(?:udział|odsetek) postępowań z jedną ofertą '
    r'(?:w ue )?od (?P<start>\d{4}) do (?P<end>\d{4}) roku\??', re.I)
PAIR = re.compile(
    r'z poziomu (?P<start>\d{1,3}(?:[,.]\d+)?)\s*%\s*'
    r'\(w (?P<start_year>\d{4}) r\.\) do '
    r'(?P<end>\d{1,3}(?:[,.]\d+)?)\s*%\s*\(w (?P<end_year>\d{4}) r\.\)')


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def number(value):
    return format(value, 'f').replace('.', ',')


def calculate(query, answer, sources):
    """Narrow supported question and explicit percentage/year syntax; otherwise abstain."""
    match = QUESTION.fullmatch(' '.join(query.split())) or QUESTION_PP.fullmatch(' '.join(query.split()))
    if not match or not answer.get('answerable'):
        return None
    years = (int(match['start']), int(match['end']))
    if years[0] >= years[1]:
        return None
    lookup = {s['source_id']:s for s in sources}
    options = []
    seen = set()
    for claim in answer['claims']:
        for evidence in claim['evidence']:
            sid, quote = evidence['source_id'], evidence['quote']
            if (sid, quote) in seen:
                continue
            seen.add((sid, quote))
            source = lookup[sid]
            chunk = source['chunk']
            if quote not in chunk['text']:
                raise ValueError('Calculation quote is not literal source text')
            if ('postępowań o udzielenie zamówienia' not in quote
                    or 'złożono tylko jedną ofertę' not in quote
                    or 'na jednolitym rynku UE' not in quote):
                continue
            if re.search(r'\b(?:około|ponad|niespełna|niemal|prawie|szacunkow\w*)\b', quote, re.I):
                continue
            pairs = list(PAIR.finditer(quote))
            if len(pairs) != 1:
                continue
            pair = pairs[0]
            if (int(pair['start_year']), int(pair['end_year'])) != years:
                continue
            start = Decimal(pair['start'].replace(',', '.'))
            end = Decimal(pair['end'].replace(',', '.'))
            direction = match.groupdict().get('direction', '').lower()
            if (direction == 'wzrósł' and end <= start) or (direction == 'spadł' and end >= start):
                continue
            if not (0 <= start <= 100 and 0 <= end <= 100):
                continue
            if ('wzrósł' in quote and end <= start) or (
                    re.search(r'\b(?:spadł|zmalał)\b', quote) and end >= start):
                continue
            pages = chunk.get('page_numbers')
            provenance = chunk.get('provenance') or []
            if (not isinstance(pages, list) or len(pages) != 1
                    or type(pages[0]) is not int or pages[0] < 1
                    or {p.get('page_number') for p in provenance} != set(pages)):
                continue
            paragraph = re.match(r'^(\d{2,3})\s', quote)
            options.append(dict(source_id=sid, chunk_id=source['chunk_id'], quote=quote,
                quote_sha256=sha(quote.encode()), pdf_page=pages[0],
                paragraph=int(paragraph[1]) if paragraph else None,
                start_year=years[0], end_year=years[1], start_percent=str(start),
                end_percent=str(end), difference_pp=str(end-start)))
    # Conflicting selected values are not resolved by score, order or expected answer.
    if not options or len({(Decimal(o['start_percent']), Decimal(o['end_percent'])) for o in options}) != 1:
        return None
    return options[0]


def present(answer_raw, assessment_raw, profile):
    value = json.loads(answer_raw)
    assessment = json.loads(assessment_raw)
    if (value.get('schema_name') != 'home-rag-answer'
            or assessment.get('schema_name') != 'home-rag-answerability'
            or assessment.get('status') != 'assessed'
            or assessment.get('assessment_mode') != 'evidence-selection'
            or value.get('status') not in {'answered', 'insufficient_evidence', 'no_sources'}):
        raise ValueError('Unsupported saved pipeline state')
    if (value.get('query') != assessment.get('query')
            or value.get('index_sha256') != assessment.get('index_sha256')
            or value.get('search_sha256') != assessment.get('search_sha256')
            or value.get('index_sha256') != profile['index_sha256']
            or value.get('assessment', {}).get('sha256') != sha(assessment_raw)
            or value.get('assessment', {}).get('report') != assessment):
        raise ValueError('Answer, assessment or pinned demo index identity differs')
    originals = {s['source_id']:s for s in assessment['sources']}
    sources = value['sources']
    if len({s['source_id'] for s in sources}) != len(sources):
        raise ValueError('Duplicate source identities')
    for source in sources:
        chunk = source['chunk']
        if (source != originals.get(source['source_id'])
                or source['chunk_id'] != chunk['chunk_id']
                or chunk.get('document_id') != profile['document_id']
                or chunk.get('source_sha256') != profile['source_sha256']):
            raise ValueError('Source content or document identity differs')
    catalog = [e for source in assessment['sources'] for e in evidence_catalog(source)]
    expected = selected_answer(assessment['evidence_selection'], catalog)
    if expected != value['answer']:
        raise ValueError('Saved answer differs from selected literal evidence')
    validate_answer(value['answer'], sources, allow_source_brackets=True)
    calculation = calculate(value['query'], value['answer'], sources)
    report = dict(schema_name='wiednik-pl-answer-presentation', schema_version=1,
        query=value['query'], index_sha256=value['index_sha256'],
        inputs=dict(answer_sha256=sha(answer_raw), assessment_sha256=sha(assessment_raw)),
        original_answer=deepcopy(value['answer']), calculation=calculation,
        status='derived_percentage_change' if calculation else 'unchanged_fallback',
        calculation_basis='selected literal evidence; Decimal subtraction; no LLM arithmetic',
        network_calls=0, rag_index_changed=False,
        validation_scope='saved audit consistency, literal evidence, explicit year/value syntax and arithmetic; not general semantic entailment')
    if not calculation:
        report['rendered_answer'] = value['rendered_answer']
        return report
    c = calculation
    start, end, difference = map(Decimal, (c['start_percent'], c['end_percent'], c['difference_pp']))
    direction = 'wzrósł' if difference > 0 else 'spadł' if difference < 0 else 'nie zmienił się'
    sid = c['source_id']
    summary = (f"Udział postępowań z jedną ofertą {direction} z {number(start)}% w {c['start_year']} r. "
        f"do {number(end)}% w {c['end_year']} r. Oznacza to zmianę o {number(abs(difference))} p.p. [{sid}]")
    if difference == 0:
        summary = f"Udział postępowań z jedną ofertą nie zmienił się: {number(start)}% w {c['start_year']} i {c['end_year']} r. [{sid}]"
    paragraph = f", pkt {c['paragraph']}" if c['paragraph'] is not None else ''
    citation = f"[{sid}] {profile['publisher']}, {profile['title']}, s. {c['pdf_page']} PDF{paragraph}."
    report['rendered_answer'] = '\n\n'.join([summary,
        f"Obliczenie na podstawie danych źródłowych: {number(end)} − {number(start)} = {number(difference)} p.p. [{sid}]",
        f"Cytat ze źródła:\n\n„{c['quote']}” [{sid}]", 'Źródło:\n\n'+citation])
    report['displayed_source_ids'] = [sid]
    report['omitted_from_compact_display'] = sorted({e['source_id'] for claim in value['answer']['claims']
        for e in claim['evidence']} - {sid})
    return report

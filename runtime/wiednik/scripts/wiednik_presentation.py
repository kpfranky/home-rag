"""Conservative, evidence-derived percentage-point presentation for Wiednik."""
from copy import deepcopy
from decimal import Decimal
import hashlib
import json
import re
from answer_question import evidence_catalog, validate_answer
from grounded_evidence import selected_answer
from wiednik_language import (REFUSAL, document_language, evidence_summary, language,
                              number, validate_sources)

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
QUESTION_EN = re.compile(
    r'(?:how did the (?:eu )?single[- ]bidding rate change between|'
    r'what happened to the proportion of public procurement procedures with a single bid across the eu from)'
    r' (?P<start>\d{4}) (?:and|to) (?P<end>\d{4})\??', re.I)
QUESTION_PP_EN = re.compile(
    r'by how many percentage points did the share of eu procurement procedures with only one bid '
    r'(?P<direction>increase|decrease) from (?P<start>\d{4}) to (?P<end>\d{4})\??', re.I)
PAIR_EN = re.compile(
    r'single bidding rate across the EU single market\s+'
    r'(?P<direction>increased|decreased|fell|rose|remained unchanged)(?: significantly)? from '
    r'(?P<start>\d{1,3}(?:\.\d+)?)\s*%\s*\((?P<start_year>\d{4})\) to '
    r'(?P<end>\d{1,3}(?:\.\d+)?)\s*%\s*\((?P<end_year>\d{4})\)', re.I)


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def calculate(query, answer, sources, edition='pl'):
    """Require a recognized metric, years, and a literal percentage pair in the selected edition."""
    query = ' '.join(query.split())
    match = next((found for pattern in (QUESTION, QUESTION_PP, QUESTION_EN, QUESTION_PP_EN)
                  if (found := pattern.fullmatch(query))), None)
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
            if edition == 'pl':
                if not all(term in quote for term in ('postępowań o udzielenie zamówienia',
                            'złożono tylko jedną ofertę', 'na jednolitym rynku UE')):
                    continue
                if re.search(r'\b(?:około|ponad|niespełna|niemal|prawie|szacunkow\w*)\b', quote, re.I):
                    continue
            pairs = list((PAIR if edition == 'pl' else PAIR_EN).finditer(quote))
            if len(pairs) != 1:
                continue
            pair = pairs[0]
            if (int(pair['start_year']), int(pair['end_year'])) != years:
                continue
            start = Decimal(pair['start'].replace(',', '.'))
            end = Decimal(pair['end'].replace(',', '.'))
            direction = match.groupdict().get('direction', '').lower()
            if ((direction in ('wzrósł', 'increase') and end <= start)
                    or (direction in ('spadł', 'decrease') and end >= start)):
                continue
            if not (0 <= start <= 100 and 0 <= end <= 100):
                continue
            if edition == 'en':
                stated = pair['direction'].casefold()
                if ((stated in ('increased', 'rose') and end <= start)
                        or (stated in ('decreased', 'fell') and end >= start)
                        or (stated == 'remained unchanged' and start != end)):
                    continue
            elif ('wzrósł' in quote and end <= start) or (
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


def evidence_display(original, profile, response_language):
    if not original['answer']['answerable']:
        return REFUSAL[response_language], {}
    edition = document_language(profile)
    english = response_language == 'en'
    lookup = {s['source_id']: s['chunk'] for s in original['sources']}
    sources, blocks = {}, []
    for claim in original['answer']['claims']:
        for evidence in claim['evidence']:
            sid, quote = evidence['source_id'], evidence['quote']
            chunk = lookup[sid]
            if quote not in chunk['text']:
                raise ValueError('Displayed quote must be a literal substring')
            if sid not in sources:
                sources[sid] = dict(source_id=sid, publisher=profile['publisher'], title=profile['title'],
                                    pdf_pages=chunk['page_numbers'], quotes=[], quote_language=edition)
            if quote not in sources[sid]['quotes']:
                sources[sid]['quotes'].append(quote)
                left, right = ('“', '”') if english else ('„', '”')
                blocks.append(f'{left}{quote}{right} [{sid}]')
    heading = 'According to the report:' if english else 'Według raportu:'
    if edition != 'pl' or english:
        summary = evidence_summary(original['query'], {s:sources[s]['quotes'] for s in sources},
                                   lookup, edition, response_language)
        if summary:
            heading = summary
        blocks.insert(0, 'Source quotes:' if english else 'Cytaty ze źródła:')
    citations = []
    for sid, source in sources.items():
        pages = ', '.join(map(str, source['pdf_pages']))
        page_label = f'PDF p. {pages}' if english else f's. {pages} PDF'
        citations.append(f"[{sid}] {source['publisher']}, {source['title']}, {page_label}.")
    return '\n\n'.join([heading, *blocks, 'Sources:' if english else 'Źródła:', *citations]), sources


def calculation_display(c, profile, response_language):
    start, end, difference = map(Decimal, (c['start_percent'], c['end_percent'], c['difference_pp']))
    sid = c['source_id']
    if response_language == 'en':
        direction = 'rose' if difference > 0 else 'fell'
        summary = (f"The single bidding rate {direction} from {start}% in {c['start_year']} "
                   f"to {end}% in {c['end_year']}, a change of {abs(difference)} percentage points. [{sid}]"
                   if difference else
                   f"The single bidding rate stayed at {start}% in {c['start_year']} and {c['end_year']}. [{sid}]")
        paragraph = f", para. {c['paragraph']}" if c['paragraph'] is not None else ''
        citation = f"[{sid}] {profile['publisher']}, {profile['title']}, PDF p. {c['pdf_page']}{paragraph}."
        return '\n\n'.join([summary,
            f"Calculation from the source figures: {end} − {start} = {difference} percentage points. [{sid}]",
            f"Source quote:\n\n“{c['quote']}” [{sid}]", 'Source:\n\n'+citation])
    direction = 'wzrósł' if difference > 0 else 'spadł' if difference < 0 else 'nie zmienił się'
    fmt = lambda value: number(value, response_language)
    summary = (f"Udział postępowań z jedną ofertą {direction} z {fmt(start)}% w {c['start_year']} r. "
        f"do {fmt(end)}% w {c['end_year']} r. Oznacza to zmianę o {fmt(abs(difference))} p.p. [{sid}]")
    if difference == 0:
        summary = f"Udział postępowań z jedną ofertą nie zmienił się: {fmt(start)}% w {c['start_year']} i {c['end_year']} r. [{sid}]"
    paragraph = f", pkt {c['paragraph']}" if c['paragraph'] is not None else ''
    citation = f"[{sid}] {profile['publisher']}, {profile['title']}, s. {c['pdf_page']} PDF{paragraph}."
    return '\n\n'.join([summary,
        f"Obliczenie na podstawie danych źródłowych: {fmt(end)} − {fmt(start)} = {fmt(difference)} p.p. [{sid}]",
        f"Cytat ze źródła:\n\n„{c['quote']}” [{sid}]", 'Źródło:\n\n'+citation])


def present(answer_raw, assessment_raw, profile, answer_language='pl'):
    edition = document_language(profile)
    response_language = language(answer_language)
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
    validate_sources(assessment['sources'], profile)
    for source in sources:
        if source != originals.get(source['source_id']):
            raise ValueError('Source content or document identity differs')
    catalog = [e for source in assessment['sources'] for e in evidence_catalog(source)]
    expected = selected_answer(assessment['evidence_selection'], catalog)
    if expected != value['answer']:
        raise ValueError('Saved answer differs from selected literal evidence')
    validate_answer(value['answer'], sources, allow_source_brackets=True)
    calculation = calculate(value['query'], value['answer'], sources, edition)
    report = dict(schema_name='wiednik-pl-answer-presentation', schema_version=1,
        query=value['query'], index_sha256=value['index_sha256'],
        document_language=edition, answer_language=response_language,
        inputs=dict(answer_sha256=sha(answer_raw), assessment_sha256=sha(assessment_raw)),
        original_answer=deepcopy(value['answer']), calculation=calculation,
        status='derived_percentage_change' if calculation else 'unchanged_fallback',
        calculation_basis='selected literal evidence; Decimal subtraction; no LLM arithmetic',
        network_calls=0, rag_index_changed=False,
        validation_scope='saved audit consistency, literal evidence, explicit year/value syntax and arithmetic; not general semantic entailment')
    if not calculation:
        report['rendered_answer'] = (value['rendered_answer'] if edition == response_language == 'pl'
                                     else evidence_display(value, profile, response_language)[0])
        return report
    sid = calculation['source_id']
    report['rendered_answer'] = calculation_display(calculation, profile, response_language)
    report['displayed_source_ids'] = [sid]
    report['omitted_from_compact_display'] = sorted({e['source_id'] for claim in value['answer']['claims']
        for e in claim['evidence']} - {sid})
    return report

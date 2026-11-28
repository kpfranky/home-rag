"""Literal chart transcription evidence and deterministic discrepancy annotations."""
from copy import deepcopy
import re
import unicodedata

from apply_chart_issue_policy import classify
from build_reviewed_chart_data import encode, sha


def normalized(text):
    text = unicodedata.normalize('NFKC', text).casefold()
    return ' '.join(re.findall(r'\w+', text))


def requested_chart(query):
    numbers = {int(n) for n in re.findall(
        r'\b(?:wykres(?:u|ie|em|y|ów|ami|ach)?|diagram(?:u|ie|em|y|ów|ami|ach)?)\s+(?:nr\.?\s*)?(\d+)\b', query or '', re.I)}
    if len(numbers) > 1:
        raise ValueError('Ask about one numbered chart at a time')
    return next(iter(numbers), None)


def chart_text(record):
    return '\n'.join([record['caption_transcription'], f"Liczba ogółem: {record['printed_total']}",
        *[f"{r['label']} — {r['printed_percent']}% ({r['printed_count']} osób)" for r in record['rows']]])


def expected_policy(record):
    notes = []
    for n, issue in enumerate(record['consistency']['issues'], 1):
        kind, trigger, text = classify(record, issue)
        notes.append(dict(issue_id=f"{record['visual_id']}:issue:{n:02d}", classification=kind,
            answer_trigger=trigger, note=text, original_issue=issue,
            review_status='assistant_reviewed_source_preserved', human_verified=False,
            source_conflict_resolved=False if kind == 'source_conflict' else None))
    return dict(book_id=record['book_id'], visual_id=record['visual_id'], label=record['label'],
        book_pdf_page=record['book_pdf_page'], source_record_sha256=sha(encode(record)),
        source_values_authoritative_for_quotation=True, notes=notes)


def validate_chart(chunk):
    context = chunk.get('chart_context')
    if context is None:
        return None
    record = context['record']; number = requested_chart(record['label'])
    if (type(number) is not int or number < 1 or record['label'] != f'Wykres {number}'
            or context.get('number') != number or context.get('visual_id') != record['visual_id']
            or chunk.get('chunk_type') != 'text' or chunk.get('text') != chart_text(record)
            or chunk.get('book_id') != record['book_id']
            or chunk.get('book_page_numbers') != [record['book_pdf_page']]
            or context.get('policy') != expected_policy(record)):
        raise ValueError('Chart transcription, identity or answer policy mismatch')
    return context


def chart_catalog(source):
    if validate_chart(source['chunk']) is None:
        return None
    text = source['chunk']['text']; result = []; offset = 0
    for i, line in enumerate(text.splitlines(), 1):
        if not line or len(line) > 320:
            raise ValueError('Chart evidence line is empty or too long')
        result.append(dict(evidence_id=f"{source['source_id']}:C{i}", source_id=source['source_id'],
            quote=line, text_span=dict(start=offset, end=offset+len(line))))
        offset += len(line)+1
    return result


def structured_chart_answer(query, sources):
    """A narrow fast path for an explicitly requested literal chart listing."""
    number = requested_chart(query)
    # Do not turn a causal, clinical or interpretive question into a data listing.
    if number is None or not re.search(r'\b(?:podaj|przytocz|wypisz|pokaż)\b', query, re.I):
        return None
    if not re.search(r'\b(?:dane|wartości|wiersze|transkrypcję|liczebności|procenty)\b', query, re.I):
        return None
    if re.search(r'\b(?:dlaczego|czy|skuteczn|przyczyn|zalec|powin|dawkować)', query, re.I):
        return None
    matches = [s for s in sources if (validate_chart(s['chunk']) or {}).get('number') == number]
    if not matches:
        return None
    if len(matches) != 1:
        raise ValueError('Ambiguous chart identity')
    source = matches[0]; catalog = chart_catalog(source)
    rows = source['chunk']['chart_context']['record']['rows']
    query_norm = normalized(query)
    selected = [i+2 for i, row in enumerate(rows) if normalized(row['label']) in query_norm]
    # If no full category is recognized, only an explicit request for the entire
    # chart takes this path; otherwise let evidence selection judge relevance.
    entire = re.search(r'\b(?:wszystkie|pełne|pełną|całe|cały)\b', query, re.I)
    if not selected and not entire:
        return None
    entries = [catalog[i] for i in selected] if selected else catalog
    return dict(answerable=True, claims=[dict(text='Według transkrypcji wykresu: „'+e['quote']+'”',
        evidence=[dict(source_id=source['source_id'], quote=e['quote'])]) for e in entries])


def annotations(answer, sources, query):
    lookup = {s['source_id']: s for s in sources}; used = {}
    for claim in answer['claims']:
        for ev in claim['evidence']:
            source = lookup[ev['source_id']]
            context = validate_chart(source['chunk'])
            if context is not None:
                used.setdefault(ev['source_id'], []).append(ev['quote'])
    result = []
    sum_query = bool(re.search(r'\b(?:sum\w*|ogółem|razem|łącznie|komplet\w*|wszystk\w*|pełn\w*)\b', query, re.I))
    for sid, quotes in used.items():
        context = lookup[sid]['chunk']['chart_context']; record = context['record']
        relevant_rows = {r['label'] for r in record['rows'] if any(normalized(r['label']) in normalized(q) for q in quotes)}
        all_rows = len(relevant_rows) == len(record['rows'])
        for note in context['policy']['notes']:
            issue = note['original_issue']; label = issue.get('row_label')
            if note['answer_trigger'] == 'sum_or_completeness_question':
                include = sum_query or all_rows
            elif label:
                include = label in relevant_rows
            elif issue['code'] == 'CHART_PROSE_COUNT_CONFLICT':
                # This diagnostic has no exact row label; use its source count.
                labels = {r['label'] for r in record['rows'] if r['printed_count'] == issue['chart_count']}
                include = bool(labels & relevant_rows)
            elif issue['code'] == 'CHART_AXIS_CAPTION_TOTAL_CONFLICT':
                include = bool(relevant_rows) or sum_query or any(
                    q.startswith('Liczba ogółem:') or str(issue['caption_total']) in q for q in quotes)
            else:
                include = all_rows
            if include:
                result.append(dict(source_id=sid, visual_id=record['visual_id'], label=record['label'],
                    book_pdf_page=record['book_pdf_page'], **deepcopy(note),
                    note_basis='reviewed_transcription_diagnostic_not_verbatim_book_quote'))
    return result


def render_annotations(items):
    if not items:
        return ''
    lines = ['Uwagi do danych wykresu (obliczenia i notatki z przeglądu; nie są cytatami z książki):']
    for item in items:
        lines.append(f"{item['label']}, strona {item['book_pdf_page']}: {item['note']} [{item['source_id']}]")
    return '\n\n'+'\n\n'.join(lines)

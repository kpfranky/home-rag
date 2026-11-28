"""Display validated quotes once, with a verified report title and PDF page."""
import json
from wiednik_presentation import present


def public_answer(answer_raw, assessment_raw, profile):
    audit = present(answer_raw, assessment_raw, profile)
    original = json.loads(answer_raw)
    lookup = {s['source_id']: s for s in original['sources']}
    sources = {}
    blocks = []
    for claim in original['answer']['claims']:
        for evidence in claim['evidence']:
            sid, quote = evidence['source_id'], evidence['quote']
            source = lookup[sid]
            if quote not in source['chunk']['text']:
                raise ValueError('Displayed quote must be a literal substring')
            pages = source['chunk'].get('page_numbers', [])
            if not pages or any(type(p) is not int or p < 1 for p in pages):
                raise ValueError('Missing verified PDF page')
            if sid not in sources:
                sources[sid] = dict(source_id=sid, publisher=profile['publisher'],
                    title=profile['title'], pdf_pages=pages, quotes=[])
            if quote not in sources[sid]['quotes']:
                sources[sid]['quotes'].append(quote)
                blocks.append('„' + quote + '” [' + sid + ']')
    if audit['calculation'] is not None:
        # Preserve the already-audited numerical answer and its complete citation.
        rendered = audit['rendered_answer']
        displayed = set(audit['displayed_source_ids'])
        sources = {sid:s for sid,s in sources.items() if sid in displayed}
    elif original['answer']['answerable']:
        citations = []
        for sid, source in sources.items():
            pages = ', '.join(map(str, source['pdf_pages']))
            citations.append(f"[{sid}] {source['publisher']}, {source['title']}, s. {pages} PDF.")
        rendered = '\n\n'.join(['Według raportu:', *blocks, 'Źródła:', *citations])
    else:
        rendered = 'Brak odpowiedzi w dostarczonych źródłach.'
    return dict(schema_name='wiednik-public-answer', schema_version=1,
        query=original['query'], answerable=original['answer']['answerable'],
        rendered_answer=rendered, sources=list(sources.values()),
        index_sha256=original['index_sha256'], calculation=audit['calculation'],
        status='answered' if original['answer']['answerable'] else 'insufficient_evidence',
        displayed_source_ids=list(sources), inputs=audit['inputs'],
        validation_scope=audit['validation_scope'], presentation_version=1)

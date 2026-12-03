"""Display validated quotes once, with a verified report title and PDF page."""
import json
from wiednik_presentation import evidence_display, present


def public_answer(answer_raw, assessment_raw, profile, answer_language='pl'):
    audit = present(answer_raw, assessment_raw, profile, answer_language)
    original = json.loads(answer_raw)
    rendered, sources = evidence_display(original, profile, answer_language)
    if audit['calculation'] is not None:
        rendered = audit['rendered_answer']
        sources = {sid:sources[sid] for sid in audit['displayed_source_ids']}
    return dict(schema_name='wiednik-public-answer', schema_version=1,
        query=original['query'], answerable=original['answer']['answerable'],
        rendered_answer=rendered, sources=list(sources.values()),
        document_language=audit['document_language'], answer_language=answer_language,
        index_sha256=original['index_sha256'], calculation=audit['calculation'],
        status='answered' if original['answer']['answerable'] else 'insufficient_evidence',
        displayed_source_ids=list(sources), inputs=audit['inputs'],
        validation_scope=audit['validation_scope'], presentation_version=1)

"""Lossless quote projection for assessment; full provenance stays in saved sources."""
import json
from grounded_evidence import selection_messages


MODES = ('legacy', 'compact')


def build_messages(query, sources, catalog, mode='legacy'):
    if mode not in MODES:
        raise ValueError('Unknown assessment prompt mode')
    legacy = selection_messages(query, sources, catalog)
    if mode == 'legacy':
        return legacy
    # Reuse the existing validation and ALL decision instructions. The only
    # change is a reversible wire representation, not evidence filtering.
    original = json.loads(legacy[1]['content'])
    contexts = {s['source_id']: s for s in original['sources_context']}
    if len(contexts) != len(sources):
        raise ValueError('Duplicate source IDs')
    groups = []
    books = {}
    seen = set()
    for source in sources:
        sid = source['source_id']
        context = dict(contexts[sid])
        if context.get('book_id'):
            bid, title = context['book_id'], context['book_title']
            if bid in books and books[bid] != title:
                raise ValueError('Conflicting book titles')
            books[bid] = title
        # Citation display/provenance only. Keep book ID and full PDF pages,
        # section, report number, visual links and all interpretation flags.
        for key in ('source_id', 'book_title', 'source_part_id', 'local_pdf_pages'):
            context.pop(key, None)
        pairs = []
        for entry in catalog:
            if entry['source_id'] != sid:
                continue
            eid = entry['evidence_id']
            if eid in seen:
                raise ValueError('Duplicate evidence ID')
            seen.add(eid)
            # text_span is checked against full originals downstream. Any
            # specialized evidence metadata is retained verbatim here.
            extra = {k: v for k, v in entry.items()
                     if k not in {'evidence_id', 'source_id', 'quote', 'text_span'}}
            pair = [eid, entry['quote']]
            if extra:
                pair.append(extra)
            pairs.append(pair)
        groups.append([sid, context, pairs])
    if len(seen) != len(catalog):
        raise ValueError('Evidence belongs to an unknown source')
    payload = {'question': query, 'books': books, 'sources': groups}
    legend = ('\nFormat danych: sources zawiera [source_id, metadane, dowody]. '
              'books mapuje book_id na tytuł książki. Każdy dowód to [evidence_id, dosłowny cytat, opcjonalne metadane]. '
              'Zwracaj niezmienione evidence_id w direct_ids i context_ids.')
    return [{'role': 'system', 'content': legacy[0]['content'] + legend},
            {'role': 'user', 'content': json.dumps(payload, ensure_ascii=False, separators=(',', ':'))}]


def prompt_metrics(query, sources, catalog, mode):
    messages = build_messages(query, sources, catalog, mode)
    legacy = build_messages(query, sources, catalog, 'legacy')
    size = lambda items: sum(len(m['content']) for m in items)
    return messages, {'mode': mode, 'version': 1, 'characters': size(messages),
                      'legacy_characters': size(legacy), 'evidence_count': len(catalog),
                      'source_count': len(sources), 'quotes_truncated': False}


def wiednik_prompt(query, sources, catalog, document_language, answer_language):
    messages, metrics = prompt_metrics(query, sources, catalog, 'compact')
    if document_language == answer_language == 'pl':
        return messages, metrics
    addition = (
        f"\nThe report edition language is {document_language}. The response language is {answer_language}; "
        "the question may be in either Polish or English. Match meaning across languages. "
        "Return only IDs of literal source evidence. Do not translate quotes or generate prose. "
        "An implementation deadline is not an observation for that year. "
        "Preserve numerical qualifiers, time, negation, and country qualifications. "
        "For a definition, select the definition and its directly relevant continuation. "
        "If the supplied report does not answer the question, leave direct_ids empty."
    )
    messages[0]['content'] += addition
    metrics['characters'] += len(addition)
    return messages, metrics

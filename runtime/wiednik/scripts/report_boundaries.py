"""Literal report endings, derived from a hash-locked complete index snapshot."""
import hashlib
import json
import re
from search_chunks import report_owner


def requested_literal_ending(query):
    number = r'(?:nr\.?\s*)?(\d+)'
    person = r'(?:uczestnik|uczestniczka|autor|autorka)'
    patterns = (
        r'jakimi słowami '+person+r' raportu '+number+
        r' kończy (?:swoją )?(?:relację|wypowiedź|raport)',
        r'jakimi słowami kończy się raport '+number,
        r'jakimi słowami '+person+r' kończy (?:swój )?raport '+number,
        r'jakimi słowami kończy '+person+r' (?:swój )?raport '+number,
        r'jakimi słowami kończy '+person+r' raportu '+number+
        r' (?:swoją )?(?:relację|wypowiedź|raport)',
    )
    normalized = ' '.join(query.lower().strip().rstrip('?.!').split())
    for pattern in patterns:
        match = re.fullmatch(pattern, normalized)
        if match and int(match[1]) > 0:
            return int(match[1])
    return None


def document_position(chunk):
    """Order by physical page, vertical region, then split offset; never score/ID."""
    pages = chunk.get('book_page_numbers') or chunk.get('page_numbers')
    provenance = chunk.get('provenance') or []
    span = chunk.get('text_span') or {}
    if (not isinstance(pages, list) or not pages
            or any(type(page) is not int or page < 1 for page in pages)
            or not provenance or type(span.get('start')) is not int):
        raise ValueError('Missing report document-order metadata')
    top = (provenance[0].get('bbox_normalized') or {}).get('top')
    if not isinstance(top, (int, float)) or not 0 <= top <= 1:
        raise ValueError('Invalid report region position')
    return pages[0], top, span['start']


def literal_ending_selection(query, sources, catalog, index_path, index_sha256):
    """Return None for other intents; fail closed if the indexed ending is missing.

    The endpoint is the last primary text fragment assigned to this report in
    the supplied index, not a claim that every physical page was transcribed.
    Captions and other explicitly linked visual material are not narrative text.
    """
    number = requested_literal_ending(query)
    if number is None:
        return None
    raw = index_path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != index_sha256:
        raise ValueError('Report endpoint index checksum mismatch')
    chunks = [json.loads(line)['chunk'] for line in raw.decode('utf-8').splitlines() if line.strip()]
    report = [c for c in chunks if (c.get('report_context') or {}).get('number') == number]
    if not report:
        raise ValueError('Requested report absent from index')
    owners = {report_owner(c) for c in report}
    if len(owners) != 1 or not all(next(iter(owners))[1:]):
        raise ValueError('Ambiguous report owner')
    # Require the original report start as well as reviewed continuations.
    start = next(iter(owners))[-1]
    if not any(start in c.get('record_ids', []) and
               c.get('report_context', {}).get('assignment') != 'reviewed_cross_part_continuation'
               for c in report):
        raise ValueError('Original report start absent from index')
    narrative = [c for c in report if c.get('chunk_type') == 'text'
                 and not c.get('visual_associations')]
    if not narrative:
        raise ValueError('No indexed narrative for requested report')
    # Local page numbers from different parts cannot be compared without a book map.
    if len({c.get('source_id') for c in narrative}) > 1 and not all(
            c.get('book_page_numbers') and c.get('book_id') for c in narrative):
        raise ValueError('Cross-part ending requires merged-book page mapping')
    positions = [(document_position(c), c) for c in narrative]
    if len({position for position, _ in positions}) != len(positions):
        raise ValueError('Ambiguous report document order')
    endpoint = max(positions, key=lambda pair: pair[0])[1]
    matches = [s for s in sources if s['chunk_id'] == endpoint['chunk_id'] and s['chunk'] == endpoint]
    if len(matches) != 1:
        raise ValueError('Indexed report ending not retrieved; increase top-k')
    source = matches[0]
    entries = [e for e in catalog if e['source_id'] == source['source_id']]
    if not entries:
        raise ValueError('No evidence for indexed report ending')
    evidence = max(entries, key=lambda e: e['text_span']['end'])
    end = evidence['text_span']['end']
    if endpoint['text'][end:].strip() or endpoint['text'][
            evidence['text_span']['start']:end] != evidence['quote']:
        raise ValueError('Ending evidence is not an exact terminal quote')
    selection = {'direct_ids': [evidence['evidence_id']], 'context_ids': []}
    audit = {'method': 'literal-indexed-report-ending-v1', 'number': number,
             'endpoint_chunk_id': endpoint['chunk_id'],
             'endpoint_position': list(document_position(endpoint)),
             'index_sha256': index_sha256,
             'scope': 'last indexed primary narrative quote; not visual content'}
    return selection, audit

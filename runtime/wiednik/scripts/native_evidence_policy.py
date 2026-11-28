"""Opt-in native PDF checks; preserve catalog IDs, literal spans and raw model output."""
from copy import deepcopy
import re
from grounded_evidence import validate_selection
from answer_question import MAX_CLAIMS


def refine_selection(query, sources, catalog, selection):
    validate_selection(selection, catalog)
    result = deepcopy(selection)
    audit = dict(version=2, original_selection=deepcopy(selection), added_ids=[],
                 year_context_ids=[], missing_requested_years=[], scope='explicit years and native block continuity; not semantic validation')
    lookup = {e['evidence_id']: e for e in catalog}
    source_map = {s['source_id']: s for s in sources}
    # This policy never modifies specialized tables, charts, diagrams or photos.
    def native(entry):
        c = source_map[entry['source_id']]['chunk']
        return c.get('chunk_type') == 'text' and c.get('quality', {}).get('content_status') == 'native_pdf_text'
    direct = [lookup[eid] for eid in result['direct_ids']]
    if not direct or not all(native(e) for e in direct):
        audit['applied'] = False
        return result, audit
    audit['applied'] = True
    requested = set(re.findall(r'(?<!\d)(?:19|20)\d{2}(?!\d)', query))
    # A range is not proof of an observation at every intermediate year.
    available = set(re.findall(r'(?<!\d)(?:19|20)\d{2}(?!\d)', ' '.join(e['quote'] for e in direct)))
    # A selected quote can refer to the preceding part of the SAME short
    # native block (e.g. 'W tym samym okresie'). Keep that literal date context
    # in context_ids, without promoting it to direct evidence or changing quotes.
    direct_sources = {e['source_id'] for e in direct}
    for entry in catalog:
        if not requested - available:
            break
        if entry['source_id'] not in direct_sources:
            continue
        chunk = source_map[entry['source_id']]['chunk']
        if len(chunk['text']) > 900 or not native(entry):
            continue
        years = set(re.findall(r'(?<!\d)(?:19|20)\d{2}(?!\d)', entry['quote']))
        if not years & (requested - available):
            continue
        eid = entry['evidence_id']
        if eid not in result['direct_ids']:
            if eid not in result['context_ids']:
                result['context_ids'].append(eid)
            audit['year_context_ids'].append(eid)
        available.update(years)
    missing = sorted(requested - available)
    if missing:
        audit['missing_requested_years'] = missing
        result['context_ids'] = list(dict.fromkeys(result['direct_ids'] + result['context_ids']))
        result['direct_ids'] = []
        return result, audit
    for entry in direct:
        chunk = source_map[entry['source_id']]['chunk']
        # Only complete short native blocks, preserving the existing evidence catalog.
        # Include subsequent sentence(s) in the same block as explanatory context.
        if len(chunk['text']) > 900 or re.search(r'[.!?][”»\"]?$', entry['quote'].rstrip()):
            continue
        following = [e['evidence_id'] for e in catalog
                     if e['source_id'] == entry['source_id']
                     and e.get('text_span', {}).get('start', -1) >= entry['text_span']['end']]
        added = [eid for eid in following if eid not in result['direct_ids']]
        if len(result['direct_ids']) + len(added) > MAX_CLAIMS:
            audit['completion_skipped_claim_limit'] = True
            continue
        result['direct_ids'].extend(added)
        audit['added_ids'].extend(added)
    result['context_ids'] = [eid for eid in result['context_ids'] if eid not in result['direct_ids']]
    validate_selection(result, catalog)
    return result, audit

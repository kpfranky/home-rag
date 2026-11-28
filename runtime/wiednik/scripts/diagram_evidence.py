"""Literal diagram evidence, typed connections and mandatory interpretation notes."""
import re

from build_reviewed_chart_data import encode, sha
from build_reviewed_diagram_data import validate_graph
from chart_evidence import requested_chart

SEGMENTS = {'directed': 'transformation_as_drawn', 'comparative': 'comparison_as_drawn'}


def labels(record):
    return {n['node_id']: n['label']+(' '+n['secondary_label'] if n.get('secondary_label') else '')
            for n in record['nodes']}


def diagram_lines(record, segment):
    if segment not in SEGMENTS:
        raise ValueError('Unknown diagram segment')
    names = labels(record); edges = [e for e in record['relations'] if e['relation_type'] == SEGMENTS[segment]]
    touched = {e[k] for e in edges for k in ('source', 'target')}
    result = [('caption', record['caption_transcription'])]
    result += [('node:'+n['node_id'], 'Element: '+names[n['node_id']]) for n in record['nodes'] if n['node_id'] in touched]
    for edge in edges:
        prefix, arrow = ('Połączenie skierowane na rysunku: ', ' → ') if segment == 'directed' else (
            'Porównanie na rysunku (groty w obu kierunkach): ', ' ↔ ')
        text = prefix+names[edge['source']]+arrow+names[edge['target']]+'; podpis: '+'; '.join(edge['labels'])
        result.append(('relation:'+edge['relation_id'], text))
    if any(not text or len(text)>320 for _,text in result):
        raise ValueError('Diagram evidence line too long or empty')
    return result


def diagram_text(record, segment):
    return '\n'.join(text for _,text in diagram_lines(record, segment))


def validate_diagram(chunk):
    context = chunk.get('diagram_context')
    if context is None:
        return None
    if chunk.get('chart_context') is not None:
        raise ValueError('A chunk cannot be a chart and a diagram')
    record = context['record']; validate_graph(record)
    if (type(context.get('number')) is not int or context['number']<1
            or record.get('label')!=f"Wykres {context['number']}"
            or record.get('schema_name') != 'home-rag-reviewed-diagram-data' or record.get('schema_version') != 1
            or record.get('scientific_validation') != 'not_performed'
            or record.get('molecular_structures_interpreted') is not False
            or record.get('human_verified') is not False
            or record.get('transcription_status') != 'assistant_visual_review'
            or context.get('record_sha256') != sha(encode(record))
            or context.get('number') != requested_chart(record['label'])
            or context.get('visual_id') != record['visual_id']
            or chunk.get('text') != diagram_text(record, context['segment'])
            or chunk.get('chunk_type') != 'text' or chunk.get('book_id') != record['book_id']
            or chunk.get('book_page_numbers') != [record['book_pdf_page']]
            or chunk.get('page_numbers') != record['local_pdf_pages']
            or chunk.get('source_id') != record['source_part_id']):
        raise ValueError('Diagram transcription, provenance or context mismatch')
    return context


def diagram_catalog(source):
    context = validate_diagram(source['chunk'])
    if context is None:
        return None
    result = []; offset = 0
    for key,text in diagram_lines(context['record'], context['segment']):
        result.append(dict(evidence_id=f"{source['source_id']}:D:{key}", source_id=source['source_id'],
            quote=text, text_span=dict(start=offset,end=offset+len(text))))
        offset += len(text)+1
    return result


def structured_diagram_answer(query, sources):
    number = requested_chart(query)
    if number is None or not re.search(r'\b(?:podaj|przytocz|wypisz|pokaż|wymień)\b',query,re.I):
        return None
    if re.search(r'\b(?:dlaczego|czy|skuteczn|przyczyn|zalec|powin|dawkowa|wzor\w*|wzór|wzory)',query,re.I):
        return None
    mode = None
    if re.search(r'\bporównawcz\w*\b',query,re.I): mode = 'comparative'
    elif re.search(r'\bskierowan\w*\b',query,re.I): mode = 'directed'
    elif re.search(r'\b(?:nazwy|elementy|węzły)\b',query,re.I): mode = 'nodes'
    elif (re.search(r'\b(?:wszystkie|pełną|pełne|całą|cały)\b',query,re.I)
            and re.search(r'\b(?:dane|transkrypcję|połączenia|relacje)\b',query,re.I)): mode = 'all'
    if mode is None:
        return None
    matched = [s for s in sources if (validate_diagram(s['chunk']) or {}).get('number') == number]
    if not matched:
        return None
    contexts = [s['chunk']['diagram_context'] for s in matched]
    if len({(c['record']['book_id'],c['visual_id'],c['record_sha256']) for c in contexts}) != 1:
        raise ValueError('Ambiguous or inconsistent diagram records')
    segments = [c['segment'] for c in contexts]
    if len(segments) != len(set(segments)):
        raise ValueError('Duplicate diagram segment')
    needed = set(SEGMENTS) if mode in ('all','nodes') else {mode}
    if not needed <= set(segments):
        raise ValueError('Incomplete diagram retrieval; increase top-k to at least 2')
    claims = []; seen = set()
    for source in sorted(matched,key=lambda s:list(SEGMENTS).index(s['chunk']['diagram_context']['segment'])):
        segment = source['chunk']['diagram_context']['segment']
        for entry in diagram_catalog(source):
            key = entry['evidence_id'].split(':D:',1)[1]
            include = mode == 'all' or (mode == 'nodes' and key.startswith('node:')) or (
                mode in SEGMENTS and segment == mode and key.startswith('relation:'))
            if not include or key in seen: continue
            seen.add(key)
            claims.append(dict(text='Według transkrypcji diagramu: „'+entry['quote']+'”',
                evidence=[dict(source_id=source['source_id'],quote=entry['quote'])]))
    return dict(answerable=bool(claims),claims=claims)


def diagram_annotations(answer,sources):
    lookup={s['source_id']:s for s in sources}; used={}
    for claim in answer['claims']:
        for evidence in claim['evidence']:
            source=lookup[evidence['source_id']]; context=validate_diagram(source['chunk'])
            if context is not None:
                key=(context['record']['book_id'],context['visual_id'])
                group=used.setdefault(key,dict(record=context['record'],source_ids=[],relation_ids=set()))
                if source['source_id'] not in group['source_ids']:group['source_ids'].append(source['source_id'])
                for eid,text in diagram_lines(context['record'],context['segment']):
                    if eid.startswith('relation:') and text in evidence['quote']:
                        group['relation_ids'].add(eid.split(':',1)[1])
    result=[]
    for group in used.values():
        record=group['record']; selected=group['relation_ids']
        for note in record['review_notes']:
            if note['relation_ids'] and not selected.intersection(note['relation_ids']):continue
            result.append(dict(visual_id=record['visual_id'],book_pdf_page=record['book_pdf_page'],
                label=record['label'],source_ids=group['source_ids'],code=note['code'],text=note['text'],
                note_basis='assistant_visual_review_not_verbatim_book_quote'))
        result.append(dict(visual_id=record['visual_id'],book_pdf_page=record['book_pdf_page'],
            label=record['label'],source_ids=group['source_ids'],code='INTERPRETATION_SCOPE',
            text='Odpowiedź odtwarza nazwy, podpisy i połączenia na rysunku. Nie zweryfikowano poprawności biochemicznej ani wzorów strukturalnych.',
            note_basis='interpretation_scope'))
    return result


def render_diagram_annotations(items):
    if not items:return ''
    lines=['Uwagi do diagramu (zakres interpretacji i notatki przeglądu, nie cytaty z książki):']
    for item in items:
        refs=' '.join('['+sid+']' for sid in item['source_ids'])
        lines.append(f"{item['label']}, strona {item['book_pdf_page']}: {item['text']} {refs}")
    return '\n\n'+'\n\n'.join(lines)

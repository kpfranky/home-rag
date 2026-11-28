"""Typed photographic evidence: original text and derived descriptions never share a basis."""
from copy import deepcopy
import re

from build_reviewed_chart_data import encode,sha
from build_reviewed_photo_data import validate_photo

PREFIXES={
    'caption':'Według podpisu fotografii',
    'case':'Według relacji w książce (informacje niezweryfikowane niezależnie)',
    'interpretation':'Według uzgodnionego opisu interpretacyjnego (nie cytat z książki)',
    'observation':'Według przeglądu obrazu przez asystenta (nie cytat z książki)',
}


def requested_photo(query):
    numbers={int(n) for n in re.findall(r'\b(?:zdjęci(?:e|a|u|em|ach)|fotografi(?:a|i|ę|ą))\s+(?:nr\.?\s*)?(\d+)\b',query or '',re.I)}
    if len(numbers)>1:raise ValueError('Ask about one numbered photograph at a time')
    if numbers and min(numbers)<1:raise ValueError('Photo number must be positive')
    return next(iter(numbers),None)


def spans(text,limit=300):
    """Contiguous literal quotes with offsets; split at punctuation or whitespace, never rewrite."""
    start=0
    while start<len(text):
        while start<len(text) and text[start].isspace():start+=1
        if start==len(text):break
        end=min(start+limit,len(text))
        if end<len(text):
            matches=list(re.finditer(r'[.!?;](?=\s)',text[start:end]))
            cut=start+matches[-1].end() if matches else text.rfind(' ',start,end)
            if cut<=start:raise ValueError('Photo evidence contains an unsplittable long word')
            end=cut
        while end>start and text[end-1].isspace():end-=1
        yield start,end
        start=end


def fragments(record):
    validate_photo(record)
    result=[]
    def add(basis,key,text,page,local,origin):
        # Every fragment is also one evidence quote, <=300 characters.
        for i,(left,right) in enumerate(spans(text)):
            result.append(dict(segment=f'{basis}:{key}:{i}',basis=basis,text=text[left:right],
                book_pdf_page=page,local_pdf_page=local,origin=deepcopy(origin)))
    page=record['book_pdf_page'];local=record['local_pdf_pages'][0]
    add('caption','caption',record['caption_transcription'],page,local,record['source_page'])
    for i,link in enumerate(record.get('context_links',[])):
        add('case',str(i),link['text'],link['book_pdf_page'],link.get('local_pdf_page',link['book_pdf_page']),
            dict(block_id=link['block_id'],source_document=link['source_document'],
                 source_document_sha256=link['source_document_sha256'],source_page=link.get('source_page')))
    add('interpretation','description',record['rag_description']['text'],page,local,record['source_page'])
    for panel in record['panels']:
        for i,text in enumerate(panel['observations']):
            add('observation',panel['panel_id']+':'+str(i),text,page,local,
                dict(source_page=record['source_page'],region=panel['bbox_normalized']))
    return result


def validate_photo_chunk(chunk):
    c=chunk.get('photo_context')
    if c is None:return None
    r=c['record'];validate_photo(r)
    candidates=[f for f in fragments(r) if f['segment']==c['segment']]
    if (len(candidates)!=1 or c.get('record_sha256')!=sha(encode(r))
            or r.get('schema_name')!='home-rag-reviewed-photo-data' or r.get('schema_version')!=1
            or r.get('human_verified') is not False or r.get('observations_basis')!='assistant_visual_review'
            or c.get('number')!=requested_photo(r['label']) or c.get('visual_id')!=r['visual_id']
            or chunk.get('chart_context') is not None or chunk.get('diagram_context') is not None
            or chunk.get('report_context') is not None
            or chunk.get('book_id')!=r['book_id'] or chunk.get('source_id')!=r['source_part_id']
            or chunk.get('chunk_type')!='text'):
        raise ValueError('Invalid photo identity, attribution or record checksum')
    f=candidates[0]
    if (chunk.get('text')!=f['text'] or c.get('basis')!=f['basis']
            or chunk.get('book_page_numbers')!=[f['book_pdf_page']]
            or chunk.get('page_numbers')!=[f['local_pdf_page']]
            or c.get('origin')!=f['origin']):
        raise ValueError('Photo fragment text, basis or provenance mismatch')
    return c


def photo_catalog(source):
    c=validate_photo_chunk(source['chunk'])
    if c is None:return None
    text=source['chunk']['text']
    return [dict(evidence_id=source['source_id']+':P:'+c['segment'],source_id=source['source_id'],
                 quote=text,text_span=dict(start=0,end=len(text)))]


def photo_mode(query):
    if requested_photo(query) is None:return None
    # Questions about cause/efficacy must go through evidence selection, not a canned description.
    if re.search(r'\b(?:czy|dlaczego|skuteczn\w*|dowodzi|zalec\w*)\b',query,re.I):return None
    if re.search(r'\bpodpis\w*\b',query,re.I):return 'caption'
    if re.search(r'\b(?:kontekst\w*|relacj\w*)\b',query,re.I) and re.search(r'\b(?:podaj|przytocz|pokaż)\b',query,re.I):return 'case'
    if re.search(r'\bobserwacj\w*\b',query,re.I):return 'observation'
    if re.search(r'\b(?:opisz|opis\w*|przedstawia|pokazuje|interpretacj\w*)\b',query,re.I):return 'interpretation'
    return None


def photo_claims_attributed(answer,sources):
    """Enforce attribution in code also for model-selected photo evidence."""
    result=deepcopy(answer);lookup={s['source_id']:s for s in sources}
    for claim in result['claims']:
        contexts=[validate_photo_chunk(lookup[e['source_id']]['chunk']) for e in claim['evidence']]
        if any(contexts):
            if len(claim['evidence'])!=1 or contexts[0] is None:
                raise ValueError('Photo claims require one exact, typed evidence fragment')
            claim['text']=PREFIXES[contexts[0]['basis']]+': „'+claim['evidence'][0]['quote']+'”'
    return result


def structured_photo_answer(query,sources):
    mode=photo_mode(query)
    if mode is None:return None
    number=requested_photo(query)
    matches=[s for s in sources if (validate_photo_chunk(s['chunk']) or {}).get('number')==number]
    if not matches:return None
    contexts=[s['chunk']['photo_context'] for s in matches]
    if len({(c['record']['book_id'],c['visual_id'],c['record_sha256']) for c in contexts})!=1:
        raise ValueError('Ambiguous or inconsistent photo records')
    needed=[f['segment'] for f in fragments(contexts[0]['record']) if f['basis']==mode]
    if not needed:return None
    selected=[s for s in matches if s['chunk']['photo_context']['basis']==mode]
    segments=[s['chunk']['photo_context']['segment'] for s in selected]
    if len(segments)!=len(set(segments)) or set(segments)!=set(needed):
        raise ValueError('Incomplete photo evidence; increase --top-k or request a narrower photo scope')
    lookup={s['chunk']['photo_context']['segment']:s for s in selected}
    claims=[dict(text='',evidence=[dict(source_id=lookup[k]['source_id'],quote=lookup[k]['chunk']['text'])]) for k in needed]
    return photo_claims_attributed(dict(answerable=True,claims=claims),sources)


def photo_annotations(answer,sources):
    lookup={s['source_id']:s for s in sources};groups={}
    for claim in answer['claims']:
        for e in claim['evidence']:
            c=validate_photo_chunk(lookup[e['source_id']]['chunk'])
            if c is None:continue
            key=(c['record']['book_id'],c['visual_id'])
            group=groups.setdefault(key,dict(record=c['record'],source_ids=[]))
            if e['source_id'] not in group['source_ids']:group['source_ids'].append(e['source_id'])
    return [dict(visual_id=g['record']['visual_id'],label=g['record']['label'],
        book_pdf_page=g['record']['book_pdf_page'],source_ids=g['source_ids'],
        text='Podpis i relacja przypadku są informacjami z książki; opis interpretacyjny i obserwacje są opracowaniem przeglądu, nie cytatami z książki. Nie zweryfikowano niezależnie rozpoznania, przebiegu przypadku ani skuteczności preparatu.',
        review_notes=deepcopy(g['record']['review_notes'])) for g in groups.values()]


def render_photo_annotations(items):
    if not items:return ''
    lines=['Uwagi do fotografii (opracowanie przeglądu, nie cytaty z książki):']
    for item in items:
        refs=' '.join('['+s+']' for s in item['source_ids'])
        lines.append(item['label']+', strona '+str(item['book_pdf_page'])+': '+item['text']+' '+refs)
        lines += [note+' '+refs for note in item['review_notes']]
    return '\n\n'+'\n\n'.join(lines)

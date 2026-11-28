"""Compact Polish presentation of already validated evidence, without an LLM rewrite."""
from collections import OrderedDict
import re

from source_citations import citation_for
from chart_evidence import annotations,render_annotations
from diagram_evidence import diagram_annotations,render_diagram_annotations
from photo_evidence import validate_photo_chunk,PREFIXES

VERSION=1
NO_ANSWER='Brak odpowiedzi w dostarczonych źródłach.'
PHOTO_LEADS={
    'caption':'Podpis fotografii',
    'case':'Relacja w książce (twierdzenia źródła)',
    'interpretation':'Opis interpretacyjny — opracowanie na podstawie książki i obrazu',
    'observation':'Obserwacje obrazu — opracowanie asystenta',
}


def refs(ids):
    return ' '.join('['+sid+']' for sid in dict.fromkeys(ids))


def literal_claim(claim,prefix):
    """Only unwrap a known exact formatter, never strip arbitrary model prose."""
    if len(claim['evidence'])!=1:return None
    quote=claim['evidence'][0]['quote']
    return quote if claim['text']==prefix+': „'+quote+'”' else None


def compact_body(answer,sources):
    lookup={s['source_id']:s for s in sources};blocks=[]
    for claim in answer['claims']:
        ids=list(dict.fromkeys(e['source_id'] for e in claim['evidence']))
        source=lookup[ids[0]];chunk=source['chunk'];kind='prose';key=None;quote=None;label=None
        photo=validate_photo_chunk(chunk)
        if photo and len(ids)==1:
            quote=literal_claim(claim,PREFIXES[photo['basis']])
            if quote is not None:
                kind='photo';key=(photo['record']['book_id'],photo['visual_id'],photo['basis'])
                label=photo['record']['label']+' — '+PHOTO_LEADS[photo['basis']]
        elif chunk.get('chart_context'):
            quote=literal_claim(claim,'Według transkrypcji wykresu')
            if quote is not None:
                kind='chart';ctx=chunk['chart_context'];key=(chunk['book_id'],ctx['visual_id'])
                label=ctx['record']['caption_transcription']
        elif chunk.get('diagram_context'):
            quote=literal_claim(claim,'Według transkrypcji diagramu')
            if quote is not None:
                kind='diagram';ctx=chunk['diagram_context'];key=(chunk['book_id'],ctx['visual_id'])
                label=ctx['record']['caption_transcription']
        if kind=='prose':
            quote=literal_claim(claim,'Według fragmentu')
            if quote is not None:
                kind='quotation';key=(chunk.get('book_id'),chunk['source_id'],(chunk.get('report_context') or {}).get('number'),tuple(chunk.get('section_path') or []))
                label='Według przytoczonych fragmentów:'
        if kind=='prose':
            match=re.fullmatch(r'Według tabeli, wiersz „([^”]+)”: (.+?) — (.+)\.',claim['text'])
            if match and chunk.get('chunk_type')=='table':
                kind='table';key=(chunk.get('book_id'),chunk['source_id'],chunk['chunk_id'],match[1]);label=match[1]
                quote=(match[2],match[3])
        if kind=='prose':
            # Free model prose and ordinary original quotations are kept exactly.
            blocks.append(dict(kind=kind,key=None,label=None,items=[(claim['text'],ids)],source=source))
        elif blocks and blocks[-1]['kind']==kind and blocks[-1]['key']==key:
            blocks[-1]['items'].append((quote,ids))
        else:blocks.append(dict(kind=kind,key=key,label=label,items=[(quote,ids)],source=source))
    result=[]
    for block in blocks:
        kind=block['kind'];items=block['items'];all_ids=[sid for _,ids in items for sid in ids]
        if kind=='prose':result.append(items[0][0]+' '+refs(items[0][1]));continue
        if kind=='quotation':
            result.append(block['label']+'\n\n'+'\n\n'.join('„'+text+'” '+refs(ids) for text,ids in items));continue
        if kind=='photo':
            basis=block['key'][-1]
            if basis in ('interpretation','observation'):
                # Exact fragments remain ordered as in the validated answer.
                body=' '.join(text for text,_ in items)+' '+refs(all_ids)
            else:
                body='\n\n'.join('„'+text+'” '+refs(ids) for text,ids in items)
            result.append(block['label']+'\n\n'+body);continue
        if kind=='table':
            escape=lambda x:x.replace('|','\\|').replace('\n',' ')
            rows=['| Wynik | Wartość | Źródło |','| --- | --- | --- |']
            rows += ['| '+escape(text[0])+' | '+escape(text[1])+' | '+refs(ids)+' |' for text,ids in items]
            result.append(block['label']+'\n\n'+'\n'.join(rows));continue
        rendered=[]
        for text,ids in items:
            # Caption and its identical total are already visible once in the title.
            if text==block['label']:continue
            if kind=='chart' and text.startswith('Liczba ogółem: '):
                total=text.removeprefix('Liczba ogółem: ')
                if re.search(r'\bogółem\s+'+re.escape(total)+r'\b',block['label'],re.I):continue
            rendered.append('- '+text+' '+refs(ids))
        result.append(block['label']+' '+refs(all_ids)+('\n\n'+'\n'.join(rendered) if rendered else ''))
    return '\n\n'.join(result)


def compact_sources(answer,sources):
    lookup={s['source_id']:s for s in sources};used=list(dict.fromkeys(
        e['source_id'] for c in answer['claims'] for e in c['evidence']))
    groups=OrderedDict()
    for sid in used:
        source=lookup[sid];citation=citation_for(source);photo=source['chunk'].get('photo_context')
        basis=photo['basis'] if photo else None
        page_text=', '.join(str(p) for p in citation['pdf_pages'])
        where='s. '+page_text+(' scalonego PDF' if citation['page_basis']=='merged_pdf' else ' PDF części')
        label=citation['document_title']+', '+where
        if basis:
            names={'caption':'podpis','case':'relacja przypadku','interpretation':'opis interpretacyjny','observation':'obserwacja obrazu'}
            label+=' — '+citation['figure_label']+', '+names[basis]
            if basis=='case' and citation.get('photograph_pdf_page') not in citation['pdf_pages']:
                label+='; fotografia: s. '+str(citation['photograph_pdf_page'])
            if basis=='interpretation' and citation.get('context_pdf_pages'):
                label+='; kontekst: s. '+', '.join(map(str,citation['context_pdf_pages']))
        if citation.get('report_number'):label+='; raport '+str(citation['report_number'])
        # Book identity prevents accidental coalescing of different editions/books.
        key=(citation.get('book_id'),citation['document_title'],tuple(citation['pdf_pages']),basis,label)
        groups.setdefault(key,dict(label=label,ids=[]))['ids'].append(sid)
    labels={g['label'] for g in groups.values()}
    duplicates={label for label in labels if sum(g['label']==label for g in groups.values())>1}
    lines=[]
    for key,group in groups.items():
        label=group['label']
        if label in duplicates:label+=' ('+str(key[0] or 'źródło bez identyfikatora książki')+')'
        lines.append(refs(group['ids'])+' '+label)
    return 'Źródła:\n\n'+'\n'.join(lines)


def compact_photo_notes(answer,sources):
    lookup={s['source_id']:s for s in sources};groups=OrderedDict()
    for claim in answer['claims']:
        for evidence in claim['evidence']:
            c=validate_photo_chunk(lookup[evidence['source_id']]['chunk'])
            if c:
                key=(c['record']['book_id'],c['visual_id'])
                g=groups.setdefault(key,dict(record=c['record'],bases=set(),ids=[]))
                g['bases'].add(c['basis']);g['ids'].append(evidence['source_id'])
    notes=[]
    for g in groups.values():
        record=g['record'];texts=[]
        if g['bases']-{'interpretation'}:
            texts.append('Fotografia i relacja nie stanowią niezależnego potwierdzenia rozpoznania ani skuteczności preparatu.')
        if 'case' in g['bases'] and record.get('case_timeline'):
            texts.append('Miesiąc dotyczy wcześniejszego leczenia szpitalnego, a dwa tygodnie — zwykłego wyprzedzenia przygotowania maści. Nie podano czasu jej stosowania.')
        if 'case' in g['bases'] and record.get('comparison_details'):
            texts.append('To porównanie obszarów jednego zdjęcia. Nie podano dokładnego czasu stosowania miejscowego.')
        if texts:notes.append(record['label']+': '+' '.join(texts)+' '+refs(g['ids']))
    return '\n\n'.join(notes)


def render_compact(answer,sources,query=''):
    if not answer['answerable']:return NO_ANSWER
    # Keep all selected chart discrepancy and diagram scope notes: presentation
    # cannot silently hide source conflicts or change comparison into reaction.
    chart=render_annotations(annotations(answer,sources,query)).strip()
    diagram=render_diagram_annotations(diagram_annotations(answer,sources)).strip()
    photo=compact_photo_notes(answer,sources)
    body=compact_body(answer,sources)
    notes='\n\n'.join(n for n in (chart,diagram,photo) if n)
    return '\n\n'.join(x for x in (body,compact_sources(answer,sources),notes) if x)

"""Explicit citation metadata for merged books and legacy source-part indexes."""
from copy import deepcopy


def citation_for(source):
    chunk = source['chunk']
    local = chunk['page_numbers']
    citation = {
        'source_id': source['source_id'], 'chunk_id': source['chunk_id'],
        'part_source_id': chunk['source_id'], 'local_pdf_pages': deepcopy(local),
        'printed_page_labels': deepcopy(chunk.get('printed_page_labels') or []),
        'printed_page_label_status': chunk.get('printed_page_label_status', 'unverified_ocr'),
        'section_path': deepcopy(chunk.get('section_path') or []),
        'visual_associations': deepcopy(chunk.get('visual_associations') or []),
    }
    book_fields = ('book_id', 'book_title', 'book_page_numbers')
    if any(key in chunk for key in book_fields):
        pages = chunk.get('book_page_numbers')
        if (not isinstance(chunk.get('book_id'), str) or not chunk['book_id'].strip()
                or not isinstance(chunk.get('book_title'), str) or not chunk['book_title'].strip()
                or not isinstance(pages, list) or len(pages) != len(local)
                or not pages or any(type(p) is not int or p < 1 for p in pages)):
            raise ValueError('Incomplete or invalid merged-book citation metadata')
        citation.update(book_id=chunk['book_id'], document_title=chunk['book_title'],
                        pdf_pages=deepcopy(pages), page_basis='merged_pdf',
                        book_scan_path=chunk.get('book_scan_path'),
                        book_scan_sha256=chunk.get('book_scan_sha256'))
    else:
        citation.update(document_title=chunk['source_id'], pdf_pages=deepcopy(local),
                        page_basis='source_part_pdf')
    if chunk.get('photo_context'):
        from photo_evidence import validate_photo_chunk
        photo=validate_photo_chunk(chunk)
        citation.update(visual_id=photo['visual_id'],figure_label=photo['record']['label'],
            quote_basis='reviewed_photo_'+photo['basis'],photo_segment=photo['segment'],
            source_origin=deepcopy(photo['origin']),photograph_pdf_page=photo['record']['book_pdf_page'],
            report_links=deepcopy(photo['record'].get('report_links',[])),
            context_pdf_pages=sorted({link['book_pdf_page'] for link in photo['record'].get('context_links',[])}),
            context_source_origins=[{key:deepcopy(link.get(key)) for key in ('block_id','book_pdf_page','local_pdf_page',
                'source_document','source_document_sha256','verification')} for link in photo['record'].get('context_links',[])])
    if chunk.get('diagram_context'):
        from diagram_evidence import validate_diagram
        diagram = validate_diagram(chunk)
        citation.update(visual_id=diagram['visual_id'], figure_label=diagram['record']['label'],
                        quote_basis='reviewed_diagram_transcription',
                        diagram_segment=diagram['segment'],
                        source_page_asset=deepcopy(diagram['record']['source_page']))
    if chunk.get('chart_context'):
        from chart_evidence import validate_chart
        chart = validate_chart(chunk)
        citation.update(visual_id=chart['visual_id'], figure_label=chart['record']['label'],
                        quote_basis='reviewed_chart_transcription',
                        source_page_asset=deepcopy(chart['record']['source_page']))
    context = chunk.get('report_context') or {}
    if context.get('number') is not None:
        if type(context['number']) is not int or context['number'] < 1:
            raise ValueError('Invalid report number in citation metadata')
        citation['report_number'] = context['number']
    return citation


def answer_citations(answer, sources):
    """Only sources actually cited by claims, in first-use order."""
    lookup = {s['source_id']: s for s in sources}
    used = list(dict.fromkeys(e['source_id'] for c in answer['claims'] for e in c['evidence']))
    return [citation_for(lookup[sid]) for sid in used]


def model_source_context(source):
    """Small structural hints; no file paths, review prose or image interpretation."""
    chunk = source['chunk']
    result = {'source_id': source['source_id'],
              'section_path': deepcopy(chunk.get('section_path') or []),
              'chunk_type': chunk.get('chunk_type')}
    if chunk.get('book_id'):
        citation_for(source)  # reject incomplete page metadata before prompting
        result.update(book_id=chunk['book_id'], book_title=chunk['book_title'],
                      book_pdf_pages=deepcopy(chunk['book_page_numbers']),
                      source_part_id=chunk['source_id'],
                      local_pdf_pages=deepcopy(chunk['page_numbers']))
    if chunk.get('report_context'):
        result['report_number'] = chunk['report_context']['number']
    if chunk.get('chart_context'):
        result.update(chart_number=chunk['chart_context']['number'],
                      quote_basis='reviewed_chart_transcription')
    if chunk.get('diagram_context'):
        diagram = chunk['diagram_context']
        result.update(diagram_number=diagram['number'],diagram_segment=diagram['segment'],
                      quote_basis='reviewed_diagram_transcription',
                      scientific_validation='not_performed',molecular_structures_interpreted=False)
    if chunk.get('photo_context'):
        photo=chunk['photo_context']
        result.update(photo_number=photo['number'],photo_basis=photo['basis'],
            quote_basis='reviewed_photo_'+photo['basis'],independent_fact_verification=False)
    if chunk.get('visual_associations'):
        result['visual_references'] = [{key: deepcopy(link.get(key)) for key in (
            'figure_label', 'report_number', 'picture_page_numbers',
            'report_page_numbers', 'visual_interpretation')}
            for link in chunk['visual_associations']]
    return result

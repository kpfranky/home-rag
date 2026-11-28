"""Keep author captions separate from neutral image observations in a pinned photo review."""
import argparse
from copy import deepcopy
import json
import re
from pathlib import Path

from build_reviewed_chart_data import encode,inside,sha


def box(value):
    if (not isinstance(value,dict) or set(value)!={'left','top','right','bottom'}
            or any(type(v) not in (int,float) for v in value.values())
            or not 0<=value['left']<value['right']<=1
            or not 0<=value['top']<value['bottom']<=1):
        raise ValueError('Invalid page region')


def validate_photo(photo):
    box(photo['photo_bbox_normalized'])
    if not isinstance(photo['caption_transcription'],str) or not photo['caption_transcription'].startswith(photo['label']+' '):
        raise ValueError('Missing or mismatched photo caption')
    panels=photo['panels'];ids=[p['panel_id'] for p in panels]
    if not panels or len(ids)!=len(set(ids)) or any(not isinstance(v,str) or not v.strip() for v in ids):
        raise ValueError('Empty panels or duplicate panel identity')
    parent=photo['photo_bbox_normalized']
    for panel in panels:
        box(panel['bbox_normalized']);region=panel['bbox_normalized']
        if (not isinstance(panel.get('position'),str) or not panel['position'].strip()
                or not isinstance(panel.get('observations'),list) or not panel['observations']
                or any(not isinstance(t,str) or not t.strip() for t in panel['observations'])
                or not parent['left']<=region['left']<region['right']<=parent['right']
                or not parent['top']<=region['top']<region['bottom']<=parent['bottom']):
            raise ValueError('Panel outside photo region or missing visual observations')
    expected=dict(caption_claims_basis='author_caption_not_independently_verified',chronology='not_established',
        same_subject_verified=False,diagnosis_from_image='not_attempted',treatment_efficacy_from_image='not_assessed')
    chronology=photo['interpretation_policy'].get('chronology')
    if chronology=='inferred_from_caption_and_layout':
        expected['chronology']=chronology
        details=photo.get('chronology_details')
        if details!=dict(basis='caption_and_layout',status='inferred_not_explicitly_labelled',
                panels=dict(upper='suggested_before',lower='suggested_after'),
                time_between_images=None,treatment_duration=None):
            raise ValueError('Inferred chronology requires explicit basis, tentative roles and unknown times')
        if {p['panel_id'] for p in panels}!={'upper','lower'}:
            raise ValueError('Inferred chronology does not match panel identities')
    elif chronology=='sequence_explicit_in_caption':
        expected['chronology']=chronology
        details=photo.get('chronology_details')
        order=dict(upper_left=1,upper_right=2,lower_left=3,lower_right=4)
        if (details!=dict(basis='caption_explicit_reading_order',
                status='author_described_sequence_not_independently_verified',panels=order,
                time_between_images=None,treatment_duration=None)
                or [p['panel_id'] for p in panels]!=list(order)
                or 'Od lewej do prawej, od góry do dołu' not in photo['caption_transcription']):
            raise ValueError('Caption order must match four panels with unknown time intervals')
    elif chronology=='follow_up_timepoints_explicit_in_caption':
        expected['chronology']=chronology
        details=dict(basis='caption_explicit_timepoints',status='author_reported_follow_up_timepoints',
            panels=dict(upper=dict(value=3,unit='weeks',source_phrase='po trzech tygodniach'),
                        lower=dict(value=3,unit='months',source_phrase='po trzech miesiącach')),
            baseline_before_treatment_present=False,time_between_images=None,total_treatment_duration=None)
        if (photo.get('chronology_details')!=details or [p['panel_id'] for p in panels]!=['upper','lower']
                or any(v['source_phrase'] not in photo['caption_transcription'] for v in details['panels'].values())):
            raise ValueError('Follow-up timepoints must match caption; no untreated baseline or exact interval')
    elif chronology=='single_image_comparison_not_time_sequence':
        expected['chronology']=chronology
        if (photo.get('chronology_details') is not None
                or photo['label']!='Zdjęcie 4' or photo['book_pdf_page']!=309
                or [p['panel_id'] for p in panels]!=['left_black','right_gray']
                or photo.get('comparison_details')!=dict(basis='participant_report_766',single_image=True,
                    regions=dict(left_black='not_topically_treated_as_reported',right_gray='topically_treated_as_reported'),
                    before_after_sequence=False)
                or photo.get('report_case')!=dict(basis='participant_account',report_number=766,
                    report_book_pdf_page=310,condition_as_reported='ospa wietrzna',illness_day_at_report=8,
                    difference_reported_on_day=5,oral_use_started_same_day_as_difference=True,
                    oral_amount_as_reported='5-10 kropli',topical_use_duration=None,
                    reported_changes=['możliwość spokojnego snu','ustąpienie depresji towarzyszącej ospie',
                                      'ustąpienie gorączki','powrót apetytu'])
                or len(photo.get('context_links',[]))!=1 or photo.get('rag_description') is None):
            raise ValueError('Single-image comparison requires reviewed region meanings and attributed report context')
    elif photo.get('chronology_details') is not None:
        raise ValueError('Chronology details conflict with interpretation policy')
    if chronology!='single_image_comparison_not_time_sequence' and any(k in photo for k in ('comparison_details','report_case')):
        raise ValueError('Report comparison metadata requires its reviewed comparison policy')
    description=photo.get('rag_description')
    if description is not None:
        if (not isinstance(description,dict) or set(description)!={'text','basis','wording_review','independent_fact_verification'}
                or not isinstance(description.get('text'),str) or not description['text'].strip()
                or description.get('basis') not in {'interpretation_of_caption_and_layout','interpretation_of_caption_context_and_layout'}
                or description.get('wording_review')!='user_accepted'
                or description.get('independent_fact_verification') is not False):
            raise ValueError('Invalid RAG description or unsupported fact-verification claim')
    if chronology in {'inferred_from_caption_and_layout','sequence_explicit_in_caption','follow_up_timepoints_explicit_in_caption'} and description is None:
        raise ValueError('Inferred chronology requires an attributed RAG description')
    if description and description['basis']=='interpretation_of_caption_context_and_layout' and not photo.get('context_links'):
        raise ValueError('Context-based description requires pinned source text')
    timeline=photo.get('case_timeline')
    if timeline is not None and (not photo.get('context_links') or timeline!=dict(basis='author_account',
            previous_hospital_treatment_duration='miesiąc',usual_ointment_preparation_lead_time='co najmniej dwa tygodnie',
            usual_lead_time_observed_in_this_case=False,am_ointment_treatment_duration=None,time_between_images=None)):
        raise ValueError('Case timeline conflates prior treatment, preparation or unknown duration')
    summary=photo.get('case_summary')
    if summary is not None and (not photo.get('context_links') or summary!=dict(basis='author_account',
            age_as_reported=62,relationship_as_reported='przyjaciółka autorki',
            stated_purpose=['poprawa nastroju','poprawa apetytu'],
            additional_conditions_as_reported=['zaburzenia snu','uzależnienie od nikotyny'],
            first_reported_change=dict(value=3,unit='weeks',description='zmiany w wielkości wola'),
            dose=None,aggregate_chart_results_included=False)):
        raise ValueError('Case summary includes unsupported facts, dose or aggregate results')
    if photo['interpretation_policy']!=expected:
        raise ValueError('Unsupported photo interpretation policy')
    if not isinstance(photo['review_notes'],list) or not photo['review_notes'] or any(not isinstance(t,str) or not t.strip() for t in photo['review_notes']):
        raise ValueError('Missing review notes')


def build(root,registry_path,review_path,output_path):
    root=root.resolve();registry_file=inside(root,registry_path);review_file=inside(root,review_path)
    registry_raw=registry_file.read_bytes();review_raw=review_file.read_bytes()
    registry=json.loads(registry_raw);review=json.loads(review_raw)
    if (review.get('schema_name')!='home-rag-photo-review' or review.get('schema_version')!=1
            or review.get('verification')!='assistant_visual_review'
            or registry.get('schema_name')!='home-rag-visual-registry'
            or registry['book']['book_id']!=review['book_id'] or sha(registry_raw)!=review['registry_sha256']):
        raise ValueError('Invalid photo review identity or registry checksum')
    items={i['visual_id']:i for i in registry['items']};pages={p['book_pdf_page']:p for p in review['reviewed_pages']}
    if len(items)!=len(registry['items']) or len(pages)!=len(review['reviewed_pages']):
        raise ValueError('Duplicate visual or reviewed page')
    protected={registry_file,review_file}
    for page in pages.values():
        file=inside(root,page['path']);protected.add(file)
        if sha(file.read_bytes())!=page['sha256']:raise ValueError('Reviewed page checksum mismatch')
    documents={}
    for spec in review.get('context_documents',[]):
        if spec['document_id'] in documents:raise ValueError('Duplicate context document')
        file=inside(root,spec['path']);protected.add(file);raw=file.read_bytes();doc=json.loads(raw)
        if doc.get('source',{}).get('sha256')!=spec['source_sha256']:
            raise ValueError('Context document has a different OCR source')
        blocks={b['id']:b for b in doc['blocks']}
        if len(blocks)!=len(doc['blocks']):raise ValueError('Duplicate source block')
        documents[spec['document_id']]=(spec,file,sha(raw),blocks)
    records=[];seen=set()
    if not review['photos']:raise ValueError('Empty photo review')
    for photo in review['photos']:
        validate_photo(photo);vid=photo['visual_id'];item=items[vid];page=pages[photo['book_pdf_page']]
        if (vid in seen or sha(encode(item))!=photo['expected_item_sha256']
                or item.get('lifecycle','active')!='active' or item['kind']!='photo'
                or item['labels']!=[photo['label']] or item['book_pdf_pages']!=[photo['book_pdf_page']]
                or not any(a and a['path']==page['path'] and a['sha256']==page['sha256'] for a in item['page_assets'])):
            raise ValueError('Photo identity, scope or page mismatch')
        reviewed_region=item.get('reviewed_region')
        if reviewed_region and reviewed_region['bbox_normalized']!=photo['photo_bbox_normalized']:
            raise ValueError('Photo region differs from reviewed registry region')
        context=[];context_ids=set();anchor=False
        for link in photo.get('context_links',[]):
            spec,docfile,docsha,blocks=documents[link['document_id']];block=blocks[link['block_id']]
            identity=(link['document_id'],link['block_id'])
            report_comparison=photo['interpretation_policy']['chronology']=='single_image_comparison_not_time_sequence'
            if report_comparison:
                offset=photo['book_pdf_page']-item['local_pdf_pages'][0]
                if (link.get('local_pdf_page')!=10 or link['book_pdf_page']!=310 or offset!=300
                        or link['book_pdf_page']!=link['local_pdf_page']+offset
                        or link['block_id']!='#/texts/80'
                        or link['verification']!='user_confirmed_text_reference_and_pinned_source_text'
                        or not block['text'].startswith('Raport nr 766:')
                        or not any(r.get('report_number')==766 and r.get('book_report_pages')==[310]
                            and r.get('report_page_numbers')==[10] and r.get('book_picture_pages')==[309]
                            and r.get('verification')=='user_confirmed_text_reference'
                            for r in item.get('report_links',[]))):
                    raise ValueError('Report comparison conflicts with reviewed report ownership or full/local page mapping')
            if (identity in context_ids or sha(encode(block))!=link['expected_block_sha256']
                    or block.get('type')!='text' or block.get('page_numbers')!=[link['local_pdf_page'] if report_comparison else link['book_pdf_page']]
                    or (not report_comparison and link['book_pdf_page'] not in pages) or block.get('text')!=link['text']
                    or link['source_part_id']!=item['source_part_id']
                    or link['relation']!='describes_photo_case'
                    or (not report_comparison and link['verification']!='user_confirmed_text_reference_and_assistant_page_review')):
                raise ValueError('Changed, duplicate or mismatched linked source text')
            context_ids.add(identity)
            number=photo['label'].split()[-1]
            anchor=anchor or bool(re.search(r'na\s+zdjęciu\s+'+re.escape(number)+r'\b',block['text'],re.I))
            if report_comparison:
                anchor=bool(re.search(r'zdj\.\s*nr\s+4\b',block['text'],re.I))
            context.append(dict(**deepcopy(link),source_document=spec['path'],source_document_sha256=docsha,
                                source_page=deepcopy(pages.get(link['book_pdf_page']))))
        association=photo.get('association_review')
        if association is not None:
            expected_association=dict(basis='user_confirmed_case_reference_and_adjacent_pages',
                reference_is_numbered=False,source_phrase='efekty zostały uwiecznione na fotografii.',
                context_book_pdf_page=86,photo_book_pdf_page=85,verification='user_confirmed_text_reference')
            if (association!=expected_association or photo['book_pdf_page']!=association['photo_book_pdf_page']
                    or abs(association['context_book_pdf_page']-photo['book_pdf_page'])!=1
                    or not any(c['book_pdf_page']==association['context_book_pdf_page']
                        and association['source_phrase'] in c['text'] for c in context)
                    or photo['interpretation_policy']['chronology']!='follow_up_timepoints_explicit_in_caption'):
                raise ValueError('Unnumbered reference requires pinned wording and reviewed adjacent-page association')
            anchor=True
        if context and not anchor:raise ValueError('Linked case has no explicit reference or reviewed association to this photo')
        seen.add(vid)
        records.append(dict(schema_name='home-rag-reviewed-photo-data',schema_version=1,book_id=review['book_id'],
            visual_id=vid,label=photo['label'],book_pdf_page=photo['book_pdf_page'],source_part_id=item['source_part_id'],
            local_pdf_pages=deepcopy(item['local_pdf_pages']),source_page=deepcopy(page),
            photo_bbox_normalized=deepcopy(photo['photo_bbox_normalized']),caption_transcription=photo['caption_transcription'],
            caption_basis='author_caption_not_independently_verified',panels=deepcopy(photo['panels']),
            observations_basis='assistant_visual_review',interpretation_policy=deepcopy(photo['interpretation_policy']),
            chronology_details=deepcopy(photo.get('chronology_details')),
            rag_description=deepcopy(photo.get('rag_description')),
            review_notes=deepcopy(photo['review_notes']),report_links=deepcopy(item.get('report_links',[])),
            human_verified=False,visual_content_in_primary_index=False,
            source_registry_sha256=sha(registry_raw),source_item_sha256=photo['expected_item_sha256'],
            source_review_sha256=sha(review_raw)))
        for key in ('comparison_details','report_case'):
            if key in photo:records[-1][key]=deepcopy(photo[key])
        if context:
            records[-1]['context_links']=context
        if photo.get('association_review') is not None:
            records[-1]['association_review']=deepcopy(photo['association_review'])
        if photo.get('case_summary') is not None:
            records[-1]['case_summary']=deepcopy(photo['case_summary'])
        if photo.get('case_timeline') is not None:
            records[-1]['case_timeline']=deepcopy(photo['case_timeline'])
    raw=''.join(json.dumps(r,ensure_ascii=False,sort_keys=True)+'\n' for r in records).encode()
    report=dict(schema_name='home-rag-photo-data-report',schema_version=1,book_id=review['book_id'],batch_id=review['batch_id'],
        photos=len(records),panels=sum(len(r['panels']) for r in records),photos_sha256=sha(raw),
        visual_data_added_to_index=0,registry_unchanged=True,human_verified=False,
        author_claims_and_visual_observations_separate=True)
    lines=['# Przegląd fotografii','', 'Podpisy autora i obserwacje obrazu zapisano oddzielnie. Nie dodano danych do indeksu RAG.','']
    for record in records:
        lines += [f"## {record['label']}, strona PDF {record['book_pdf_page']}",'',
            'Podpis autora (transkrypcja; twierdzenia niezweryfikowane niezależnie):','',record['caption_transcription'],'',
            'Obserwacje asystenta dotyczące obrazu (nie cytaty z książki):','']
        for panel in record['panels']:lines += ['- '+panel['panel_id']+': '+' '.join(panel['observations'])]
        if record.get('context_links'):
            lines += ['', 'Powiązana relacja autorki (oryginalny tekst z document.json):','']
            for link in record['context_links']:
                lines += [f"Strona PDF {link['book_pdf_page']}, blok {link['block_id']}:",'',link['text'],'']
        if record.get('rag_description'):
            lines += ['', 'Opis do RAG (zaakceptowane brzmienie interpretacji, nie cytat z książki):','',record['rag_description']['text']]
        lines += ['', 'Uwagi:','']+['- '+t for t in record['review_notes']]+['']
    output=inside(root,output_path)
    if output.exists() or any(p.is_relative_to(output) for p in protected):
        raise ValueError('Output exists or overlaps inputs')
    output.mkdir(parents=True);(output/'photos.jsonl').write_bytes(raw)
    (output/'photo_report.json').write_bytes(encode(report));(output/'photo_review.md').write_text('\n'.join(lines),encoding='utf-8')
    print('PASS: reviewed photo data built; registry and RAG index unchanged')
    print(json.dumps(report,ensure_ascii=False));print('Output:',output)
    return records,report


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--root',type=Path,default=Path(__file__).resolve().parents[1])
    p.add_argument('--registry',default='data/books/book_000001/visual_registry_v017/registry.json')
    p.add_argument('--review',default='config/photo_reviews/book_000001_batch01.json')
    p.add_argument('--output-dir',default='data/books/book_000001/photo_data_batch01_v011')
    a=p.parse_args();build(a.root,a.registry,a.review,a.output_dir)


if __name__=='__main__':
    try:main()
    except (ValueError,KeyError,OSError,TypeError) as error:raise SystemExit(str(error))

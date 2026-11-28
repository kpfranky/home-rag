"""Preserve reviewed diagram labels and typed arrows in a separate, pinned artifact."""
import argparse
from copy import deepcopy
import json
from pathlib import Path

from build_reviewed_chart_data import encode, inside, sha


def validate_graph(review):
    nodes, relations = review['nodes'], review['relations']
    if not nodes or not relations or review.get('scope') != 'named_nodes_arrows_and_labels_only':
        raise ValueError('Empty graph or unsupported interpretation scope')
    node_ids = [n['node_id'] for n in nodes]; edge_ids = [e['relation_id'] for e in relations]
    if (len(node_ids) != len(set(node_ids)) or len(edge_ids) != len(set(edge_ids))
            or any(not isinstance(v, str) or not v.strip() for v in node_ids+edge_ids)):
        raise ValueError('Missing or duplicate graph identity')
    positions = {'upper', 'middle_left', 'middle_right', 'lower_left', 'lower_right'}
    for node in nodes:
        if (set(node)-{'node_id', 'label', 'secondary_label', 'position'}
                or not isinstance(node.get('label'), str) or not node['label'].strip()
                or node.get('position') not in positions
                or ('secondary_label' in node and (not isinstance(node['secondary_label'], str)
                                                   or not node['secondary_label'].strip()))):
            raise ValueError('Invalid named node')
    allowed = {'transformation_as_drawn': 'forward', 'comparison_as_drawn': 'bidirectional'}
    for edge in relations:
        if (set(edge) != {'relation_id', 'source', 'target', 'arrow', 'relation_type', 'labels'}
                or edge['source'] not in node_ids or edge['target'] not in node_ids
                or edge['source'] == edge['target']
                or edge['relation_type'] not in allowed
                or edge['arrow'] != allowed[edge['relation_type']]
                or not isinstance(edge['labels'], list) or not edge['labels']
                or any(not isinstance(t, str) or not t.strip() for t in edge['labels'])):
            raise ValueError('Invalid endpoints, arrow semantics or relation labels')
    for note in review['review_notes']:
        if (not note.get('code') or not isinstance(note.get('text'), str) or not note['text'].strip()
                or not isinstance(note.get('relation_ids'), list)
                or not set(note['relation_ids']) <= set(edge_ids)):
            raise ValueError('Invalid review note or unknown relation')
    if not review['limitations'] or any(not isinstance(t, str) or not t.strip() for t in review['limitations']):
        raise ValueError('Explicit scope limitations required')


def build(root, registry_path, review_path, output_path):
    root = root.resolve()
    registry_file, review_file = inside(root, registry_path), inside(root, review_path)
    registry_raw, review_raw = registry_file.read_bytes(), review_file.read_bytes()
    registry, review = json.loads(registry_raw), json.loads(review_raw)
    if (review.get('schema_name') != 'home-rag-diagram-review' or review.get('schema_version') != 1
            or review.get('verification') != 'assistant_visual_review'
            or registry.get('schema_name') != 'home-rag-visual-registry'
            or registry['book']['book_id'] != review['book_id']
            or sha(registry_raw) != review['registry_sha256']):
        raise ValueError('Invalid review identity or registry checksum')
    targets = [i for i in registry['items'] if i['visual_id'] == review['visual_id']]
    if len(targets) != 1:
        raise ValueError('Missing or duplicate visual identity')
    item = targets[0]; page = review['reviewed_page']
    if (sha(encode(item)) != review['expected_item_sha256']
            or item.get('lifecycle', 'active') != 'active' or item['kind'] != 'diagram'
            or item['labels'] != [review['label']]
            or item['book_pdf_pages'] != [review['book_pdf_page']]
            or page['book_pdf_page'] != review['book_pdf_page']
            or not review['caption_transcription'].startswith(review['label']+' ')
            or not any(a and a['path'] == page['path'] and a['sha256'] == page['sha256']
                       for a in item['page_assets'])):
        raise ValueError('Diagram identity or reviewed page mismatch')
    page_file = inside(root, page['path'])
    if sha(page_file.read_bytes()) != page['sha256']:
        raise ValueError('Reviewed diagram image checksum mismatch')
    validate_graph(review)
    record = dict(schema_name='home-rag-reviewed-diagram-data', schema_version=1,
        book_id=review['book_id'], visual_id=review['visual_id'], label=review['label'],
        book_pdf_page=review['book_pdf_page'], source_part_id=item['source_part_id'],
        local_pdf_pages=deepcopy(item['local_pdf_pages']), source_page=deepcopy(page),
        caption_transcription=review['caption_transcription'], scope=review['scope'],
        nodes=deepcopy(review['nodes']), relations=deepcopy(review['relations']),
        review_notes=deepcopy(review['review_notes']), limitations=deepcopy(review['limitations']),
        transcription_status='assistant_visual_review', human_verified=False,
        scientific_validation='not_performed', molecular_structures_interpreted=False,
        visual_content_in_primary_index=False, source_registry_sha256=sha(registry_raw),
        source_item_sha256=review['expected_item_sha256'], source_review_sha256=sha(review_raw))
    report = dict(schema_name='home-rag-diagram-data-report', schema_version=1,
        book_id=review['book_id'], visual_id=review['visual_id'], nodes=len(review['nodes']),
        relations=len(review['relations']),
        transformation_arrows=sum(e['relation_type']=='transformation_as_drawn' for e in review['relations']),
        comparison_arrows=sum(e['relation_type']=='comparison_as_drawn' for e in review['relations']),
        review_notes=len(review['review_notes']), diagram_sha256=sha(encode(record)),
        source_registry_unchanged=True, visual_data_added_to_index=0,
        scientific_validation='not_performed', human_verified=False)
    labels = {n['node_id']: n['label']+(' '+n['secondary_label'] if n.get('secondary_label') else '')
              for n in review['nodes']}
    lines = [record['caption_transcription'], f"Strona scalonego PDF: {record['book_pdf_page']}", '',
             'Połączenia skierowane, jak na rysunku (bez walidacji biochemicznej):']
    for edge in review['relations']:
        if edge['relation_type'] == 'transformation_as_drawn':
            lines.append(labels[edge['source']]+' → '+labels[edge['target']]+'; podpisy: '+'; '.join(edge['labels']))
    lines += ['', 'Porównania na rysunku (strzałka z grotami w obu kierunkach, nie deklaracja równowagi chemicznej):']
    for edge in review['relations']:
        if edge['relation_type'] == 'comparison_as_drawn':
            lines.append(labels[edge['source']]+' ↔ '+labels[edge['target']]+'; podpis: '+'; '.join(edge['labels']))
    lines += ['', 'Notatki przeglądu, nie cytaty z książki:']+[n['text'] for n in review['review_notes']]
    lines += ['', 'Ograniczenia:']+review['limitations']
    output = inside(root, output_path)
    if output.exists() or any(p.is_relative_to(output) for p in (registry_file, review_file, page_file)):
        raise ValueError('Output exists or overlaps inputs')
    output.mkdir(parents=True)
    (output/'diagram.json').write_bytes(encode(record))
    (output/'diagram_report.json').write_bytes(encode(report))
    (output/'transcription.txt').write_text('\n'.join(lines)+'\n', encoding='utf-8')
    print('PASS: reviewed diagram transcription built; registry and RAG index unchanged')
    print(json.dumps(report, ensure_ascii=False))
    print('Output:', output)
    return record, report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument('--registry', default='data/books/book_000001/visual_registry_v017/registry.json')
    parser.add_argument('--review', default='config/diagram_reviews/book_000001_diagram80.json')
    parser.add_argument('--output-dir', default='data/books/book_000001/diagram80_v010')
    args = parser.parse_args(); build(args.root, args.registry, args.review, args.output_dir)


if __name__ == '__main__':
    try:
        main()
    except (ValueError, KeyError, OSError, TypeError) as error:
        raise SystemExit(str(error))

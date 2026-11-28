"""Build a separate, hash-locked transcription of visually reviewed chart labels."""
import argparse
from decimal import Decimal, ROUND_HALF_UP
import hashlib
import json
from pathlib import Path


def encode(value):
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2) + '\n').encode()


def sha(value):
    return hashlib.sha256(value).hexdigest()


def inside(root, value):
    path = (root / value).resolve()
    if not path.is_relative_to(root.resolve()):
        raise ValueError('Path outside project')
    return path


def assess(chart):
    total = chart['printed_total']
    rows = chart['rows']
    if type(total) is not int or total <= 0 or not rows:
        raise ValueError('Invalid chart denominator or empty rows')
    issues = []
    calculated = []
    for row in rows:
        count, percent = row['printed_count'], row['printed_percent']
        if (not isinstance(row['label'], str) or not row['label'].strip()
                or type(count) is not int or not 0 <= count <= total
                or type(percent) is not int or not 0 <= percent <= 100):
            raise ValueError('Invalid chart row')
        exact = Decimal(count) * 100 / Decimal(total)
        nearest = int(exact.quantize(Decimal('1'), rounding=ROUND_HALF_UP))
        calculated.append(dict(label=row['label'], percent_from_count=str(exact.quantize(Decimal('.01'))),
                               nearest_integer_percent=nearest))
        if nearest != percent:
            issues.append(dict(code='PERCENT_DIFFERS_FROM_NEAREST_INTEGER', row_label=row['label'],
                               printed_percent=percent, nearest_integer_percent=nearest))
    count_sum = sum(row['printed_count'] for row in rows)
    percent_sum = sum(row['printed_percent'] for row in rows)
    if count_sum != total:
        issues.append(dict(code='COUNTS_DO_NOT_SUM_TO_PRINTED_TOTAL', count_sum=count_sum, printed_total=total))
    if percent_sum != 100:
        issues.append(dict(code='PRINTED_PERCENT_SUM_NOT_100', percent_sum=percent_sum))
    for note in chart.get('source_discrepancies', []):
        if not note.get('code') or not note.get('description'):
            raise ValueError('Invalid source discrepancy')
        issues.append(dict(note))
    return dict(status='review_required' if issues else 'pass_under_stated_checks',
                count_sum=count_sum, printed_percent_sum=percent_sum, calculated_rows=calculated,
                issues=issues, rounding_policy='diagnostic_nearest_integer_half_up; source policy unknown')


def build(root, registry_path, review_path, output_path):
    root = root.resolve()
    registry_file, review_file = inside(root, registry_path), inside(root, review_path)
    registry_raw = registry_file.read_bytes()
    registry, review = json.loads(registry_raw), json.loads(review_file.read_bytes())
    if (review.get('schema_name') != 'home-rag-chart-data-review' or review.get('schema_version') != 1
            or review.get('verification') != 'assistant_visual_review'
            or review['book_id'] != registry['book']['book_id']
            or sha(registry_raw) != review['registry_sha256']):
        raise ValueError('Invalid review identity or registry checksum')
    items = {i['visual_id']: i for i in registry['items']}
    pages = {p['book_pdf_page']: p for p in review['reviewed_pages']}
    if len(pages) != len(review['reviewed_pages']):
        raise ValueError('Duplicate reviewed page')
    protected = {registry_file, review_file}
    for page in pages.values():
        path = inside(root, page['path']); protected.add(path)
        if sha(path.read_bytes()) != page['sha256']:
            raise ValueError('Reviewed page checksum mismatch')
    records = []; seen = set()
    for chart in review['charts']:
        vid = chart['visual_id']
        if vid in seen:
            raise ValueError('Duplicate chart identity')
        seen.add(vid)
        item = items[vid]
        page = pages[chart['book_pdf_page']]
        if (sha(encode(item)) != chart['expected_item_sha256']
                or item.get('lifecycle', 'active') != 'active' or item['kind'] != 'chart'
                or item['labels'] != [chart['label']] or item['book_pdf_pages'] != [chart['book_pdf_page']]
                or not any(a and a['path'] == page['path'] and a['sha256'] == page['sha256']
                           for a in item['page_assets'])):
            raise ValueError('Chart identity, page or snapshot mismatch')
        records.append(dict(book_id=review['book_id'], visual_id=vid, label=chart['label'],
            book_pdf_page=chart['book_pdf_page'], caption_transcription=chart['caption_transcription'],
            printed_total=chart['printed_total'], rows=chart['rows'],
            transcription_status='assistant_visual_review', source_page=page,
            source_registry_sha256=review['registry_sha256'], source_item_sha256=chart['expected_item_sha256'],
            consistency=assess(chart), visual_content_in_primary_index=False))
    if not records:
        raise ValueError('Empty chart review')
    output = inside(root, output_path)
    if output.exists() or any(p.is_relative_to(output) for p in protected):
        raise ValueError('Output exists or overlaps inputs')
    report = dict(schema_name='home-rag-reviewed-chart-data', schema_version=1,
        book_id=review['book_id'], batch_id=review['batch_id'], review_sha256=sha(encode(review)),
        chart_count=len(records), review_required=sum(r['consistency']['status']=='review_required' for r in records),
        rows=sum(len(r['rows']) for r in records), visual_data_added_to_index=0,
        note='Transcription and arithmetic checks only; no validation of study design or efficacy.')
    output.mkdir(parents=True)
    (output/'charts.jsonl').write_bytes(b''.join(encode_compact(r) for r in records))
    (output/'chart_data_report.json').write_bytes(encode(report))
    print('PASS: chart transcription built; registry and RAG index unchanged')
    print(json.dumps(report, ensure_ascii=False))
    print('Output:', output)
    return records, report


def encode_compact(value):
    return (json.dumps(value, ensure_ascii=False, sort_keys=True) + '\n').encode()


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--root', type=Path, default=Path('.'))
    p.add_argument('--registry', default='data/books/book_000001/visual_registry_v017/registry.json')
    p.add_argument('--review', default='config/chart_data_reviews/book_000001_batch01.json')
    p.add_argument('--output-dir', default='data/books/book_000001/chart_data_v010')
    args = p.parse_args()
    build(args.root, args.registry, args.review, args.output_dir)


if __name__ == '__main__':
    try:
        main()
    except (ValueError, KeyError, OSError, TypeError) as error:
        raise SystemExit(str(error))

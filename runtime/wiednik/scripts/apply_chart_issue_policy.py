"""Build a separate source-preserving answer policy; do not update the RAG index."""
import argparse
from collections import Counter
from decimal import Decimal, ROUND_HALF_UP
import json
from pathlib import Path

from build_reviewed_chart_data import encode, inside, sha


def classify(chart, issue):
    code = issue['code']
    if code == 'PERCENT_DIFFERS_FROM_NEAREST_INTEGER':
        matches = [r for r in chart['rows'] if r['label'] == issue['row_label']]
        if len(matches) != 1:
            raise ValueError('Ambiguous diagnostic row')
        row = matches[0]
        exact = Decimal(row['printed_count']) * 100 / Decimal(chart['printed_total'])
        nearest = int(exact.quantize(Decimal('1'), rounding=ROUND_HALF_UP))
        if nearest != issue['nearest_integer_percent'] or row['printed_percent'] != issue['printed_percent'] or nearest == row['printed_percent']:
            raise ValueError('Invalid percent diagnostic')
        text = (f"Wykres podaje {row['printed_percent']}% ({row['printed_count']} osób). "
                f"Obliczenie {row['printed_count']}/{chart['printed_total']} × 100 daje około "
                f"{exact:.3f}%, a po zaokrągleniu do pełnego procenta {nearest}%. "
                'To obliczenie pomocnicze; sposób zaokrąglania w źródle jest nieznany.')
        return 'percent_difference', 'relevant_row', text
    if code == 'PRINTED_PERCENT_SUM_NOT_100':
        rows = chart['rows']; total = chart['printed_total']
        if sum(r['printed_percent'] for r in rows) != issue['percent_sum']:
            raise ValueError('Invalid percent sum')
        rounded = [int((Decimal(r['printed_count']) * 100 / Decimal(total)).quantize(Decimal('1'), rounding=ROUND_HALF_UP)) for r in rows]
        if sum(r['printed_count'] for r in rows) == total and rounded == [r['printed_percent'] for r in rows]:
            return ('rounding_explained', 'sum_or_completeness_question',
                    f"Procenty sumują się do {issue['percent_sum']}%; każda pozycja odpowiada "
                    'osobnemu zaokrągleniu liczebności. Liczebności sumują się do podanej liczby ogółem.')
        return ('sum_with_other_discrepancy', 'sum_or_completeness_question',
                f"Procenty sumują się do {issue['percent_sum']}%. Nie wyjaśniamy tej sumy wyłącznie "
                'zaokrągleniami: wykres ma również rozbieżność procentu względem liczebności.')
    if code in {'CHART_PROSE_COUNT_CONFLICT', 'CHART_PROSE_PERCENT_CONFLICT',
                'CHART_AXIS_CAPTION_TOTAL_CONFLICT', 'CHART_PROSE_CATEGORY_BOUNDARY_CONFLICT',
                'CHART_PROSE_CATEGORY_RANGE_CONFLICT'}:
        return 'source_conflict', 'relevant_value_category_or_total', issue['description']
    raise ValueError('Unsupported issue code: '+code)


def apply(root, config_path, output_path):
    root = root.resolve(); config_file = inside(root, config_path)
    config_raw = config_file.read_bytes(); config = json.loads(config_raw)
    if (config.get('schema_name') != 'home-rag-chart-issue-policy' or config.get('schema_version') != 1
            or config.get('review_basis') != 'assistant_analysis_of_pinned_transcriptions'):
        raise ValueError('Invalid policy configuration')
    protected = {config_file}; blobs = {}
    for key in ('charts', 'queue'):
        spec = config['inputs'][key]; path = inside(root, spec['path']); protected.add(path)
        blobs[key] = path.read_bytes()
        if sha(blobs[key]) != spec['sha256']:
            raise ValueError('Input checksum mismatch: '+key)
    charts = [json.loads(line) for line in blobs['charts'].splitlines()]
    queue = json.loads(blobs['queue']); book = config['book_id']
    if queue['book_id'] != book or any(c['book_id'] != book for c in charts):
        raise ValueError('Book mismatch')
    ids = [c['visual_id'] for c in charts]
    if len(ids) != len(set(ids)) or len(charts) != config['expected_charts']:
        raise ValueError('Chart coverage mismatch')
    expected_queue = []
    for chart in charts:
        for n, issue in enumerate(chart['consistency']['issues'], 1):
            expected_queue.append(dict(issue_id=f"{chart['visual_id']}:issue:{n:02d}",
                visual_id=chart['visual_id'], label=chart['label'], book_pdf_page=chart['book_pdf_page'],
                status='pending_review', issue=issue))
    if queue['items'] != expected_queue:
        raise ValueError('Queue differs from source diagnostics')
    decisions = config['decisions']; decision_ids = [d['issue_id'] for d in decisions]
    if len(decision_ids) != len(set(decision_ids)) or set(decision_ids) != {q['issue_id'] for q in expected_queue}:
        raise ValueError('Missing, duplicate or unknown policy decision')
    decisions = {d['issue_id']: d for d in decisions}
    by_id = {c['visual_id']: c for c in charts}; notes = {vid: [] for vid in ids}
    counts = Counter()
    for item in expected_queue:
        decision = decisions[item['issue_id']]; kind, trigger, text = classify(by_id[item['visual_id']], item['issue'])
        if decision != dict(issue_id=item['issue_id'], classification=kind, answer_trigger=trigger, note=text):
            raise ValueError('Decision differs from supported source-preserving policy')
        counts[kind] += 1
        notes[item['visual_id']].append(dict(**decision, original_issue=item['issue'],
            review_status='assistant_reviewed_source_preserved', human_verified=False,
            source_conflict_resolved=False if kind == 'source_conflict' else None))
    cards = [dict(book_id=book, visual_id=c['visual_id'], label=c['label'],
        book_pdf_page=c['book_pdf_page'], source_record_sha256=sha(encode(c)),
        source_values_authoritative_for_quotation=True, notes=notes[c['visual_id']]) for c in charts]
    report = dict(book_id=book, charts=len(charts), reviewed_issues=len(expected_queue),
        by_classification=dict(counts), unresolved_source_conflicts=counts['source_conflict'],
        source_records_unchanged=True, visual_data_added_to_index=0,
        rag_policy_enforced=False, human_verified=False, configuration_sha256=sha(config_raw),
        inputs=config['inputs'])
    output = inside(root, output_path)
    if output.exists() or any(p.is_relative_to(output) for p in protected):
        raise ValueError('Output exists or overlaps inputs')
    output.mkdir(parents=True)
    (output/'charts.jsonl').write_bytes(blobs['charts'])
    (output/'answer_policy.jsonl').write_text(''.join(json.dumps(c, ensure_ascii=False, sort_keys=True)+'\n' for c in cards), encoding='utf-8')
    (output/'policy_report.json').write_bytes(encode(report))
    print('PASS: chart answer policy built; source data and RAG index unchanged')
    print(json.dumps(report, ensure_ascii=False))
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=Path('.'))
    parser.add_argument('--config', default='config/chart_data_reviews/book_000001_issue_policy.json')
    parser.add_argument('--output-dir', default='data/books/book_000001/chart_policy_v010')
    args = parser.parse_args(); apply(args.root, args.config, args.output_dir)


if __name__ == '__main__':
    try:
        main()
    except (ValueError, KeyError, OSError, TypeError) as error:
        raise SystemExit(str(error))

"""Offline exact cosine retrieval over validated E5 embeddings."""
from __future__ import annotations

import argparse
from copy import deepcopy
import hashlib
import json
import math
import os
import time
import re
from pathlib import Path
from table_scope import requested_rows
from chart_evidence import requested_chart, validate_chart
from diagram_evidence import validate_diagram
from photo_evidence import validate_photo_chunk, requested_photo, photo_mode

from embed_chunks import (DIMENSION, MAX_TOKENS, MODEL, cached_model,
                          prepare_inputs, save_json, validate_vectors)

VERSION = '0.1.7'


def load_index(path, report_path, manifest):
    raw = path.read_bytes()
    report = json.loads(report_path.read_text(encoding='utf-8'))
    if (report.get('schema_name') != 'home-rag-embedding-report'
            or report.get('schema_version') != 1 or report.get('status') != 'pass'
            or report.get('output_sha256') != hashlib.sha256(raw).hexdigest()):
        raise ValueError('Invalid embedding report or embedding file checksum')
    if (report.get('model', {}).get('model_id') != MODEL
            or report['model'].get('revision') != manifest['revision']
            or report.get('dimension') != DIMENSION
            or report.get('normalized') is not True
            or report.get('passage_prefix') != 'passage: '
            or report.get('query_prefix') != 'query: '
            or report.get('text_template_version') != 1):
        raise ValueError('Embedding configuration differs from local query model')
    records = [json.loads(line) for line in raw.decode('utf-8').splitlines() if line.strip()]
    if not records or report.get('vectors') != len(records):
        raise ValueError('Empty index or incorrect reported vector count')
    chunks = []
    for record in records:
        chunk = record.get('chunk') or {}
        if (record.get('schema_name') != 'home-rag-embedding'
                or record.get('schema_version') != 1
                or record.get('chunk_id') != chunk.get('chunk_id')
                or record.get('model_id') != MODEL
                or record.get('model_revision') != manifest['revision']
                or record.get('embedding_dimension') != DIMENSION
                or record.get('normalized') is not True):
            raise ValueError('Invalid embedding record or model mismatch')
        validate_chart(chunk)
        validate_diagram(chunk)
        validate_photo_chunk(chunk)
        chunks.append(chunk)
    texts = prepare_inputs(chunks)
    if any(r.get('embedding_text') != text for r, text in zip(records, texts)):
        raise ValueError('Embedding text differs from stored chunk and context')
    vectors = validate_vectors([r.get('embedding') or [] for r in records], len(records))
    return records, vectors, report


def prepare_query(query, tokenizer):
    if not isinstance(query, str) or not query.strip():
        raise ValueError('Query must not be empty')
    text = 'query: ' + query.strip()
    count = len(tokenizer(text, add_special_tokens=True, truncation=False,
                          return_attention_mask=False,
                          return_token_type_ids=False)['input_ids'])
    if count > MAX_TOKENS:
        raise ValueError(f'Query has {count} tokens; limit is {MAX_TOKENS}. Shorten it.')
    return text, count


def requested_report(query):
    if not query:
        return None
    numbers = {int(n) for n in re.findall(
        r'\b(?:raport(?:u|em|owi|ach|y|ów)?|raporcie|relacj(?:a|i|ę|ą))\s+nr\.?\s*(\d+)\b',
        query, re.I)}
    if len(numbers) > 1:
        raise ValueError('Ask about one numbered report at a time')
    return next(iter(numbers), None)


def report_owner(chunk):
    """One owner per report start; coalesce only explicit reviewed continuations."""
    context = chunk.get('report_context') or {}
    source_id, source_sha = chunk.get('source_id'), chunk.get('source_sha256')
    start = context.get('start_record_id')
    if context.get('assignment') == 'reviewed_cross_part_continuation':
        review = context.get('continuation_review') or {}
        origin = review.get('origin') or {}
        if (review.get('confirmed') is not True
                or review.get('verification') != 'reviewed_cross_part_continuation'
                or review.get('source_sha256') != source_sha
                or type(context.get('number')) is not int
                or origin.get('number') != context['number']
                or review.get('number') != context['number']
                or origin.get('start_record_id') != start
                or not origin.get('source_id')
                or not re.fullmatch(r'[0-9a-f]{64}', origin.get('source_sha256') or '')
                or not start):
            raise ValueError('Invalid reviewed cross-part report owner')
        source_id, source_sha = origin['source_id'], origin['source_sha256']
    return chunk.get('book_id'), source_id, source_sha, start


def rank_chunks(records, vectors, query_vector, top_k, table_query=None, report_query=None, chart_query=None, photo_query=None):
    if isinstance(top_k, bool) or not isinstance(top_k, int) or top_k < 1:
        raise ValueError('top-k must be a positive integer')
    if not records or len(records) != len(vectors):
        raise ValueError('Index records and vectors must have equal nonzero counts')
    values = validate_vectors(vectors, len(records))
    query = validate_vectors([query_vector], 1)[0]
    scored = [(math.fsum(a * b for a, b in zip(vector, query)), record)
              for record, vector in zip(records, values)]
    photo_number = requested_photo(photo_query)
    preferred_photo_basis = photo_mode(photo_query) if photo_query else None
    chart_number = requested_chart(chart_query)
    number = requested_report(report_query)
    if photo_number is not None and chart_number is not None:
        raise ValueError('Ask about a photo or a chart separately')
    if photo_number is not None:
        scored = [(score,r) for score,r in scored if (validate_photo_chunk(r['chunk']) or {}).get('number') == photo_number]
        identities = {(r['chunk']['book_id'], r['chunk']['photo_context']['visual_id'], r['chunk']['photo_context']['record_sha256']) for _,r in scored}
        if len(identities)>1:raise ValueError('Photo number is ambiguous across books or reviews')
        if number is not None and any(not any(link.get('report_number')==number for link in r['chunk']['photo_context']['record'].get('report_links',[])) for _,r in scored):
            raise ValueError('Requested photo and report have no reviewed association')
    if chart_number is not None and number is not None:
        raise ValueError('Ask about a chart or a report separately')
    if chart_number is not None:
        scored = [(score, record) for score, record in scored
                  if (validate_diagram(record['chunk']) or validate_chart(record['chunk']) or {}).get('number') == chart_number]
        identities = {(r['chunk'].get('book_id'), (r['chunk'].get('diagram_context') or r['chunk']['chart_context'])['visual_id']) for _, r in scored}
        if len(identities) > 1:
            raise ValueError('Chart number is ambiguous across books or identities')
    if number is not None and photo_number is None:
        # Exact metadata scope, never an embedded reference to another report.
        scored = [(score, record) for score, record in scored
                  if type((record['chunk'].get('report_context') or {}).get('number')) is int
                  and record['chunk']['report_context']['number'] == number]
        scopes = {report_owner(record['chunk']) for _, record in scored}
        if len(scopes) > 1:
            raise ValueError('Report number is ambiguous across sources or report starts')
    def matches_table(record):
        chunk = record['chunk']
        return (chunk.get('chunk_type') == 'table'
                and bool(requested_rows(chunk['text'], table_query)))
    scored.sort(key=lambda item: (bool(preferred_photo_basis) and (item[1]['chunk'].get('photo_context') or {}).get('basis')!=preferred_photo_basis, not matches_table(item[1]), -item[0], item[1]['chunk_id']))
    return [{'rank': rank, 'score': score, 'chunk_id': record['chunk_id'],
             'chunk': deepcopy(record['chunk'])}
            for rank, (score, record) in enumerate(scored[:top_k], 1)]


def search_output(args, records, report, manifest, query_text, token_count, results, timings):
    output = {'schema_name': 'home-rag-search', 'schema_version': 1,
              'retriever_version': VERSION, 'query': args.query,
              'timing':timings,
              'query_embedding_text': query_text, 'query_tokens': token_count,
              'model_id': MODEL, 'model_revision': manifest['revision'],
              'index_sha256': report['output_sha256'], 'index_chunks': len(records),
              'requested_top_k': args.top_k, 'metric': 'cosine_similarity',
              'ranking_strategy': ('photo_scope_and_requested_basis_then_cosine' if args.scope_photo and requested_photo(args.query) is not None
                                   else 'chart_scope_then_cosine' if args.scope_chart and requested_chart(args.query) is not None
                                   else 'report_scope_then_cosine' if args.scope_report and requested_report(args.query) is not None
                                   else 'table_row_match_then_cosine' if args.prefer_table_rows else 'cosine'),
              'requested_report': requested_report(args.query) if args.scope_report else None,
              'requested_photo': requested_photo(args.query) if args.scope_photo else None,
              'requested_chart': requested_chart(args.query) if args.scope_chart else None,
              'results': results}
    if report.get('book'):
        output['book'] = deepcopy(report['book'])
    return output


def main():
    process_started=time.perf_counter()
    timings={}
    def mark(name):
        nonlocal checkpoint
        now=time.perf_counter();timings[name]=round(now-checkpoint,6);checkpoint=now
    checkpoint=process_started
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('input_path', type=Path, help='embeddings.jsonl')
    parser.add_argument('--query', required=True)
    parser.add_argument('--prefer-table-rows', action='store_true',
                        help='For explicit table questions prefer matching row labels before cosine')
    parser.add_argument('--scope-report', action='store_true',
                        help='For explicit report numbers restrict results to report_context metadata.')
    parser.add_argument('--scope-photo', action='store_true', help='Restrict explicit photo numbers to reviewed photo metadata.')
    parser.add_argument('--scope-chart', action='store_true', help='Restrict explicit chart numbers to reviewed chart metadata.')
    parser.add_argument('--top-k', type=int, default=5)
    parser.add_argument('--embedding-report', type=Path)
    parser.add_argument('--model-dir', type=Path,
                        default=Path('data/models/multilingual-e5-small'))
    parser.add_argument('--threads', type=int, default=4)
    parser.add_argument('--output', type=Path, help='Optional search result JSON')
    args = parser.parse_args()
    if args.top_k < 1 or args.threads < 1:
        parser.error('top-k and threads must be positive')
    report_path = args.embedding_report or args.input_path.with_name('embedding_report.json')
    if args.output and args.output.resolve() in {
            args.input_path.resolve(), report_path.resolve(),
            (args.model_dir / 'model_manifest.json').resolve()}:
        parser.error('Output must differ from input, report and model manifest')
    os.environ['HF_HUB_OFFLINE'] = '1'
    os.environ['TRANSFORMERS_OFFLINE'] = '1'
    os.environ['TOKENIZERS_PARALLELISM'] = 'false'
    mark('arguments_and_environment_seconds')
    snapshot, manifest = cached_model(args.model_dir.resolve())
    mark('model_cache_validation_seconds')
    records, vectors, report = load_index(args.input_path, report_path, manifest)
    mark('index_load_and_validation_seconds')
    from transformers import AutoTokenizer
    mark('transformers_import_seconds')
    tokenizer = AutoTokenizer.from_pretrained(str(snapshot), local_files_only=True,
                                              trust_remote_code=False)
    query_text, token_count = prepare_query(args.query, tokenizer)
    mark('tokenizer_load_and_query_validation_seconds')
    import torch
    from sentence_transformers import SentenceTransformer
    mark('torch_and_encoder_import_seconds')
    torch.set_num_threads(args.threads)
    torch.set_num_interop_threads(1)
    torch.manual_seed(0)
    model = SentenceTransformer(str(snapshot), device='cpu', local_files_only=True,
                                trust_remote_code=False)
    model.default_prompt_name = None
    if (model.max_seq_length < MAX_TOKENS
            or model.get_sentence_embedding_dimension() != DIMENSION):
        raise ValueError('Unexpected query model dimension or sequence limit')
    model.eval()
    mark('encoder_load_and_setup_seconds')
    query_vector = model.encode([query_text], normalize_embeddings=True,
                                convert_to_numpy=True, show_progress_bar=False,
                                prompt='')[0]
    mark('query_embedding_seconds')
    results = rank_chunks(records, vectors, query_vector, args.top_k,
                          table_query=args.query if args.prefer_table_rows else None,
                          report_query=args.query if args.scope_report else None,
                          chart_query=args.query if args.scope_chart else None,
                          photo_query=args.query if args.scope_photo else None)
    mark('ranking_seconds')
    timings['measured_main_seconds']=round(time.perf_counter()-process_started,6)
    output = search_output(args,records,report,manifest,query_text,token_count,results,timings)
    if args.output:
        save_json(args.output, output)
    print(f'Query tokens: {token_count}; index chunks: {len(records)}')
    for result in results:
        chunk = result['chunk']
        print(f"\n#{result['rank']} score={result['score']:.6f} {result['chunk_id']}")
        print('Source:', chunk['source_id'], '| PDF pages:', chunk['page_numbers'])
        if chunk.get('book_id'):
            print('Book:', chunk['book_id'], '| Full PDF pages:', chunk['book_page_numbers'])
        print('Section:', ' > '.join(chunk.get('section_path') or []))
        if chunk.get('report_context'):
            print('Report:', chunk['report_context']['number'])
        print(chunk['text'])
    if args.output:
        print('\nSaved:', args.output)


if __name__ == '__main__':
    main()

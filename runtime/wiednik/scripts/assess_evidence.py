"""Choose direct evidence separately from context; preserve assessment provenance."""
import argparse
import json
from pathlib import Path
from report_boundaries import literal_ending_selection
from chart_evidence import structured_chart_answer
from diagram_evidence import structured_diagram_answer
from photo_evidence import structured_photo_answer
from answer_question import (api_request,evidence_catalog,load_sources,local_model,write_output)
from grounded_evidence import (selection_schema,validate_selection,table_answer)

from assessment_prompt import prompt_metrics, wiednik_prompt
from native_evidence_policy import refine_selection
from wiednik_language import LANGUAGES, document_language, validate_model, validate_sources


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('search_path',type=Path)
    p.add_argument('--embeddings',required=True,type=Path)
    p.add_argument('--embedding-report',required=True,type=Path)
    p.add_argument('--output',required=True,type=Path)
    p.add_argument('--model',required=True)
    p.add_argument('--api-url',default='http://127.0.0.1:11434')
    p.add_argument('--think',choices=('false','true','auto'),default='false')
    p.add_argument('--top-k',type=int,default=8)
    p.add_argument('--assessment-prompt',choices=('legacy','compact'),default='legacy')
    p.add_argument('--native-evidence-policy', action='store_true')
    p.add_argument('--wiednik-profile', type=Path)
    p.add_argument('--answer-language', choices=LANGUAGES, default='pl')
    p.add_argument('--timeout',type=int,default=600)
    args=p.parse_args()
    if args.top_k<1 or args.timeout<1:p.error('Positive top-k and timeout required')
    if args.output.resolve() in {x.resolve() for x in (args.search_path,args.embeddings,args.embedding_report)}:
        p.error('Output must differ from inputs')
    query,sources,search_hash,report=load_sources(args.search_path,args.embeddings,args.embedding_report,args.top_k)
    edition = 'pl'
    if args.wiednik_profile:
        profile = json.loads(args.wiednik_profile.read_bytes())
        edition = document_language(profile)
        if report['output_sha256'] != profile['index_sha256']:
            raise ValueError('Index differs from pinned profile')
        validate_sources(sources, profile)
        validate_model(report, profile)
    output={'schema_name':'home-rag-answerability','schema_version':1,'assessor_version':'evidence-0.1.4',
            'assessment_mode':'evidence-selection','assessment_prompt':args.assessment_prompt,'query':query,'sources':sources,
            'search_sha256':search_hash,'index_sha256':report['output_sha256'],'status':'running',
            'thinking_mode':args.think,'validation_scope':'IDs and exact quotes; relevance is model judged'}
    write_output(args.output,output)
    try:
        table=table_answer(query,sources)
        chart=structured_chart_answer(query,sources)
        diagram=structured_diagram_answer(query,sources)
        photo=structured_photo_answer(query,sources)
        if photo:
            ids={e['source_id'] for c in photo['claims'] for e in c['evidence']}
            output['structured_photo']=photo
            output['validation_scope']='Typed photo source text and attributed interpretation; no clinical verification'
            output['decision']={'sufficient':True,'source_ids':[s['source_id'] for s in sources if s['source_id'] in ids],
                                'reason':'Rozpoznano żądany opis, podpis lub kontekst fotografii.'}
        elif diagram:
            ids={e['source_id'] for c in diagram['claims'] for e in c['evidence']}
            output['structured_diagram']=diagram
            output['validation_scope']='Typed indexed diagram transcription; no biochemical validation'
            output['decision']={'sufficient':True,'source_ids':[s['source_id'] for s in sources if s['source_id'] in ids],
                                'reason':'Rozpoznano żądane elementy transkrypcji diagramu.'}
        elif chart:
            ids={e['source_id'] for c in chart['claims'] for e in c['evidence']}
            output['structured_chart']=chart
            output['decision']={'sufficient':True,'source_ids':[s['source_id'] for s in sources if s['source_id'] in ids],
                                'reason':'Rozpoznano żądane dane z transkrypcji wykresu.'}
        elif table:
            ids={e['source_id'] for c in table['claims'] for e in c['evidence']}
            output['structured_table']=table
            output['decision']={'sufficient':True,'source_ids':[s['source_id'] for s in sources if s['source_id'] in ids],
                                'reason':'Rozpoznano wskazany wiersz oraz żądane kolumny tabeli.'}
        else:
            catalog=[e for s in sources for e in evidence_catalog(s)]
            boundary=literal_ending_selection(query,sources,catalog,args.embeddings,report['output_sha256'])
            if boundary is not None:
                selection,output['report_boundary']=boundary
                output['validation_scope']='Hash-locked indexed report ending and exact terminal quote'
            elif not catalog:
                selection={'direct_ids':[],'context_ids':[]}
            else:
                if args.wiednik_profile:
                    messages,output['prompt_projection']=wiednik_prompt(
                        query,sources,catalog,edition,args.answer_language)
                else:
                    messages,output['prompt_projection']=prompt_metrics(query,sources,catalog,args.assessment_prompt)
                name,digest=local_model(args.api_url,args.model,args.timeout)
                options={'temperature':0,'seed':0,'num_ctx':8192,'num_predict':768}
                output.update(messages=messages,options=options,model=name,model_digest=digest)
                write_output(args.output,output)
                request={'model':name,'messages':messages,'format':selection_schema(catalog),
                         'stream':False,'options':options,'keep_alive':'5m'}
                if args.think!='auto':request['think']=args.think=='true'
                response=api_request(args.api_url,'/api/chat',request,timeout=args.timeout)
                output['raw_response']=response;write_output(args.output,output)
                if response.get('done') is not True or response.get('done_reason')=='length':
                    raise ValueError('Incomplete selection response')
                selection=validate_selection(json.loads(response['message']['content']),catalog)
                if local_model(args.api_url,name,args.timeout)[1]!=digest:
                    raise ValueError('Model changed during selection')
            if args.native_evidence_policy:
                selection, output['native_evidence_policy'] = refine_selection(
                    query, sources, catalog, selection, document_language=edition)
            output['evidence_selection']=selection
            lookup={e['evidence_id']:e for e in catalog}
            ids={lookup[eid]['source_id'] for eid in selection['direct_ids']}
            output['decision']={'sufficient':bool(ids),'source_ids':[s['source_id'] for s in sources if s['source_id'] in ids],
                                'reason':('Rozpoznano dosłowne zakończenie raportu w indeksie.' if boundary else 'Wybrano bezpośrednie dowody.') if ids else 'Brak bezpośrednich dowodów; kontekst nie wystarcza.'}
        output['status']='assessed';write_output(args.output,output)
    except (ValueError,KeyError,TypeError,RuntimeError) as error:
        output.update(status='assessment_failed',error=str(error));write_output(args.output,output)
        raise SystemExit(str(error))
    print(json.dumps(output['decision'],ensure_ascii=False,indent=2))


if __name__=='__main__':main()

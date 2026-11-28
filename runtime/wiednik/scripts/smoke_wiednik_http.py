"""Repeatable three-question HTTP acceptance smoke, with a dated result."""
import argparse
from datetime import datetime,timezone
from decimal import Decimal,InvalidOperation
import json
from pathlib import Path
import re
import time
import urllib.error
import urllib.request
from urllib.parse import urlsplit
import uuid

from compare_wiednik_openai import write
from ask_wiednik_openai import inside

CASES=[
    ('CHG01','Jak zmienił się udział postępowań z jedną ofertą między 2011 a 2021 rokiem?',21),
    ('GEO01','W których trzech państwach udział postępowań z jedną ofertą nie przekraczał 20% na koniec 2021 roku?',22),
    ('MISS01','Jaki dokładnie był odsetek postępowań z jedną ofertą w UE w 2025 roku według tego raportu?',None),
]


def check(case,status,data,expect_timeout=False):
    if expect_timeout:
        return status==504 and data.get('error_code')=='deadline_exceeded' and 'rendered_answer' not in data
    ident,question,page=case
    if status!=200 or data.get('query')!=question or not data.get('request_id'):
        return False
    if page is None:
        return data.get('answerable') is False and data.get('sources')==[] and 'Brak odpowiedzi' in data.get('rendered_answer','')
    text=data.get('rendered_answer','')
    sources=data.get('sources',[])
    if data.get('answerable') is not True or not sources:return False
    if not any(page in s.get('pdf_pages',[]) and '28/2023' in s.get('title','')
        and s.get('quotes') and s['title'] in text for s in sources):return False
    if ident=='CHG01':
        c=data.get('calculation') or {}
        try:return Decimal(c['difference_pp'])==Decimal('18.3') and all(x in text for x in ('23,5%','41,8%','18,3'))
        except (KeyError,ValueError,InvalidOperation):return False
    return all(re.search(p,text,re.I) for p in ('finland','mal','szwecj'))


def run(args):
    root=Path(__file__).resolve().parents[1]
    base=args.base_url.rstrip('/')
    parsed=urlsplit(base)
    if parsed.scheme not in ('http','https') or not parsed.netloc or parsed.username or parsed.query or parsed.fragment or parsed.path:
        raise ValueError('Provide an origin URL without credentials or path')
    output=inside(root,args.output_dir or Path('data/evaluations/wiednik_pl') /
        ('http_smoke_'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')+'_'+uuid.uuid4().hex[:8]))
    output.mkdir(parents=True,exist_ok=False)
    report=dict(schema_name='wiednik-http-smoke',schema_version=1,
        created_at=datetime.now(timezone.utc).isoformat(),endpoint=base,
        expect_timeout=args.expect_timeout,status='running',cases=[],human_verified=False)
    cases=CASES[:1] if args.expect_timeout else CASES
    for case in cases:
        ident,question,_=case;started=time.monotonic()
        row=dict(id=ident,status='running')
        print(ident+': '+question,flush=True)
        try:
            request=urllib.request.Request(base+'/api/ask',data=json.dumps({'question':question}).encode(),
                headers={'Content-Type':'application/json'},method='POST')
            try:
                with urllib.request.urlopen(request,timeout=args.timeout) as response:
                    status=response.status;data=json.loads(response.read(1024**2))
            except urllib.error.HTTPError as error:
                status=error.code;data=json.loads(error.read(1024**2))
            row.update(http_status=status,response=data,
                status='passed' if check(case,status,data,args.expect_timeout) else 'failed')
        except (OSError,ValueError,KeyError,TypeError) as error:
            row.update(status='error',error_type=type(error).__name__)
        row['elapsed_seconds']=round(time.monotonic()-started,3)
        report['cases'].append(row);write(output/'smoke.json',report)
        print('  '+row['status']+'; '+str(row['elapsed_seconds'])+' s',flush=True)
    report.update(status='completed',summary=dict(passed=sum(c['status']=='passed' for c in report['cases']),
        failed=sum(c['status']!='passed' for c in report['cases']),total=len(cases)))
    write(output/'smoke.json',report)
    print('Summary:',json.dumps(report['summary']));print('Saved:',output)
    return report


def parser():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--base-url',default='http://127.0.0.1:8766')
    p.add_argument('--output-dir',type=Path)
    p.add_argument('--timeout',type=int,default=70)
    p.add_argument('--expect-timeout',action='store_true')
    return p


if __name__=='__main__':
    try:
        result=run(parser().parse_args())
        raise SystemExit(int(bool(result['summary']['failed'])))
    except (OSError,ValueError,KeyError,TypeError) as error:raise SystemExit(str(error))

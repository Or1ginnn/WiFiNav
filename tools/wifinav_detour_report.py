"""Check two read-only Val geometry screens, export compact evidence, render locally."""
import argparse
import base64
from collections import Counter
import csv
import gzip
import hashlib
from io import BytesIO
import json
from pathlib import Path
import sys

import numpy as np
from wifinav_detour import RADIO,ROOT,summarize,enclosed

LABELS={'probe':'优先试点','bottleneck':'覆盖瓶颈','keep':'原位有用','contrast':'已有差异',
        'mixed':'两轮不一致','limited':'证据不足'}
NOTES={'probe':'两轮都有路径绕过同一障碍的两侧，原 AP 下近路和备选路都达标的样本足够，值得比较新位置。',
       'bottleneck':'两轮均多次出现两条路都超限。先排查共同弱段和端点，再决定是否另试位置。',
       'keep':'两轮都发现近路超限、改道达标的样本。先保留现有 AP。',
       'contrast':'两轮都发现近路达标、备选路超限的样本。保留现有差异。',
       'mixed':'两轮结果不同，暂缓换点。有一轮能靠改道达标时，优先保留这项证据。',
       'limited':'抽样没有找到足够证据支持换点。可能存在未采到的路线。'}
CODES=['gain','loss','same','weak','border','open','none']
NAMES=['改道达标','仅近路达标','两路达标','两路超限','临界待核','仅空间分离','未找到明显分离']
PREFER={'keep':'gain','probe':'same','bottleneck':'weak','contrast':'loss'}


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def decision(a,b):
    return a if a==b else 'mixed'


def check_floor(file,key):
    doc=json.loads(file.read_bytes())
    assert doc['key']==key
    p=np.array(doc['nodes'])
    c=np.array(doc['obstacles']).reshape(-1,2)
    rows=doc['rows']
    ods=set()
    examples=[]
    expected=[r['label'] for r in rows]
    stats=summarize(rows)
    assert stats==doc['summary'] and expected==[r['label'] for r in rows]
    for j,r in enumerate(rows):
        a=r['base']
        ids=a['ids']
        k=tuple(sorted((ids[0],ids[-1])))
        assert k not in ods and a['length']>=2-1e-8
        ods.add(k)
        for q in [a]+r['choices']:
            line=q['ids']
            assert (line[0],line[-1])==(ids[0],ids[-1]) and len(line)==len(set(line))
            assert 0<=min(line)<=max(line)<len(p)
            assert abs(np.linalg.norm(np.diff(p[line],axis=0),axis=1).sum()-q['length'])<1e-7
            assert q['length']+1e-7>=a['length'] and q['low']<=q['peak']+1e-8<=q['high']+2e-8
            assert q['state']==('pass' if q['high']<=1.95 else 'over' if q['low']>2.05 else 'border')
        for q in r['choices']:
            assert q['gap']>=1 and q['islands']==enclosed(p[ids][:,[0,2]],p[q['ids']][:,[0,2]],c)
            if not q['islands']:
                continue
            if r['label'] in ('gain','loss') and a['state']==q['state']:
                continue
            if r['label']=='gain' and q['state']!='pass' or r['label']=='loss' and q['state']!='over':
                continue
            examples.append((j,r['label'],a,q))
    # Pick examples only after classification. Keep at most one per label per round.
    displays=[]
    def display(x):
        return dict(length=x['length'],peak=x['peak'],low=x['low'],high=x['high'],
                    path=p[x['ids']][:,[0,2]].round(5).tolist())
    preferred=PREFER.get(stats['group'],'gain')
    for label in dict.fromkeys([preferred]+CODES[:5]):
        choices=[x for x in examples if x[1]==label]
        if not choices:
            continue
        choices.sort(key=lambda x:(x[3]['length']-x[2]['length'],x[0]))
        j,_,a,b=choices[len(choices)//2]
        displays.append(dict(label=label,pair=j+1,base=display(a),other=display(b),gap=b['gap'],
                             centers=c[b['islands']].round(5).tolist()))
    moderate=len({j for j,label,a,b in examples
                  if label=='same' and b['length']<=1.5*a['length']})
    assert moderate<=stats['counts']['same']
    return dict(stats,examples=displays,n=len(rows),nodes=len(p),edges=doc['edges'],
                moderate=moderate),ods,doc['field'],doc['mesh']


def export(root):
    out=dict(manifests=[],config=[],floors={})
    files=[]
    for i in (1,2):
        folder=root/f'run0{i}'
        file=folder/'manifest.json'
        m=json.loads(file.read_bytes())
        assert digest(folder/'config.json')==m['config']
        cfg=json.loads((folder/'config.json').read_bytes())
        assert cfg['radio']==RADIO and cfg['seed']==f'wifinav-floor-probe-0{i}'
        assert len(m['files'])==75
        out['manifests'].append(digest(file))
        out['config'].append(cfg)
        files.append(m['files'])
    assert files[0].keys()==files[1].keys()
    assert all(out['config'][0][k]==out['config'][1][k] for k in cfg if k not in ('source','commit','seed'))
    for key in sorted(files[0]):
        runs=[]
        for i in (1,2):
            path=root/f'run0{i}'/(key+'.json')
            assert digest(path)==files[i-1][key]
            sample,pairs,field,mesh=check_floor(path,key)
            if i==1:
                first=pairs,field,mesh
            runs.append(sample)
        assert first[1:]==(field,mesh) and runs[0]['edges']==runs[1]['edges']
        out['floors'][key]=dict(runs=runs,overlap=len(first[0]&pairs),
                                group=decision(*(r['group'] for r in runs)))
    print(json.dumps(out,allow_nan=False,separators=(',',':')))


def picture(f):
    from PIL import Image
    w,h=f['size']
    v=np.frombuffer(gzip.decompress(base64.b64decode(f['grid'])),dtype='<u2').reshape(h,w)
    assert np.count_nonzero(v)==f['count']
    pix=np.array([[238,242,241],[169,141,192],[137,192,206],[188,224,194]],np.uint8)
    codes=np.where(v==0,0,np.where(v<42500,1,np.where(v<43300,2,3)))
    b=BytesIO()
    Image.fromarray(pix[codes]).save(b,'PNG')
    return dict(image=base64.b64encode(b.getvalue()).decode(),origin=f['origin'],ap=f['ap'][::2])


def render(summary,local,out):
    d=json.loads(summary.read_bytes())
    src=json.loads(local.read_bytes())
    assert src['meta']['signal']==RADIO and src['meta']['grid']==d['config'][0]['grid']
    assert d['floors'].keys()==src['floors'].keys() and len(d['floors'])==75
    # Join original workload counts only after both decisions have been frozen.
    size=Counter(t['stem'] for t in src['tasks'])
    assert sum(size.values())==1000 and set(size)==d['floors'].keys()
    records=[]
    for key,f in d['floors'].items():
        f.update(name=key,tasks=size[key],**picture(src['floors'][key]))
        f['support']=min(r['counts'][PREFER.get(f['group'],'same')] for r in f['runs'])
        records.append(f)
    records.sort(key=lambda f:(list(LABELS).index(f['group']),-f['support'],f['name']))
    out.mkdir(parents=True)
    with (out/'floors.csv').open('x',encoding='utf-8-sig',newline='') as fh:
        w=csv.writer(fh)
        w.writerow(['楼层','初筛','同层正式任务数','两轮重复点对数']+
                   [s+' · '+x for s in ('第一轮','第二轮') for x in ['分组','样本数',*NAMES,'两路达标组1','两路达标组2','绕过障碍数','两路达标且备选路多走不超过50%']])
        for f in records:
            row=[f['name'],LABELS[f['group']],f['tasks'],f['overlap']]
            for r in f['runs']:
                row.extend([LABELS[r['group']],r['n'],*[r['counts'][k] for k in CODES],*r['same'],r['islands'],r['moderate']])
            w.writerow(row)
    context=dict(records=records,labels=LABELS,notes=NOTES,codes=CODES,names=NAMES,
                 manifests=d['manifests'],config=d['config'])
    template=Path(__file__).with_suffix('.html').read_text()
    assert template.count('__DATA__')==1
    (out/'index.html').write_text(template.replace('__DATA__',json.dumps(context,ensure_ascii=False).replace('<',r'\u003c')))


if __name__=='__main__':
    if not __debug__:
        raise RuntimeError('assertions required')
    parser=argparse.ArgumentParser()
    parser.add_argument('cmd',choices=['export','render'])
    parser.add_argument('path',type=Path)
    parser.add_argument('--local',type=Path)
    parser.add_argument('--output',type=Path)
    a=parser.parse_args()
    if a.cmd=='export':
        export(a.path)
    else:
        render(a.path,a.local,a.output)

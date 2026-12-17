"""Offline local report for the spatial recovery and Train screen. No scene assets in Git."""
from collections import Counter
import csv
import hashlib
import json
from pathlib import Path
import sys


def read(p, expected=None):
    data=p.read_bytes()
    if expected:
        assert hashlib.sha256(data).hexdigest()==expected
    return json.loads(data)


def build(root,out):
    historic=read(root.parent/'val2_20261217_qa/val.json','69cda870776c6929c462a7eaa2883f88ff1a69d25e62ef846c4a0a4f050accd5')
    ids={(r['stem'],r['row']):r['id'] for r in historic['tasks']}
    source=read(root/'compare01/summary.json')
    gate=read(root/'gate03/summary.json')
    assert source['detail']==gate['inputs'] and source['signal']==gate['signal']
    detail=read(root/'compare01/detail.json',source['detail'])
    guard={(r['key'],r['row']):r for r in read(root/'gate03/rows.json',gate['rows'])}
    assert len(detail)==len(ids)==len(guard)==1000
    table=[]
    changed=[]
    for r in detail:
        k=r['key'],r['row']
        b=guard[k]
        i=ids[k]
        table.append([i,*k,r['category'],r['repeated'],r['old'],r['current']['peak'],r['simple']['peak'],
                      b['bend'],r['current']['low'],r['current']['high'],b['reason']])
        if 'gaps' in r:
            changed.append(dict(r,id=i,bend=b['bend']))
    assert len(changed)==38
    changed.sort(key=lambda r:r['id'])
    replay=read(root/'ray01/recheck.json')
    rays=[]
    for i,r in enumerate(replay['rows']):
        confirm=read(root/f'confirm{i}/recheck.json')['row']
        assert confirm['idx']==r['idx'] and r['max_delta']<1e-7
        rays.append(dict(sample=r['idx'],saved=r['saved'],fresh=r['fresh'][0],
                         final=confirm['fresh'][0],combined=confirm['pooled'][0],hits=confirm['strong']))
    fixture=read(root/'develop01/summary.json')
    audit=read(root/'tasks01/summary.json')
    result=read(root/'assess01/summary.json',audit['assess'])
    assert fixture==read(root/'develop01/summary.json',audit['dev'])
    pairing=read(root/'pair01/plan.json',result['plan'])
    sites=read(root/'sites.json',pairing['sites'])['sites']
    assert fixture['sites']==pairing['sites'] and fixture['geometry']==pairing['geo']
    train=[]
    probes={}
    for key,r in fixture['results'].items():
        dev=r['dev']
        check=r if dev else result['results'][key]
        if not dev and check['active']:
            scores=read(root/'assess01'/(key+'.json'),check['sha'])['probes']
            assert len(scores)==len(sites[key]['points'])==16
            probes[key]=[dict(row,xyz=site['xyz']) for row,site in zip(scores,sites[key]['points'])]
        j=check['picked']
        site=sites[key]['points'][j]
        number=site['index']+1 if dev else j
        before=r['before'] if dev else check['probes_before']
        reason='试换' if j else ('未找到绕障样例' if not r['geometric'] else
                '原位测试路线已有改道' if before['change'] else '无合格替代')
        train.append(dict(key=key,dev=dev,a=check['a'],b=check['b'],reason=reason,
                          selected=number if j else None,position=site['xyz']))
    assert len(train)==20
    assert sum(t['a']['n'] for t in train if t['dev'])==184
    assert sum(t['a']['n'] for t in train if not t['dev'])==512
    for i,key in enumerate(('a','b')):
        assert all(sum(t[key][k] for t in train if not t['dev'])==v for k,v in result['totals'][i].items())
    assert len(probes)==4 and not any(r['picked'] for r in result['results'].values())
    payload=dict(probes=probes,groups=audit["reports"],changed=changed,rays=rays,train=train,totals=result['totals'],improved=result['improved'],gate=result['gate'])
    template=Path(__file__).with_suffix('.html').read_text()
    out.mkdir(parents=True)
    (out/'index.html').write_text(template.replace('__DATA__',json.dumps(payload,allow_nan=False)),encoding='utf-8')
    with (out/'val1000.csv').open('w',encoding='utf-8-sig',newline='') as fp:
        csv.writer(fp).writerows([['审阅编号','楼层','源行','目标','重复节点','原最长_m','新最长_m','去环后_m',
                                   '允许转弯_m','乐观_m','悲观_m','验收原因'],*sorted(table)])
    print(Counter(t['reason'] for t in train))


if __name__=='__main__':
    build(Path(sys.argv[1]),Path(sys.argv[2]))

"""Screen geometry routes only, then unblind all tasks of the frozen Train floors."""
from pathlib import Path
import sys
import numpy as np

from wifinav_grid2 import checked, digest, load, write, commit, ROOT
from wifinav_train_layout import OLD, SCHEDULE, ARCHIVE
from wifinav_spatial import score

GEO = '86c05a0fc86e34cd2e0a6db1c3e916f49d44a0aa119c8702cdd15f1ba1e532f6'


def inputs(root,key):
    p=root/'geo01'
    src=load(checked(p/'manifest.json',GEO))
    info=load(checked(p/(key+'.json'),src['files'][key]))
    with np.load(checked(p/(key+'.npz'),info['archive'])) as z:
        arrays=dict(z)
    assert key==info['key']
    return info,arrays


def sites(root,out):
    from wifinav_ap_preview import check_mesh, zones, choose
    from run_objectnav_ap_radio import physical_mesh
    import drjit as dr
    dr.set_thread_count(3)
    prior=load(checked(OLD/'radio01/schedule.json',SCHEDULE))
    legacy={f['stem']:f['anchors'] for f in prior['floors']}
    result={}
    for key in load(checked(root/'geo01/manifest.json',GEO))['files']:
        info,z=inputs(root,key)
        g=load(checked(ROOT/info['geometry'],info['sha']))
        fid=key.split('.')[1]
        original,=g['floors'][fid]['candidates']
        pool=legacy[key] if info['dev'] else load(checked(ROOT/info['pool'],info['pool_sha']))['floors'][fid]['candidates']
        xyz=np.array([v['xyz'] for v in pool])
        old,=[i for i,q in enumerate(pool) if q['xyz']==original['xyz']]
        scene=physical_mesh(ROOT/'data/scene_datasets'/g['source_ref'])[0]
        ground,vertical,space,roof=check_mesh(scene,xyz)
        area,d=zones(z['ground'],xyz[:,::2])
        valid=ground & vertical & space & roof & (d<=.03) & (abs(xyz[:,1]-g['floors'][fid]['y'])<=.28)
        bands=np.full(len(xyz),-1)
        for b,idx in enumerate(np.array_split(np.flatnonzero(ground),3)):
            bands[idx]=b
        if info['dev']:
            assert old==0
            selected=[0]+[int(i) for i in np.flatnonzero(valid) if i>0]
        else:
            selected=choose(xyz[:,::2],old,valid,bands,area)
        result[key]=dict(pool=len(pool),valid=int(valid.sum()),original_valid=bool(valid[old]),
                         points=[dict(xyz=pool[i]['xyz'],index=i) for i in selected])
        print(key,len(selected),bool(valid[old]),flush=True)
    write(out,dict(commit=commit(),geometry=GEO,sites=result))


def metrics(lines,z,db,mask,*,scorer=score):
    """No motion extrapolation. Unknown intervals are evaluated at both extremes."""
    def evaluate(e):
        j=e['line']
        a,b=z['offset'][j:j+2]
        part=z['pts'][a+j:b+j+1],z['ids'][a:b],z['length'][a:b]
        return scorer(part,db,mask)
    stats=[]
    obstacles=set()
    extra=[]
    for group in lines:
        base=evaluate(group[0])
        opts=[(e,evaluate(e)) for e in group[1:]]
        candidates=[base]+[v for e,v in opts]
        robust=[(e,v) for e,v in opts if v['high']<=1.95 and base['low']>2.05]
        channel=[(e,v) for e,v in robust if e['islands']]
        if channel:
            e,v=min(channel,key=lambda t:t[1]['length'])
            obstacles.update(e['islands'])
            extra.append(v['length']-base['length'])
        status=('pass' if min(v['high'] for v in candidates)<=2+1e-9 else
                'over' if min(v['low'] for v in candidates)>2+1e-9 else 'unknown')
        stats.append(dict(base=base,options=[v for e,v in opts],status=status,
                          gain=bool(robust),channel=bool(channel)))
    report=dict(n=len(stats),gain=sum(v['gain'] for v in stats),change=len(extra),
                groups=len(obstacles),over=sum(v['status']=='over' for v in stats),
                unknown=sum(v['status']=='unknown' for v in stats),
                extra=float(np.median(extra)) if extra else None)
    return report,stats


def choose_site(rows):
    a=rows[0]
    # Already useful layouts are protected. No extra unresolved pairs can buy a win.
    if a['change']:
        return 0
    eligible=[i for i,b in enumerate(rows) if b['change']>a['change'] and b['groups']>=a['groups']
              and b['over']<=a['over'] and b['unknown']<=a['unknown']
              and b['over']+b['unknown']<=a['over']]
    if not eligible:
        return 0
    return min(eligible,key=lambda i:(-rows[i]['groups'],-rows[i]['change'],-rows[i]['gain'],rows[i]['extra'],i))


def archived(key,site,z):
    folder=OLD/'routes01'
    manifest=load(checked(folder/'manifest.json',ARCHIVE))
    name=key+f".{site['index']+1:02d}"
    rec=load(checked(folder/name/'result.json',manifest['files'][name]))
    g='channel/'+key.split('.')[0]+'.geometry.json'
    f='channel/'+key+'.npz'
    geo=load(checked(folder/name/g,rec['files'][g]))
    assert geo['floors'][key.split('.')[1]]['candidates'][0]['xyz']==site['xyz']
    with np.load(checked(folder/name/f,rec['files'][f])) as field:
        assert np.array_equal(z['rx'],field['xyz']) and np.isfinite(field['clean']).all()
        return field['clean'],field['method']>=3


def baseline(info,z):
    # Missing values have no nominal verdict. Bound them as both severe and clear.
    with np.load(checked(ROOT/info['radio'],info['radio_sha'])) as field:
        assert np.array_equal(z['rx'],field['xyz'])
        return field['clean']


def bounds(groups,z,db,u):
    missing=~np.isfinite(db)
    report,stats=metrics(groups,z,np.where(missing,-75.,db),u|missing)
    if missing.any():
        for row in stats:
            for d in [row['base']]+row['options']:
                for attr in ['peak','exposed']:
                    del d[attr]
    return report,stats


def evaluate(root,out):
    out.mkdir()
    data=load(root/'sites.json')
    assert data['geometry']==GEO
    results={}
    for key,site in data['sites'].items():
        info,z=inputs(root,key)
        if info['dev']:
            fields=[archived(key,s,z) for s in site['points']]
        else:
            fields=[(baseline(info,z),np.zeros(len(z['rx']),bool))]
        reports=[bounds(info['probes'],z,*f)[0] for f in fields]
        picked=choose_site(reports) if site['original_valid'] else 0
        pair=[bounds([t['lines'] for t in info['rows']],z,*fields[i]) for i in (0,picked)]
        for r in pair:
            for t,v in zip(info['rows'],r[1]):
                v['row']=t['row']
        write(out/(key+'.json'),dict(probes=reports,picked=picked,task_results=pair))
        result=dict(dev=info['dev'],valid=site['original_valid'],picked=picked,
                 geometric=sum(any(e['islands'] for e in group) for group in info['probes']),
                 before=reports[0],after=reports[picked],a=pair[0][0],b=pair[1][0])
        results[key]=result
        print(key,result['geometric'],reports[0]['change'],picked,result['a']['change'],result['b']['change'],flush=True)
    write(out/'summary.json',dict(commit=commit(),sites=digest(root/'sites.json'),geometry=GEO,
                                 dev_source=ARCHIVE,results=results))


if __name__=='__main__':
    root=Path(sys.argv[2])
    if sys.argv[1]=='sites':
        assert not (root/'sites.json').exists()
        sites(root,root/'sites.json')
    else:
        evaluate(root,root/sys.argv[1])

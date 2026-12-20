"""Reproduce radio-uncertain pilot records. Log the solver bounds without changing them."""
import sys
import json
from pathlib import Path
import numpy as np
import wifinav_link as link
import wifinav_task_ap as trial
from wifinav_grid2 import load,checked,digest
from wifinav_position import sources,scene,evaluator,tasks
from wifinav_swap_compare import old,PRE,SEGMENTS
from wifinav_trade import offset


def trace_one(d):
    m=load(d/'verified.json')
    rec=load(checked(d/'review/manifest.json',m['review']))
    s=load(checked(d/'review/summary.json',rec['summary']))
    pending=[c for c in s['cases'] if not c['selected_2cm']['confirmed']]
    rows=trial.records(d,'final')
    grid=sources()[0]
    for c in pending:
        k,i=c['floor'],c['row']
        entry=rows[k+'.'+str(c['ap'])]
        original=entry['rows'][i]
        if original['reason']!='radio':
            continue
        job=entry['job']
        g,f,mesh=scene(grid[k])
        prior=old(k)
        assert mesh==job['mesh']==prior['mesh']
        _,fid,rx=trial.inputs(d/'final',job,grid)
        with np.load(checked(Path(entry['source']),entry['signal'])) as z:
            assert np.array_equal(z['xyz'],rx)
            db,u=z['clean'],z['uncertain']
        with np.load(checked(PRE/'base01'/(k+'.npz'),prior['graph'])) as z:
            p,e=z['p'],z['edges']
        y,tol=g['floors'][fid]['y'],g['config']['floor_tolerance_m']
        solver=evaluator(f,y,tol,p,e,rx,db,u,checked(PRE/'base01/segments.so',SEGMENTS),floor_xyz=rx)
        src=[t for t in g['tasks'] if t['floor']==fid and str(t['source_row'])==i]
        calls=[]
        choose=link.choose
        def observed(pt,edges,start,end):
            def monitor(base,solve):
                def audited(cap,worst):
                    b=solve(cap,worst)
                    result=None
                    if b:
                        result={key:b[key] for key in ('length','cost','uncertain','high','exposed')}
                        result['gap']=offset(pt[base['line'],::2],pt[b['line'],::2])[1]
                    calls.append(dict(worst=worst,cap=cap,route=result))
                    return b
                return choose(base,audited)
            link.choose=monitor
            try:
                return solver(pt,edges,start,end)
            finally:
                link.choose=choose
        (_,r),=tasks(f,y,tol,p,e,src,observed)
        assert r['reason']==original['reason'] and r['base']==original['base'] and r['alt']==original['alt']
        print(json.dumps(dict(id=c['id'],ap=c['ap'],review=m['review'],signal=entry['signal'],
            unstable=int(u.sum()),base_unstable=r['base']['uncertain'],calls=calls)))


if __name__=='__main__':
    for src in sys.argv[1:]:
        trace_one(Path(src).resolve())

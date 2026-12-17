"""Recheck the screen's one frozen new site on the same complete Train floor."""
from pathlib import Path
from tempfile import TemporaryDirectory
import os
import sys
import numpy as np
from wifinav_dense_radio import FIRST,inputs,ranges,archive,compute,validate,grouping
from wifinav_grid2 import checked,digest,write,commit,ROOT,load

BATCH=ROOT/'runtime/diagnostics/wifinav_siting_20261217/new02'
PLAN='ecadc843144e58386983156337948fb397fbcc39e7bd3051d1be8961c9eb3ce6'
SRC=ROOT/'runtime/diagnostics/wifinav_dense_20261217'
FULL='a85f17c4bda796f96b551e2559afde8325c1d455104284a9c91f902f33660206'


def source():
    plan=load(checked(BATCH/'fresh/plan.json',PLAN))
    job,=[t for t in plan['jobs'] if t['key']==FIRST]
    cfg=load(checked(SRC/'full/plan.json',FULL))
    with np.load(checked(SRC/'full/grid.npz',cfg['grid'])) as z:
        xyz=z['xyz']
    return job,xyz


def prepare(folder):
    job,xyz=source()
    folder.mkdir()
    write(folder/'plan.json',dict(job=job,n=len(xyz),proposal=PLAN,original=FULL,commit=commit(),
                                  code=digest(Path(__file__))))
    print(digest(folder/'plan.json'))


def run(folder):
    import mitsuba as mi
    mi.set_variant('cuda_ad_mono_polarized')
    from wifinav_radio_fast import initialize
    from audit_objectnav_ap_receiver import make_scene
    initialize()
    job,xyz=source()
    cfg=load(folder/'plan.json')
    pin=digest(folder/'plan.json')
    assert cfg==dict(job=job,n=len(xyz),proposal=PLAN,original=FULL,commit=commit(),code=digest(Path(__file__)))
    _,g,fid,_=inputs(FIRST)
    g['floors'][fid]['candidates']=[job['site']]
    with TemporaryDirectory(dir=folder) as tmp,grouping('pair'):
        world,structure=make_scene(g,Path(tmp))
        for a,b in ranges(len(xyz)):
            out=folder/str(a)
            try:
                out.mkdir()
            except FileExistsError:
                continue
            arrays,stats=compute(world,g,fid,xyz[a:b])
            counts=validate(arrays,b-a)
            sha=archive(out/'rx.npz',**arrays)
            write(out/'done.json',dict(plan=pin,sha=sha,job=job,start=a,end=b,counts=counts,
                                       stats=stats,gpu=os.environ['CUDA_VISIBLE_DEVICES']))
            print(a,b,counts['uncertain'],flush=True)


def receiver(folder):
    from wifinav_dense_check import block
    job,xyz=source()
    cfg=load(folder/'plan.json')
    pin=digest(folder/'plan.json')
    assert cfg['proposal']==PLAN and cfg['original']==FULL and cfg['job']==job and cfg['n']==len(xyz)
    db,u,h=zip(*(block(folder/str(a),pin,dict(job=job,start=a,end=b)) for a,b in ranges(len(xyz))))
    return job,(np.concatenate(db),np.concatenate(u),h)


def check(folder):
    import wifinav_trade as probes
    import wifinav_trade_tasks as tasks
    from wifinav_trade_review import summary
    job,values=receiver(folder)
    _,z=probes.read(SRC,FIRST)
    assert np.array_equal(z['xyz'],source()[1])
    out=folder/'result'
    out.mkdir()
    probes.build(out/'segments.so',False)
    report=dict(commit=commit(),spec=probes.SPEC,nav=probes.NAV,radio=digest(folder/'plan.json'),
                job=job,uncertain=int(values[1].sum()))
    for name,runner in [('map',probes),('tasks',tasks)]:
        target=out/name
        target.mkdir()
        (target/'segments.so').write_bytes((out/'segments.so').read_bytes())
        j,sha=runner.run((target,job['j']),site_field=(job,values))
        data=load(checked(target/f'ap{j}.json',sha))
        rows=data['rows']
        old='run01' if name=='map' else 'tasks02'
        root=SRC.parent/'wifinav_trade_20261217'/old
        manifest=load(checked(root/'manifest.json',('77a1f897d9130cddfb90064acff4c7f23fa54a3985a0e16bff2964c8f62df41f'
            if name=='map' else 'bbdff380b32e0f7f282a97e44eb2f51d53ab7b5451ba0f2e9478c87d836e9000')))
        ref=load(checked(root/'ap0.json',manifest['files']['0']))['rows']
        assert set(rows)==set(ref) and all(v['base']['line']==ref[i]['base']['line'] for i,v in rows.items())
        report[name]=dict(sha=sha,stats=summary(list(rows.values())),original=summary(list(ref.values())))
    write(out/'summary.json',report)
    print(report,digest(out/'summary.json'))


if __name__=='__main__':
    {'prepare':prepare,'run':run,'check':check}[sys.argv[1]](Path(sys.argv[2]))

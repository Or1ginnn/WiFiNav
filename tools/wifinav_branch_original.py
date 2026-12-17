"""Replay the original AP's 34 frozen task routes for the local comparison."""
import numpy as np
from scipy.spatial import cKDTree

from wifinav_dense_report import profile
from wifinav_site_report import floor_map, pack
from wifinav_trade import SRC,FIRST,FULL,NAV,SPEC,read,field,evaluate
from wifinav_grid2 import load,checked,write,digest,commit

MANIFEST='bbdff380b32e0f7f282a97e44eb2f51d53ab7b5451ba0f2e9478c87d836e9000'


def export():
    folder=SRC.parent/'wifinav_trade_20261217/tasks02'
    target=SRC.parent/'wifinav_siting_20261217/original34.json'
    assert not target.exists()
    m=load(checked(folder/'manifest.json',MANIFEST))
    cfg=load(checked(folder/'protocol.json',m['protocol']))
    assert (cfg['key'],cfg['nav'],cfg['radio'],cfg['spec'])==(FIRST,NAV,FULL,SPEC)
    doc=load(checked(folder/'ap0.json',m['files']['0']))
    assert doc['job']['j']==0 and len(doc['rows'])==34
    _,z=read(SRC,FIRST)
    db,u,h=field(SRC,doc['job'],z)
    assert list(h)==doc['blocks']
    tree=cKDTree(z['xyz'][:,::2])
    tasks=[]
    for i,r in doc['rows'].items():
        p=np.vstack((z['p'],r['local']))
        def line(v):
            if v is None:
                return None
            assert evaluate(p,v['line'],tree,db,u)==v
            return dict(profile(v,p,tree,db,u),exposed=v['exposed'])
        tasks.append(dict(id=int(i),kind=r['kind'],category=r['category'],
                          base=line(r['base']),alt=line(r['alt'])))
    write(target,dict(commit=commit(),manifest=MANIFEST,job=doc['job'],spec=SPEC,nav=NAV,
          grid=floor_map(tree.data),db=pack(db.astype('<f4')),unknown=pack(u.astype('u1')),tasks=tasks))
    print(target,digest(target))


if __name__=='__main__':
    export()

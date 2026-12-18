"""Blind screening. Independent OD pairs only. The coarse grid can never authorize a move."""
from pathlib import Path
import sys

import numpy as np
import wifinav_retest_radio as rt
from wifinav_dense_radio import PIN, SOURCE, inputs
from wifinav_hand import PICKS
from wifinav_grid2 import load, checked, archive, digest, write, commit


def prepare(root, split):
    if split=='train':
        m=load(checked(SOURCE/'fresh/plan.json',PIN))
        records=load(checked(SOURCE/'fresh/screen.json',m['screen']))
        floors={k:records[k]['sites'] for k in sorted(PICKS)}
        source=PIN
    else:
        assert split=='val'
        from wifinav_position import sources,BASE
        grid,_=sources()
        source='b964fcd884ce82a8ccc528c93ec3f5a0a055097ac55d47d8dd3ca032eaa86fa1'
        records=load(checked(root.parent/'sites01/sites.json',source))['floors']
        floors={k:[dict(index=t['rank']-1,xyz=t['xyz']) for t in v['points']]
                for k,v in records.items() if v['status']=='compare'}
    root.mkdir()
    geo=root/'geo'
    geo.mkdir()
    files,jobs={},[]
    for k,sites in floors.items():
        if split=='train':
            info,g,fid,_=inputs(k)
            _,z=rt.read(SOURCE/'geo',k)
            x=z['ground']
        else:
            info=grid[k]
            g=load(checked(rt.ROOT/info['geometry'],info['sha']))
            fid=k.split('.')[1]
            x=np.load(checked(BASE/'grids'/(k+'.npy'),info['grid']))[:,::2]
        assert sites[0]['xyz']==g['floors'][fid]['candidates'][0]['xyz']
        assert len({v['index'] for v in sites})==len(sites)
        ij=np.rint((x-x.min(axis=0))/.02).astype(int)
        assert np.max(abs(x-x.min(axis=0)-ij*.02))<1e-6
        used=np.flatnonzero((ij%5==0).all(axis=1))
        rx=np.insert(x[used],1,g['floors'][fid]['y'],axis=1)
        sha=archive(geo/(k+'.npz'),rx=rx,ids=np.arange(len(rx)))
        write(geo/(k+'.json'),dict(geometry=info['geometry'],sha=info['sha'],archive=sha))
        files[k]=digest(geo/(k+'.json'))
        jobs.extend(dict(key=k,j=j,site=site,n=len(rx)) for j,site in enumerate(sites))
    write(geo/'manifest.json',dict(files=files))
    out=root/'fresh'
    out.mkdir()
    write(out/'plan.json',dict(commit=commit(),code=digest(Path(rt.__file__)),scope='fresh',split=split,
          source=source,setup=digest(Path(__file__)),geo=digest(geo/'manifest.json'),jobs=jobs,
          seed=86,primary=[200000,12],specs=rt.SPECS,step=.1,purpose='screen_only'))
    print(len(jobs),sum(j['n'] for j in jobs),digest(out/'plan.json'))


if __name__=='__main__':
    prepare(Path(sys.argv[1]),sys.argv[2])

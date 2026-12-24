"""Build a self-contained local comparison. The stored fields retain full precision."""
import base64
import json
from pathlib import Path
import sys

import numpy as np

from wifinav_channel import MODEL


def build(out):
    folder = out/'floor'
    report = json.loads((folder/'result.json').read_text())
    case = json.loads((out/'result08.json').read_text())
    assert report['model']==case['model']==MODEL
    with np.load(folder/'fields.npz') as z:
        assert z['field']==report['field'] and z['model']==MODEL
        xy = z['xyz'][:,::2]
        origin = xy.min(axis=0)
        ij = np.rint((xy-origin)/.02).astype(int)
        assert len(np.unique(ij,axis=0))==len(xy)==29262
        assert abs(xy-ij*.02-origin).max()<1.e-6
        w,h = ij.max(axis=0)+1
        maps = np.full((2,h,w),np.nan,dtype='<f4')
        for j,key in enumerate(('old','new')):
            maps[j,ij[:,1],ij[:,0]] = z[key]
    jumps = json.loads((folder/'jumps.json').read_text())
    assert jumps['field']==report['field'] and jumps['model']==MODEL
    data = dict(floor=report,case=case,jumps=jumps,origin=origin.tolist(),width=int(w),height=int(h),
                maps=base64.b64encode(maps.tobytes()).decode())
    template = Path(__file__).with_suffix('.html.in').read_text()
    text = json.dumps(data,ensure_ascii=False,separators=(',',':'),allow_nan=False)
    (out/'index.html').write_text(template.replace('__INPUT__',text.replace('<',r'\u003c')))


if __name__=='__main__':
    build(Path(sys.argv[1]))

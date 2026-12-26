"""Compare a native Embree probe experiment to frozen 2 cm gains.

Use the same Mitsuba runtime and surfaces as wifinav_physical_fields.
No outputs are written to the production field cache.
"""
import argparse
import ctypes as ct
from pathlib import Path
import time
import json

import numpy as np

from wifinav_coverage import slab
from wifinav_screen_probes import disk
from wifinav_scene_sweep import FREQ,PROBES,gains


class Native:
    def __init__(self,path,scene,tags,robust=False,threads=1):
        import mitsuba as mi
        lib = self.lib = ct.CDLL(str(Path(path).resolve()))
        p,i = ct.c_void_p,ct.c_int
        lib.build.argtypes = [p,i,p,i,p,i]
        lib.build.restype = p
        lib.destroy.argtypes = [p]
        lib.destroy.restype = None
        lib.run_batch.argtypes = [p,p,p,i,ct.c_double,p,i,p,i]
        lib.run_batch.restype = i
        if len(scene.shapes())!=1:
            raise ValueError('expected structural triangle mesh')
        mesh = mi.traverse(scene.shapes()[0])
        v = np.ascontiguousarray(mesh['vertex_positions'],dtype=np.float32).reshape(-1,3)
        f = np.ascontiguousarray(mesh['faces'],dtype=np.uint32).reshape(-1,3)
        t = np.ascontiguousarray(tags,dtype=np.uint8)
        if (len(f)!=len(t) or not len(t) or t.max()>2 or f.max()>=len(v)
                or not np.isfinite(v).all() or not 1<=threads<=3):
            raise ValueError('unexpected scene')
        self.disk = np.ascontiguousarray(disk(PROBES),dtype=np.float64)
        self.threads = threads
        self.ptr = lib.build(v.ctypes.data,len(v),f.ctypes.data,len(f),t.ctypes.data,int(robust))
        if not self.ptr:
            raise RuntimeError('failed to construct Embree geometry')

    def __del__(self):
        if getattr(self, "ptr", None):
            self.close()

    def close(self):
        if self.ptr:
            self.lib.destroy(self.ptr)
            self.ptr = None

    def gains(self,tx,rx):
        x = np.ascontiguousarray(tx,dtype=np.float64)
        y = np.ascontiguousarray(rx,dtype=np.float64)
        if (not self.ptr or x.shape!=(3,) or y.ndim!=2 or y.shape[1]!=3
                or not np.isfinite(y).all() or not np.isfinite(x).all()):
            raise ValueError('wrong AP or RX')
        total = np.zeros((len(y),3),np.int32)
        status = self.lib.run_batch(self.ptr,x.ctypes.data,y.ctypes.data,len(y),299792458./FREQ,
                                    self.disk.ctypes.data,PROBES,total.ctypes.data,self.threads)
        if status:
            raise ValueError('failed batch',status)
        free = -20*np.log10(4*np.pi*np.linalg.norm(y-x,axis=1)*FREQ/299792458.)
        return free-(total/PROBES)@slab(FREQ)


def evaluate(args):
    from wifinav_physical_fields import context
    for key in args.floors:
        t,r,s,l,_,_ = context(args.quality,key)
        with np.load(args.fields/'fields'/(key+'.npz')) as z:
            ref = z['gains']
        taken = min(len(r),args.n)
        idx = np.linspace(0,len(r)-1,taken,dtype=int)
        rx = r[idx]
        ref = ref[:,idx]
        methods = ['original'] if args.direct else []
        methods.extend(args.flags)
        for method in methods:
            backend = None
            if method=='original':
                def fn(a,r):
                    return gains(s,l,a,r)
            else:
                backend = Native(args.so,s,l,robust=method=='robust',threads=args.threads)
                fn = backend.gains
            fn(t[0],rx[:min(128,len(rx))])
            start = time.monotonic()
            rows = np.stack([np.concatenate([fn(tx,rx[i:i+5120]) for i in range(0,len(rx),5120)])
                             for tx in t])
            elapsed = time.monotonic()-start
            if backend:
                backend.close()
            diff = abs(rows-ref)
            if not np.isfinite(diff).all():
                raise ValueError('nonfinite comparison')
            print(json.dumps(dict(key=key,mode=method,n=rows.size,threads=args.threads,
                seconds=elapsed,rate=rows.size/elapsed,neq=int((diff>0).sum()),
                over_1e8=int((diff>1.e-8).sum()),mae=float(diff.mean()),maximum=float(diff.max()),
                ex=[(int(i),int(idx[j]),float(rows[i,j]-ref[i,j]))
                    for i,j in np.argwhere(diff>1.e-8)[:6]])),flush=True)


if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ('quality','fields','so'):
        parser.add_argument(key,type=Path)
    parser.add_argument('floors',nargs='+')
    parser.add_argument('--threads',type=int,default=2)
    parser.add_argument('--n',type=int,default=5120)
    parser.add_argument('--flags',nargs='+',default=['normal','robust'],choices=['normal','robust'])
    parser.add_argument('--direct',action='store_true')
    evaluate(parser.parse_args())

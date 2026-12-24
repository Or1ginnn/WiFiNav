"""Paired 2 cm pilot with immutable per-block paths, independent of the AP47 queue."""
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from hashlib import sha256
import fcntl
import io
import json
import os
import sqlite3
import sys
import time

import numpy as np

KEY = 'bCPU9suPUw9.L1.42'
FLOOR = KEY.rsplit('.',1)[0]
BLOCK = 160


def source():
    import wifinav_ap47 as a
    root = a.directory(6)
    plan = a.read(root)
    report = a.verified(root)
    job = a.frozen(root,plan)['jobs'][KEY]
    g, fid, xyz = a.h.trial.inputs(a.h.BASE/'grids',job,a.h.sources()[0])
    assert len(xyz)==29262 and g['floors'][fid]['candidates'][0]['xyz']==job['site']['xyz']
    return root, plan, report, job, g, fid, xyz


def prep(out):
    from wifinav_channel import MODEL
    root, _, report, job, g, fid, xyz = source()
    frozen, u = np.full(len(xyz),np.nan), np.ones(len(xyz),bool)
    with closing(sqlite3.connect((root/'fine/blocks.sqlite').as_uri()+'?mode=ro',uri=True)) as con:
        for raw, pin, pool in con.execute('SELECT data,sha,pool FROM blocks WHERE name=?',(KEY,)):
            assert sha256(raw).hexdigest()==pin and pool==report['fine']
            with np.load(io.BytesIO(raw)) as z:
                assert not len(z['hard'])
                frozen[z['ids']], u[z['ids']] = z['clean'], z['uncertain']
    assert not u.any() and sha256(frozen.tobytes()+u.tobytes()).hexdigest()==report['fields'][KEY]
    out.mkdir()
    np.savez(out/'inputs.npz',xyz=xyz,frozen=frozen)
    meta = dict(key=KEY, model=MODEL, g=g, fid=fid, site=job['site'], block=BLOCK, field=report['fields'][KEY],
                inputs=sha256((out/'inputs.npz').read_bytes()).hexdigest())
    (out/'meta.json').write_text(json.dumps(meta, allow_nan=False))


def work(out):
    assert os.environ['CUDA_VISIBLE_DEVICES']==''
    os.environ['WIFINAV_RAY_VARIANT']='llvm_ad_mono_polarized'
    import mitsuba as mi
    mi.set_variant('llvm_ad_mono_polarized')
    import drjit as dr
    from wifinav_channel import MODEL, FREQUENCIES, WAVELENGTH, TX_DBM, passband_taps
    from wifinav_radio_fast import initialize, solve_once, powers, Saturated, WIDE, columns
    from objectnav_receiver_v2 import unique_rays
    from audit_objectnav_ap_receiver import make_scene
    from run_objectnav_ap_radio import habitat_to_glb
    from sionna.rt.constants import InteractionType
    initialize()
    dr.set_thread_count(2)
    begin = time.monotonic()
    meta = json.loads((out/'meta.json').read_text())
    assert meta['key']==KEY and meta['model']==MODEL and meta['block']==BLOCK
    assert meta['inputs']==sha256((out/'inputs.npz').read_bytes()).hexdigest()
    with np.load(out/'inputs.npz') as src:
        xyz = src['xyz']
    g = meta['g']
    tx = habitat_to_glb([meta['site']['xyz']],g['config']['ap_height_above_floor_m'])[0]
    sides = np.array([[-1,-1],[-1,1],[1,-1],[1,1]])*WAVELENGTH/4
    rx = habitat_to_glb(xyz,g['config']['rx_height_above_floor_m'])
    with TemporaryDirectory(dir=out) as tmp, (out/'jobs.lock').open('a+b') as lock:
        world, structure = make_scene(g, Path(tmp))

        def batch(points):
            try:
                paths, timing = solve_once(world,points,tx,WIDE,[])
            except Saturated:
                assert len(points)>1
                for part in np.array_split(points,2):
                    yield from batch(part)
                return
            result = powers(paths,timing)
            valid = np.asarray(paths.valid)[:,0,:]
            indexes = columns(np.asarray(paths._rx_ind),np.asarray(paths._path_ind),valid.shape)
            types = np.asarray(paths.interactions)[:,:,0,:]
            verts = np.asarray(paths.vertices)[:,:,0,:,:]
            ar, ai = paths.a
            gains = np.asarray(ar)[:,0,0,0,:].astype(float)+1j*np.asarray(ai)[:,0,0,0,:].astype(float)
            tau, theta, phi = [np.asarray(x)[:,0,:] for x in (paths.tau,paths.theta_r,paths.phi_r)]
            for j, (db,n) in enumerate(result):
                ix = indexes[j]
                if not len(ix):
                    yield np.nan, np.nan, []
                    continue
                seq = types[:,j,ix]
                keep = unique_rays(seq,verts[:,j,ix,:],tau[j,ix],np.any(seq & InteractionType.SPECULAR,axis=0))
                ix = ix[keep]
                assert n==len(ix)
                a, d, t, p = gains[j,ix], tau[j,ix].astype(float), theta[j,ix], phi[j,ix]
                directions = np.column_stack((np.sin(t)*np.cos(p),np.sin(t)*np.sin(p)))
                array = np.exp(2j*np.pi/WAVELENGTH*(sides @ directions.T))
                old = array @ (a[:,None]*np.exp(-2j*np.pi*d[:,None]*FREQUENCIES))
                prev = TX_DBM + 10*np.log10(np.mean(abs(old)**2))
                check = TX_DBM + 10*np.log10(np.mean(abs(array @ passband_taps(a,d))**2))
                assert abs(check-db)<1e-6
                yield db, prev, np.column_stack((a.real,a.imag,d,t,p)).tolist()

        for start in range(0,len(rx),BLOCK):
            target = out/f'{start:06}.npz'
            if target.exists():
                continue
            try:
                fcntl.lockf(lock,fcntl.LOCK_EX|fcntl.LOCK_NB,1,start)
            except BlockingIOError:
                continue
            try:
                if target.exists():
                    continue
                old, new, paths, offsets = [], [], [], [0]
                pts = rx[start:start+BLOCK]
                for j in range(0,len(pts),16):
                    for value, baseline, rays in batch(pts[j:j+16]):
                        old.append(baseline)
                        new.append(value)
                        paths.extend(rays)
                        offsets.append(len(paths))
                assert len(new)==len(pts)
                buf = io.BytesIO()
                np.savez_compressed(buf, start=start, model=MODEL, field=meta['field'],
                                    old=old, new=new, paths=np.array(paths), offsets=offsets)
                raw = buf.getvalue()
                pending = target.with_suffix('.part')
                pending.write_bytes(raw)
                pending.rename(target)
                print(start,len(pts),sha256(raw).hexdigest(),round(time.monotonic()-begin,1),flush=True)
            finally:
                fcntl.lockf(lock,fcntl.LOCK_UN,1,start)


if __name__=='__main__':
    assert __debug__
    {'prep':prep,'work':work}[sys.argv[2]](Path(sys.argv[1]))

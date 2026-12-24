"""Render the actual HM3D visual mesh and the structure fed to the radio solver.
Only camera images and derived fields are needed by the private offline viewer.
"""
import base64
from hashlib import sha256
import json
from pathlib import Path
import sys

import numpy as np

PADDING = 28
GRID = .02


def inputs(folder):
    meta = json.loads((folder/'meta.json').read_text())
    with np.load(folder/'fields.npz') as z:
        assert z['field']==meta['field'] and z['model']==meta['model']
        xyz = z['xyz']
        old = z['new']  # carrier-corrected pilot, without diffraction
    assert len(xyz)==29262 and meta['key']=='bCPU9suPUw9.L1.42'
    flat = xyz[:,::2]
    lo = flat.min(0)
    ij = np.rint((flat-lo)/GRID).astype(int)
    assert np.max(abs(lo+ij*GRID-flat))<1.e-5 and len(np.unique(ij,axis=0))==len(flat)
    origin = lo-(PADDING+.5)*GRID
    size = ij.max(0)+2*PADDING+1
    return meta,xyz,old,ij+PADDING,origin,size


def visual(folder, dest):
    import os
    assert os.environ['CUDA_VISIBLE_DEVICES']==''
    import mitsuba as mi
    mi.set_variant('llvm_ad_mono_polarized')
    import drjit as dr
    dr.set_thread_count(3)
    from PIL import Image
    from export_ap_review_scene_views import physical_mesh, Textures, render_floor
    from audit_objectnav_ap_receiver import make_scene
    from run_objectnav_ap_radio import habitat_to_glb
    from run_rss_multiwall_pilot import CATEGORIES
    meta,xyz,old,ij,origin,size = inputs(folder)
    g = meta['g']
    asset = Path('data/scene_datasets')/g['source_ref']
    assert sha256(asset.read_bytes()).hexdigest()==g['source_sha256'][str(asset)]
    physical = physical_mesh(asset)
    textures = Textures(asset.read_bytes(),Path('runtime/tools/basisu_v1_60/decode_basis_ppm'))
    world,structure = make_scene(g,dest)
    source = mi.traverse(structure.scene.shapes()[0])
    radio = mi.traverse(world.mi_scene.shapes()[0])
    for key in ('vertex_positions','faces'):
        assert np.array_equal(np.asarray(radio[key]),np.asarray(source[key]))
    y = g['floors'][meta['fid']]['y']
    cfg = g['config']
    tx = habitat_to_glb([meta['site']['xyz']],cfg['ap_height_above_floor_m'])[0]
    rx = habitat_to_glb(xyz,cfg['rx_height_above_floor_m'])
    assert np.ptp(rx[:,2])<1.e-5
    info = dict(key=meta['key'],field=meta['field'],sha=g['source_sha256'][str(asset)],
                visual_faces=len(physical[1]),radio_faces=len(structure.tags),
                categories={v:int(sum(structure.tags==i)) for i,v in enumerate(CATEGORIES)},
                tx=tx.tolist(),rx_height=float(rx[0,2]-y),floor_y=y,
                origin=origin.tolist(),size=size.tolist())
    print(info)
    # Render at four texture pixels per radio cell, centered on the radio lattice.
    step = GRID/2
    tile = dict(floor_y=y,width=int(size[0]*2),height=int(size[1]*2),
                meters_per_pixel=step,first_center_xz=(origin+step/2).tolist())
    top = render_floor(physical,tile,textures)
    assert np.allclose(top['top_left_xz'],origin) and top['width']==size[0]*4
    (dest/'top.webp').write_bytes(base64.b64decode(top['rgba_webp_base64']))
    info['visible_pixels'] = top['visible_pixels']
    info['textured_pixels'] = top['textured_pixels']
    (dest/'view.json').write_text(json.dumps(info))
    print('top',top['width'],top['height'],top['visible_pixels'])
    # Cross-check the two GLBs. The visual geometry is used only for the view.
    from scipy.spatial import cKDTree
    full = mi.traverse(physical[0].shapes()[0])
    def faces(p):
        vv = np.asarray(p['vertex_positions']).reshape(-1,3).astype(float)
        return vv[np.asarray(p['faces']).reshape(-1,3)]
    ch,all_faces = faces(source),faces(full)
    ds,ids = cKDTree(all_faces.mean(1)).query(ch.mean(1))
    info['matched_centers'] = int((ds<.001).sum())
    info['center_error_p99_m'] = float(np.quantile(ds,.99))
    print('matched centers',info['matched_centers'],info['center_error_p99_m'])
    # Camera origins are tied to the radio lattice. Look targets are specified in
    # centimetres from the top-left corner of this registered floor cutaway.
    scene,materials,names = physical
    frames = []
    for ix,aim in [(25191,(162,296)),(24497,(341,303)),(15802,(790,476)),
                   (17485,(656,143)),(21578,(614,493)),(7169,(656,130)),(14152,(770,308))]:
        eye = rx[ix].copy()
        eye[2] = y+1.35
        dx,dz = np.array(aim)/100+origin-xyz[ix,::2]
        forward = np.array([dx,-dz,-.14*np.hypot(dx,dz)])
        forward /= np.linalg.norm(forward)
        right = np.cross(forward,[0,0,1])
        right /= np.linalg.norm(right)
        up = np.cross(right,forward)
        width,height = 960,540
        v,u = np.mgrid[0:height,0:width].reshape(2,-1)
        factor = np.tan(np.radians(45))*2/width
        rays = forward+(u[:,None]+.5-width/2)*factor*right-(v[:,None]+.5-height/2)*factor*up
        rays /= np.linalg.norm(rays,axis=1)[:,None]
        camera = mi.Ray3f(mi.Point3f(*eye.tolist()),mi.Vector3f(*np.ascontiguousarray(rays.T,dtype=np.float32)))
        hit = scene.ray_intersect(camera)
        valid = np.asarray(hit.is_valid())
        img = np.full((len(u),3),[221,229,234],dtype=np.uint8)
        vf = float(valid.mean())
        mid = materials[np.asarray(hit.prim_index)[valid]]
        visible = np.flatnonzero(valid)
        uv = np.column_stack((np.asarray(hit.uv.x),np.asarray(hit.uv.y)))
        for mat in np.unique(mid):
            ids = visible[mid==mat]
            colors,_ = textures.colors(names[mat],uv[ids])
            img[ids] = np.clip(colors,0,255)
        Image.fromarray(img.reshape(height,width,3)).save(dest/f'{ix}-visual.webp',quality=92)
        hit = world.mi_scene.ray_intersect(camera)
        valid = np.asarray(hit.is_valid())
        imgs = np.full((len(u),3),[232,238,241],dtype=np.uint8)
        mat = structure.tags[np.asarray(hit.prim_index)[valid]]
        assert tuple(CATEGORIES)==('wall','door','window')
        # Display the source labels even though the simulation assigns one material.
        palette = np.array([[148,184,201],[230,159,82],[67,195,164]])
        normal = np.column_stack([np.asarray(v)[valid] for v in (hit.n.x,hit.n.y,hit.n.z)])
        distance = np.asarray(hit.t)[valid]
        shade = (.60+.47*abs((normal*rays[valid]).sum(1)))*np.exp(-.055*distance)
        imgs[valid] = (palette[mat]*shade[:,None]).clip(0,255)
        Image.fromarray(imgs.reshape(height,width,3)).save(dest/f'{ix}-structure.webp',quality=94)
        frames.append(dict(ix=ix,xz=xyz[ix,::2].tolist(),heading=[float(forward[0]),float(-forward[1])],
                           eye=eye.tolist(),visual_fraction=vf,radio_fraction=float(valid.mean())))
        print(ix,frames[-1]['visual_fraction'],frames[-1]['radio_fraction'])
    info['frames'] = frames
    (dest/'view.json').write_text(json.dumps(info))


def oblique(folder,dest):
    import os
    assert os.environ['CUDA_VISIBLE_DEVICES']==''
    import mitsuba as mi
    mi.set_variant('llvm_ad_mono_polarized')
    import drjit as dr
    dr.set_thread_count(3)
    from PIL import Image
    from export_ap_review_scene_views import physical_mesh, Textures
    from audit_objectnav_ap_receiver import make_scene
    meta,xyz,old,ij,origin,size = inputs(folder)
    g = meta['g']
    asset = Path('data/scene_datasets')/g['source_ref']
    assert sha256(asset.read_bytes()).hexdigest()==g['source_sha256'][str(asset)]
    scene,materials,names = physical_mesh(asset)
    textures = Textures(asset.read_bytes(),Path('runtime/tools/basisu_v1_60/decode_basis_ppm'))
    world,structure = make_scene(g,dest)
    y = g['floors'][meta['fid']]['y']
    x0,z0 = origin+size*GRID/2
    pitch,az = np.radians([52.,-16.])
    right = np.array([np.cos(az),-np.sin(az),0.])
    front = np.array([np.sin(az)*np.cos(pitch),np.cos(az)*np.cos(pitch),-np.sin(pitch)])
    up = np.cross(right,front)
    pivot = np.array([x0,-z0,y+.65])
    w,h,scale = 1680,1190,146
    def project(point):
        d = point-pivot
        return [float(w/2+scale*(right@d)),float(h/2-scale*(up@d))]
    def gl(xz,height):
        return np.array([xz[0],-xz[1],height])
    tile = np.zeros(tuple(size),np.uint16)
    tile[tuple(ij.T)] = np.arange(1,len(ij)+1)
    idx = np.zeros((h,w),dtype=np.uint16)
    tags = np.full((h,w),-1,np.int32)
    uv = np.zeros((h,w,2),np.float32)
    structural = np.zeros((h,w,4),np.uint8)
    zplane = y+g['config']['rx_height_above_floor_m']
    for lo in range(0,h,80):
        hi = min(lo+80,h)
        v,u = np.mgrid[lo:hi,0:w].reshape(2,-1)
        a = pivot + (u[:,None]+.5-w/2)/scale*right + (h/2-v[:,None]-.5)/scale*up
        src = a + (y+1.68-a[:,2:])/front[2]*front
        rays = mi.Ray3f(mi.Point3f(*np.ascontiguousarray(src.T,dtype=np.float32)),mi.Vector3f(*front.tolist()))
        hit = scene.ray_intersect(rays)
        elev = np.asarray(hit.p.z)
        visible = np.asarray(hit.is_valid())&(elev>=y-.36)
        tags[lo:hi].flat[np.flatnonzero(visible)] = materials[np.asarray(hit.prim_index)[visible]]
        uv[lo:hi].reshape(-1,2)[visible] = np.column_stack([np.asarray(v)[visible] for v in (hit.uv.x,hit.uv.y)])
        sample = a + (zplane-a[:,2:])/front[2]*front
        cell = np.floor((sample[:,[0,1]]*[1,-1]-origin)/GRID).astype(int)
        ok = (cell>=0).all(1)&(cell<size).all(1)&(~visible|(elev<=zplane))
        idx[lo:hi].flat[np.flatnonzero(ok)] = tile[tuple(cell[ok].T)]
        hi2 = world.mi_scene.ray_intersect(rays)
        present = np.asarray(hi2.is_valid())&(np.asarray(hi2.p.z)>=y-.36)
        label = structure.tags[np.asarray(hi2.prim_index)[present]]
        normal = np.column_stack([np.asarray(v)[present] for v in (hi2.n.x,hi2.n.y,hi2.n.z)])
        shade = .64+.58*abs(normal@front)
        st = np.array([[148,184,201],[230,159,82],[67,195,164]])[label]
        structural[lo:hi].reshape(-1,4)[present] = np.column_stack(((st*shade[:,None]).clip(0,255),np.full(len(st),255)))
    im = np.zeros((h,w,4),np.uint8)
    for mat in np.unique(tags[tags>=0]):
        active = tags==mat
        vals,_ = textures.colors(names[mat],uv[active])
        im[active] = np.column_stack((vals.clip(0,255),np.full(len(vals),255)))
    Image.fromarray(im).save(dest/'oblique.webp',quality=94)
    Image.fromarray(structural).save(dest/'wire.webp',quality=94)
    rgb = np.zeros((h,w,3),np.uint8)
    rgb[...,0] = idx%256
    rgb[...,1] = idx//256
    Image.fromarray(rgb).save(dest/'ids.png')
    tx = np.asarray(meta['site']['xyz'])
    view = dict(origin=origin.tolist(),field=meta['field'],shape=[w,h],scale=scale,
                ap=project(gl(tx[::2],tx[1]+g['config']['ap_height_above_floor_m'])),
                apbase=project(gl(tx[::2],tx[1])),shown=int(len(np.unique(idx))-1),
                frames={int(i):project(gl(xyz[i,::2],zplane)) for i in [25191,24497,15802,17485,21578,7169,14152]})
    print(view)
    (dest/'oblique.json').write_text(json.dumps(view))


def combine(folder,dest):
    meta,xyz,old,ij,origin,size = inputs(folder)
    db = np.full(len(xyz),np.nan)
    nd = np.zeros(len(db),int)
    count = np.zeros(len(db),int)
    for i,ids in enumerate(np.array_split(np.arange(len(db)),24)):
        block = dest/f'weld-full-tile-200000-120-1-{i}-24.npz'
        with np.load(block) as v:
            assert v['model']==meta['model'] and v['field']==meta['field']
            assert np.array_equal(ids,v['ids'])
            db[ids],nd[ids],count[ids] = v['db'],v['diff'],v['count']
    assert (count>0).all() and np.isfinite(db).all() and (nd<=count).all()
    # Check a separately simulated region from the previous diagnostic.
    matches = []
    for f in sorted((dest.parent/'signal').glob('weld-tile-200000-120-1-*.npz')):
        with np.load(f) as v:
            assert v['field']==meta['field'] and v['model']==meta['model']
            matches.extend(zip(v['ids'],v['db']))
    assert len(matches)==len(set(i for i,d in matches))==2715
    err = max(abs(db[i]-d) for i,d in matches)
    print('repeat maximum dB error',err)
    grid = np.full(tuple(size),-1)
    grid[tuple(ij.T)] = np.arange(len(xyz))
    i = np.r_[grid[:-1].ravel(),grid[:,:-1].ravel()]
    j = np.r_[grid[1:].ravel(),grid[:,1:].ravel()]
    valid = (i>=0)&(j>=0)
    assert valid.sum()==57047
    summary = dict(field=meta['field'],model=meta['model'],points=len(db),edges=int(valid.sum()),
                   repeat_error=float(err),threshold_flips=int(((db<-75)!=(old<-75)).sum()))
    for k,v in [('base',old),('trial',db)]:
        delta = abs(v[i[valid]]-v[j[valid]])
        summary[k] = dict(weak=int((v<-75).sum()),p10=float(np.percentile(v,10)),median=float(np.median(v)),
                          jumps=int((delta>=10).sum()),large=int((delta>=30).sum()),
                          p95=float(np.percentile(delta,95)),max=float(delta.max()))
    np.savez_compressed(dest/'signals.npz',xyz=xyz,base=old,trial=db,ij=ij,field=meta['field'],
                        diffracted=nd,count=count,model=meta['model'])
    (dest/'results.json').write_text(json.dumps(summary,indent=2,allow_nan=False))
    print(summary)


def build(folder,dest):
    meta,xyz,old,ij,origin,size = inputs(folder)
    view = json.loads((dest/'view.json').read_text())
    angle = json.loads((dest/'oblique.json').read_text())
    stats = json.loads((dest/'results.json').read_text())
    assert meta['field']==view['field']==angle['field']==stats['field']
    assert np.allclose(view['origin'],origin) and np.array_equal(view['size'],size)
    assert view['matched_centers']==view['radio_faces']
    with np.load(dest/'signals.npz') as z:
        assert np.array_equal(z['xyz'],xyz) and np.array_equal(z['base'],old)
        values = np.column_stack((ij,old.round(4),z['trial'].round(4))).tolist()
    def inline(name):
        ext = name.rsplit('.',1)[1]
        return f'data:image/{ext};base64,'+base64.b64encode((dest/name).read_bytes()).decode()
    media = {k:inline(k+'.webp') for k in ['top','oblique','wire']}
    media['ids'] = inline('ids.png')
    for frame in view['frames']:
        ix = frame['ix']
        for label in ('visual','structure'):
            frame[label] = inline(f'{ix}-{label}.webp')
    view['frames'] = [next(f for f in view['frames'] if f['ix']==i) for i in (24497,14152,7169,21578)]
    data = dict(view=view,angle=angle,media=media,stats=stats,values=values)
    html = Path(__file__).with_suffix('.html.in').read_text()
    (dest/'index.html').write_text(html.replace('__SCENE__',json.dumps(data,allow_nan=False,separators=(',',':'))))


if __name__=='__main__':
    assert __debug__
    {'visual':visual,'oblique':oblique,'combine':combine,'build':build}[sys.argv[1]](
        Path(sys.argv[2]).resolve(),Path(sys.argv[3]).resolve())

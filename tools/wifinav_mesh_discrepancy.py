"""Read-only HM3D semantic/basis triangle comparison. Emit statistics to stdout.

Run with the frozen geometry directory as argument. A link hit means only that
its straight segment crosses a discrepant triangle. No power estimate, promotion
of a quarantined scene, or transfer of semantic classes is performed.
"""
import csv
import json
from pathlib import Path
import sys

import numpy as np

from wifinav_scene_quality import checked, hit, load, mesh, path_samples, scene, sha


def compare(v, b):
    # Exact unordered triples of float32 vertices. Include multiplicity changes
    # conservatively by flagging every occurrence of a changed triangle.
    all_tri = np.concatenate([v, b]).astype(np.float32, copy=False)
    all_tri[all_tri == 0] = 0
    triples = all_tri.reshape(-1, 3).view('V12').reshape(-1, 3)
    keys = np.sort(triples, axis=1).view('V36').ravel()
    ids, inv = np.unique(keys, return_inverse=True)
    s, t = inv[:len(v)], inv[len(v):]
    different = np.bincount(s, minlength=len(ids)) != np.bincount(t, minlength=len(ids))
    return different[s], different[t]


def stats(tri):
    if not len(tri):
        return dict(faces=0, area_m2=0.)
    n = np.cross(tri[:,1]-tri[:,0], tri[:,2]-tri[:,0])
    return dict(faces=len(tri), area_m2=float(np.linalg.norm(n, axis=1).sum(dtype=float)/2),
                z_m=[float(tri[:,:,2].min()), float(tri[:,:,2].max())])


def support(tri, reference):
    # A near-coincident surface could indicate retriangulation, but a centroid
    # probe alone cannot certify coverage of the whole face or label agreement.
    n = np.cross(tri[:,1]-tri[:,0], tri[:,2]-tri[:,0])
    valid = np.linalg.norm(n, axis=1) > 0
    n = n[valid] / np.linalg.norm(n[valid], axis=1)[:,None]
    loc = tri[valid].mean(axis=1)
    result = dict(valid=len(loc))
    for mm in (2, 20, 100):
        d = n * (mm/1000.)
        result[f'without_surface_{mm}mm'] = int((~hit(reference, loc-d, loc+d)).sum())
    return result


def lateral_hits(surfaces, origin, rx):
    from wifinav_screen_probes import disk, links
    offsets = disk(192)
    arrays = {k:np.zeros(len(rx), np.int32) for k in surfaces}
    for begin in range(0, len(rx), 512):
        group = rx[begin:begin+512]
        chain = iter(links(origin, np.tile(group, (len(offsets), 1)), 299792458./5210000000,
                           np.repeat(offsets, len(group), axis=0)))
        start = next(chain)
        blocked = {k:np.zeros(len(start), bool) for k in surfaces}
        for end in chain:
            for key, surface in surfaces.items():
                blocked[key] |= hit(surface, start, end)
            start = end
        for key, values in blocked.items():
            arrays[key][begin:begin+len(group)] = values.reshape(len(offsets), -1).sum(axis=0)
    return arrays


def floor(record, surfaces):
    from run_objectnav_ap_radio import habitat_to_glb
    selected = record['selected']
    tx = habitat_to_glb([record['sites'][key] for key in selected], 0.) + [0., 0., 1.6]
    grid = np.load(checked(Path(record['grid']), record['sha']), allow_pickle=False)
    if np.ptp(grid[:,1]) > 1.e-4:
        raise ValueError('inconsistent grid elevations')
    height = float(grid[0,1])
    rows = list(record['paths'])
    points = [path_samples(record['paths'][row], height)[0] for row in rows]
    rx = np.concatenate(points) + [0., 0., .6]
    limits = np.cumsum([0] + [len(p) for p in points])
    result = dict(receiver_z_m=height+.6, transmitter_z_m=dict(zip(selected, tx[:,2].tolist())),
                  paths=len(rows), selected=selected, assigned_samples=len(rx),
                  all_site_path_samples=len(rx)*len(selected), discrepancies={},
                  grid_cells=len(grid), probes_per_path_sample=192, carrier_hz=5210000000)
    grid_rx = habitat_to_glb(grid, .6)
    lateral = {site:lateral_hits(surfaces, origin, rx) for site,origin in zip(selected,tx)}
    for label, surf in surfaces.items():
        hits = {site:hit(surf, origin, rx) for site, origin in zip(selected, tx)}
        links, assigned = {}, {}
        for i, row in enumerate(rows):
            for site in selected:
                count = int(hits[site][limits[i]:limits[i+1]].sum())
                if count:
                    links.setdefault(site, {})[row] = count
                    if site == record['picks'][row]:
                        assigned[row] = count
        probes = {site:values[label] for site,values in lateral.items()}
        assigned_probes = np.concatenate([probes[record['picks'][row]][limits[i]:limits[i+1]]
                                          for i,row in enumerate(rows)])
        result['discrepancies'][label] = dict(all_hits=sum(int(h.sum()) for h in hits.values()),
                                             grid_direct_hits={site:int(hit(surf,origin,grid_rx).sum())
                                                               for site,origin in zip(selected,tx)},
                                             all_probe_hits=sum(int(a.sum()) for a in probes.values()),
                                             all_probe_links=sum(int((a>0).sum()) for a in probes.values()),
                                             assigned_probe_hits=int(assigned_probes.sum()),
                                             assigned_probe_links=int((assigned_probes>0).sum()),
                                             probe_links_by_site={site:{row:int((a[limits[i]:limits[i+1]]>0).sum())
                                                                       for i,row in enumerate(rows)
                                                                       if a[limits[i]:limits[i+1]].any()}
                                                                  for site,a in probes.items() if a.any()},
                                             assigned_hits=sum(assigned.values()),
                                             assigned_rows=assigned, by_site=links)
    return result


def inspect(root, data, building):
    q = load(root/(building+'.json'))
    if q['input_sha'] != sha(root/'input.json') or q['mixed']:
        raise ValueError('unverified sources or mixed labels')
    files = {Path(k).name[len(building)+1:]:checked(Path(k), val) for k,val in q['files'].items()}
    v, colors = mesh(files['semantic.glb'], True)
    b, _ = mesh(files['basis.glb'])
    s, t = compare(v, b)
    names = {int(r[1],16):r[2].strip().lower() for r in
             csv.reader(files['semantic.txt'].read_text().splitlines()[1:])}
    labels = np.array([names.get(int(c), 'unknown') for c in colors[s,0]])
    radio = np.isin(labels, ['wall', 'door', 'window'])
    sv, bv = v[s], b[t]
    result = dict(input_sha=q['input_sha'], semantic_faces=len(v), basis_faces=len(b),
                  semantic_diff=stats(sv), basis_diff=stats(bv),
                  semantic_classes={k:stats(sv[labels==k]) for k in np.unique(labels)},
                  semantic_radio=stats(sv[radio]), floors={})
    result['semantic_radio_centroids_vs_basis'] = support(sv[radio], scene(b))
    result['basis_diff_centroids_vs_semantic'] = support(bv, scene(v))
    surfaces = dict(semantic_radio=scene(sv[radio]), semantic_all=scene(sv), basis_all=scene(bv))
    for key in q['floors']:
        if q['files'] != data[key]['files']:
            raise ValueError('inconsistent sources')
        result['floors'][key] = floor(data[key], surfaces)
    return result


def main(root):
    import mitsuba as mi
    mi.set_variant('llvm_ad_mono_polarized')
    import drjit as dr
    dr.set_thread_count(2)
    data = load(root/'input.json')
    report = {k:inspect(root,data,k) for k in ('XB4GS9ShBRE', 'h1zeeAwLh9Z')}
    print(json.dumps(report, indent=2, sort_keys=True, allow_nan=False))


if __name__ == '__main__':
    main(Path(sys.argv[1]))

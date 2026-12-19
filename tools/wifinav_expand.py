"""Second, map-only screen. Verify radio on both independent probe panels before 2 cm."""
from pathlib import Path
import sys
import numpy as np
import wifinav_retest_radio as rt
from wifinav_position import BASE, ROOT, SCREEN, PROBE, collect, sources
from wifinav_position_bound import SITES
from wifinav_swap25 import PRE, SIGHT, jobs
from wifinav_grid2 import checked, load, write, commit, digest, archive


def reads(k):
    screen = load(checked(SCREEN, PROBE))
    for i, pin in enumerate(screen['manifests'], 1):
        d = SCREEN.parent / f'run{i:02d}'
        meta = load(checked(d/'manifest.json', pin))
        panel = load(checked(d/(k+'.json'), meta['files'][k]))
        assert panel['key'] == k and len(panel['rows']) == screen['floors'][k]['runs'][i-1]['n']
        yield panel


def routes(row):
    # Keep true cross-obstacle branches with both routes passing originally.
    return [b for b in row['choices'] if b['islands'] and b['gap'] >= 1
            and b['length'] > row['base']['length'] + 1e-7
            and b['state'] == row['base']['state'] == 'pass']


def shortlist(points):
    # The existing pool cycles through areas, with farthest-point tie breaks.
    # Take the first distinct installation per band, never the baseline as a new site.
    selected = [points[0]]
    for band in range(3):
        eligible = [a for a in points[1:] if a['band'] == band and not a['failed']
                    and a['distance'] >= 1.29999]
        if eligible:
            selected.append(eligible[0])
    return selected


def prepare(root):
    import mitsuba as mi
    mi.set_variant('llvm_ad_mono_polarized')
    import drjit as dr
    dr.set_thread_count(5)
    from wifinav_val_complete import BASE as val, SETTINGS
    grid, fields = sources()
    prev = load(checked(PRE/'sites01/sites.json', SITES))
    data = load(checked(val/'audit01/manifest.json', SETTINGS['source']))
    records = {s['scene']: s['files'] for s in data['scenes']}
    tested = {j['key'] for j in jobs()}
    assert len(tested) == 25
    root.mkdir()
    geo, out = root/'geo', root/'fresh'
    geo.mkdir()
    out.mkdir()
    review, files, batch = {}, {}, []
    for k, r in sorted(prev['floors'].items(), key=lambda item: item[1]['group'] != 'mixed'):
        if k in tested:
            continue
        a = review[k] = dict(group=r['group'])
        if r['group'] == 'keep':
            continue
        panels = list(reads(k))
        assert all(p['field'] == fields[k]['sha'] for p in panels)
        a['cross'] = [sum(any(t['islands'] for t in v['choices']) for v in p['rows']) for p in panels]
        a['both'] = [sum(bool(routes(v)) for v in p['rows']) for p in panels]
        if min(a['both']) < 2:
            continue
        info = grid[k]
        choices = collect(k, records, info, BASE)['points']
        assert choices[0] == r['points'][0] and not choices[0]['failed']
        points = shortlist(choices)
        if len(points) < 2:
            continue
        a['points'] = points
        x = np.load(checked(BASE/'grids'/(k+'.npy'), info['grid']))
        ij = np.rint((x[:,::2]-x[:,::2].min(axis=0))/.02).astype(int)
        rx = x[(ij % 5 == 0).all(axis=1)].copy()
        rx[:,1] = info['y']
        sha = archive(geo/(k+'.npz'), rx=rx, ids=np.arange(len(rx)))
        write(geo/(k+'.json'), dict(geometry=info['geometry'], sha=info['sha'], archive=sha))
        files[k] = digest(geo/(k+'.json'))
        batch.extend(dict(key=k, j=j, site=dict(index=v['rank']-1, xyz=v['xyz']), n=len(rx))
                     for j, v in enumerate(points))
        print(k, a['both'], len(rx), len(points), flush=True)
    assert len(review) == 50
    write(geo/'manifest.json', dict(files=files))
    write(out/'plan.json', dict(commit=commit(), code=digest(Path(rt.__file__)), scope='fresh',
          source=SITES, sight=SIGHT, probes=PROBE, setup=digest(Path(__file__)), review=review,
          geo=digest(geo/'manifest.json'), jobs=batch, seed=86, primary=[200000,12],
          specs=rt.SPECS, step=.1, split='val', purpose='map screening only'))
    print(len(batch), sum(j['n'] for j in batch), digest(out/'plan.json'))


if __name__ == '__main__':
    prepare(Path(sys.argv[1]))

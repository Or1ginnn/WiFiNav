"""Separate within-site variation from off-site prediction error on CampusRSSI."""
import json
from pathlib import Path
import shutil
import sys
import tempfile

import numpy as np

from wifinav_campus_holdout import run
from wifinav_coverage_checks import profiles, confusion, longest


def describe(readings):
    """Each AP-location gets one vote. File ordering has no guaranteed time base."""
    n = len(readings)
    assert n >= 10
    med = np.median(readings, axis=0)
    # Sum the absolute differences over all unordered distinct pairs, per AP.
    pair = ((2*np.arange(n)+1-n) @ np.sort(readings, axis=0))/(n*(n-1)/2)
    return np.column_stack([med, abs(readings-med).mean(0), pair,
                            np.median(readings[:n//2], axis=0),
                            np.median(readings[n//2:], axis=0)])


def contrast(data):
    # Each row: median, within MAE, pairwise MAE, first and second medians, prediction.
    median, deviation, pair, a, b, y = data.T
    persistent = ((y-a>5)&(y-b>5)) | ((y-a < -5)&(y-b < -5))
    return dict(n=len(y), single_vs_median=float(deviation.mean()),
                single_vs_single=float(pair.mean()),
                half_vs_half=float(abs(a-b).mean()),
                prediction_vs_halves=float((abs(y-a)+abs(y-b)).mean()/2),
                prediction_vs_median=float(abs(y-median).mean()),
                persistent_gt5=int(persistent.sum()),
                half_threshold_disagreements=int(((a < -75)!=(b < -75)).sum()))


def line_flags(group, i):
    return np.array([longest(a[:, i]) >= 7 for a in group])


def evaluate(root):
    name = 'highObs_10.8x12'
    original = root/name
    array = np.loadtxt(original/'nodeloc_ss.csv', delimiter=',', skiprows=1)
    assert array.shape == (195453, 16)
    valid = array[(array[:,4]>=0)&(array[:,4]<=10.8)&(array[:,5]>=0)&(array[:,5]<=12)]
    # Only exact duplicates across the complete row. Keep the first appearance.
    _, index = np.unique(valid, axis=0, return_index=True)
    rows = valid[np.sort(index)]
    assert len(rows)==len(np.unique(rows[:, :6],axis=0))==38443
    xy, ix, counts = np.unique(rows[:,4:6],axis=0,return_inverse=True,return_counts=True)
    ix = ix.ravel()
    lookup = {tuple(np.rint(p/.30).astype(int)):describe(rows[ix==j,6:])
              for j,p in enumerate(xy) if counts[j]>=10}
    with tempfile.TemporaryDirectory() as temp:
        directory = Path(temp)/name
        directory.mkdir()
        shutil.copyfile(original/'aploc.csv', directory/'aploc.csv')
        np.savetxt(directory/'nodeloc_ss.csv', rows, fmt="%.15g", delimiter=",", header="deduplicated")
        view = Path(temp)/'view.json'
        result = run(Path(temp),view)
        data = json.loads(view.read_text())
    grids, all_sites, unseen, calibrated = [], [], [], []
    for ap, table in enumerate(data["grids"]):
        g = np.asarray(table)
        site = np.array([lookup[tuple(p)][ap] for p in g[:,:2]])
        np.testing.assert_array_equal(g[:,2], site[:,0])
        assert np.min(abs(g[:,3]+75))>.00005
        mask = g[:,6]==0
        assert np.min(abs(g[mask,5]+75))>.00005
        grids.append(g)
        all_sites.append(np.column_stack((site, g[:,3])))
        unseen.append(all_sites[-1][mask])
        calibrated.append(np.column_stack((site[mask], g[mask,5])))
    all_lines = [row for g in grids for row in profiles(g)]
    blind = [row for row in all_lines if not row[:,6].any()]
    overall = contrast(np.concatenate(all_sites))
    assert abs(overall['prediction_vs_median']-result['soft']['mae'])<.000051
    return dict(valid=len(valid), unique=len(rows), units=len(lookup),
                median_readings=float(np.median(counts[counts>=10])),
                all_sites=overall, matched=contrast(np.concatenate(unseen)),
                with_anchors=contrast(np.concatenate(calibrated)),
                weak=result['soft']['weak'], calibrated_weak=result["uncertainty"]["with_target"]["median"],
                lines=dict(all=confusion(line_flags(all_lines,2),line_flags(all_lines,3)),
                           matched=confusion(line_flags(blind,2),line_flags(blind,3)),
                           calibrated=confusion(line_flags(blind,2),line_flags(blind,5))))


if __name__=='__main__':
    print(json.dumps(evaluate(Path(sys.argv[1])),indent=2,allow_nan=False))

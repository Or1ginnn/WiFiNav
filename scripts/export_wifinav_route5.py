"""Export the same 20 cases, plus aggregate checks. No model inputs."""
from pathlib import Path
import argparse
from audit_wifinav_route20 import draw
from audit_wifinav_route5 import overlay, ROOT, load, save, digest


def export(train, val, dest):
    summaries = []
    for path in (train, val):
        s = load(path/'audit.json')
        assert s['manifest'] == digest(ROOT/s['root']/'manifest.json')
        assert s['tasks_sha'] == digest(path/'tasks.json')
        summaries.append(s)
    root = ROOT/summaries[0]['root']
    proto, hashes, base, _ = overlay(root)
    assert proto['split']=='train' and summaries[0]['matches_pilot']==20
    assert summaries[1]['stats']['tasks']==1000 and summaries[0]['build']==summaries[1]['build']
    sample = draw(base)
    preview = load(base/'audit03/review.json')
    assert preview['stats']['manifest_sha']==proto['source_sha']
    old = {(r['scene'], r['row']):r for r in preview['tasks']}
    tasks, floors = [], {}
    for t in sample:
        scene, fid, row = t['scene'],t['floor'],t['row']
        stem = scene+'.'+fid
        path = root/(stem+'.json')
        assert digest(path)==hashes[stem]
        current = next(r for r in load(path)['tasks'] if r['row']==row)
        legacy = old[scene,row]
        k = scene+'/'+fid
        floors[k] = preview['floors'][k]
        assert legacy['floor']==fid and legacy['category']==current['category']
        assert legacy['radio']['longest']==current['legacy_longest']
        data = dict(t)
        data['band'] = legacy['band']
        for name, pts in [('geo',legacy['geo']['path']),('old',legacy['radio']['path']),
                          ('radio',[[p[0],p[2]] for p in current['route']])]:
            data[name] = dict(current[name],path=pts)
        tasks.append(data)
    save(dest,dict(tasks=tasks,floors=floors,train=summaries[0],val=summaries[1]))
    print(digest(dest))


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('train',type=Path)
    p.add_argument('val',type=Path)
    p.add_argument('output',type=Path)
    args=p.parse_args()
    if not __debug__:
        raise RuntimeError('Enable assertions')
    export(args.train,args.val,args.output)

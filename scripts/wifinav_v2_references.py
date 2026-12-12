"""Offline references only. Never pass these paths to a policy or predictor."""
import argparse
from wifinav_v2_train import ROOT, digest, load


def references(split):
    cfg = load(ROOT/'configs/benchmark/wifinav_v2_references.json')
    item = cfg[split]
    root = ROOT/item['root']
    def checked(path, sha):
        if digest(path) != sha:
            raise ValueError(f'Reference changed: {path}')
        return load(path)
    index = checked(root/'manifest.json', item['manifest'])
    header = checked(root/'protocol.json', index['protocol'])
    if (header['split'] != split or header['version'] != cfg['version'] or header['pilot']
            or any(header['config'][k] != cfg[k] for k in ('grid_m', 'radio_m'))):
        raise ValueError('Wrong route definition')
    seen = set()
    for key, sha in index['files'].items():
        floor = checked(root/(key+'.json'), sha)
        for r in floor['tasks']:
            identity = (floor['scene'], r['row'])
            if identity in seen or r['floor'] != floor['floor']:
                raise ValueError(f'Duplicate or inconsistent task: {identity}')
            seen.add(identity)
            yield dict(scene=floor['scene'], partition=floor['partition'], floor=r['floor'],
                       row=r['row'], category=r['category'], reference_m=r['reference_m'],
                       route=r['route'], radio=r['radio'], geo=r['geo'], old=r['old'])
    if len(seen) != item['count']:
        raise ValueError('Incomplete reference set')


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('split', choices=('train', 'val'))
    args = p.parse_args()
    print(args.split, sum(1 for r in references(args.split)))

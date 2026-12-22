"""Count scheduled repair launches over archived AP47 blocks, without a GPU."""
import argparse
from collections import Counter
from hashlib import sha256
import io
import json

import numpy as np

from wifinav_ap47_speed import bounded, connect


def launches(retry, pooled, tune, specs, extra):
    step = max(len(retry), 1) if pooled else 32
    calls = 0
    for i in range(0, len(retry), step):
        part = retry[i:i+step]
        for n, fans in ((len(part), specs), (int(np.count_nonzero(part)), extra)):
            for spec in fans:
                width = tune(spec, 'pair')[2]
                calls += (n+width-1)//width
    return calls


def count():
    import wifinav_ap47 as ap
    import wifinav_ray_convergence as cv
    from wifinav_ray_refine import EXTRA
    from wifinav_batch2 import tuned
    ap.manifest()
    schedule = tuple(group+tuple((k*1000, 20, 2) for k in extra)
                     for group, extra in zip(cv.GROUPS, cv.EXTRA))
    args = (((0, 32, 16),)+sum(schedule, ()), sum(EXTRA, ()))
    totals = {k: Counter() for k in ('all', '0', '1-102', '103-212', '213-512', '513+')}
    pins = {}
    for wave in (1, 2):
        root = ap.directory(wave)
        ap.frozen(root, ap.read(root))
        base = root/'fine'
        pins[wave] = ap.digest(base/'pool.json')
        with connect(base) as c:
            for pool, receipt, sha, data in c.execute('select pool,receipt,sha,data from blocks'):
                m = json.loads(receipt)
                assert pool == pins[wave] and m['stage'] == 'fine'
                if m['points'] != 1024:
                    continue
                assert sha256(data).hexdigest() == sha
                with np.load(io.BytesIO(data)) as z:
                    retry = z['retry']
                n = m['counts']
                h = n['hard']
                assert retry.dtype == np.bool_ and retry.shape == (h,) and retry.sum() == n['extra']
                observed = m['stats']['repair_calls']
                old = launches(retry, False, tuned, *args)
                assert observed >= old
                group = ('0' if not h else '1-102' if h <= 102 else '103-212' if h <= 212
                         else '213-512' if h <= 512 else '513+')
                row = dict(blocks=1, hard=h, extra=n['extra'], observed=observed, old=old,
                           pooled=launches(retry, True, tuned, *args),
                           bounded=launches(retry, True, bounded, *args))
                for k in ('all', group):
                    totals[k].update(row)
    return dict(pools=pins, groups=totals)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args()
    if not __debug__:
        raise RuntimeError('validation requires assertions')
    print(json.dumps(count(), sort_keys=True))

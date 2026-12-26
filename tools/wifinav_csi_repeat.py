"""Small, disjoint repeated-search CSI pilot. Never modify the benchmark packets."""
import argparse
import json
from concurrent.futures import ProcessPoolExecutor
from functools import partial
from pathlib import Path

import numpy as np

from wifinav_ap_phase_pilot import describe, locate, phases
from wifinav_csi_budget import BASE, DIRECT, PILOT, TRIAL, add_straight, checked_hashes
from wifinav_csi_path_audit import EXTRA, OLD, match, rows
from wifinav_joint import synth
from wifinav_spectral_pilot import spectral
from wifinav_stage1_compare import check_saved, digest, read
from wifinav_stage1_diagnose import RADIO

# Independent search arms. The second pair never contributes rays to the first.
SEEDS = np.arange(86, 1702, 101).reshape(2, 4, 2)
CONFIRM = (86+101*np.arange(16, 24)).reshape(1, 4, 2)
MODES = ('single', 'single_direct', 'union', 'power', 'field')


def same(a, b):
    """Conservative physical identity within one AP, receiver and fixed scene."""
    return (a[2] == b[2] and match(a, b)
            and np.all(np.sum((a[3]-b[3])**2, axis=1) <= .01**2))


def clusters(runs, direct):
    """Keep one verified straight component, then count nonstraight paths by trial.

    A path seen in k of n searches gets amplitude weight 1, sqrt(k/n), or
    k/n. These are sensitivity experiments, not calibrated probabilities.
    Keep the geometry and complex gain of its first hit. Do not interpolate
    phase, count multiple hits in one search or mix receivers.
    """
    if not runs:
        raise ValueError('no searches')
    unique, support, index = [], [], {}
    for trial, run in enumerate(runs):
        for ray in run:
            if 1 not in ray[2] and 8 not in ray[2]:
                continue
            choices = index.setdefault(ray[2], [])
            for j in choices:
                if same(ray, unique[j]):
                    support[j].add(trial)
                    break
            else:
                choices.append(len(unique))
                unique.append(ray)
                support.append({trial})
    taps = np.asarray([direct]+[r[0] for r in unique])
    freq = np.asarray([1.]+[len(s)/len(runs) for s in support])
    return taps, freq


def expand(groups, z, straight):
    n = len(straight)
    if not groups or any(len(row) != n for row in groups):
        raise ValueError('incomplete search')
    shared = [clusters(parts, d) for parts, d in zip(zip(*groups), straight)]
    taps, weights = zip(*shared)
    return dict(z, offsets=np.r_[0, np.cumsum(list(map(len, taps)))],
                taps=np.concatenate(taps), through=np.array([len(t) == 1 for t in taps]),
                support=np.concatenate(weights))


def weighted(z, name):
    taps = z['taps'].copy()
    if not np.all((0 < z['support']) & (z['support'] <= 1)):
        raise ValueError('bad support')
    if name in ('pair_field', 'pair_power', 'late_field', 'late_union'):
        # Fraction of distinct pairs of runs in which both found this path.
        n = len(z['seeds'])
        k = np.rint(z['support']*n)
        if n < 2 or not np.allclose(k, z['support']*n):
            raise ValueError('invalid multiplicity')
        f = k*(k-1)/(n*(n-1))
        gain = np.sqrt(f) if name == 'pair_power' else f
        if name.startswith('late_'):
            # Each group starts with its independently verified straight ray.
            # 1/B is a nominal delay scale, not a guarantee of separability.
            ptr = z['offsets']
            t0 = np.repeat(taps[ptr[:-1], 2], np.diff(ptr))
            late = taps[:, 2]-t0 >= 1./RADIO['bandwidth_hz']
            gain[late] = z['support'][late] if name == 'late_field' else 1.
    else:
        gain = z['support']**{'union': 0., 'power': .5, 'field': 1.}[name]
    taps[:, :2] *= gain[:, None]
    return dict(z, taps=taps)


def add_echo(z, echo):
    ok = echo['valid']
    if (ok.dtype != bool or ok.shape != (len(z['offsets'])-1,)
            or echo['taps'].shape != (len(ok), 5) or z['source'] != echo['source']):
        raise ValueError('misaligned echo')
    t = echo['taps'][ok]
    if not np.isfinite(t).all() or np.any(t[:, 2] <= 0) or np.any(np.linalg.norm(t[:, :2], axis=1) == 0):
        raise ValueError('invalid floor component')
    p = z['offsets']
    return dict(z, taps=np.insert(z['taps'], p[1:][ok], t, axis=0),
                offsets=p+np.r_[0, np.cumsum(ok)])


def complete(raw, ref, straight):
    off = raw['offsets']
    missing = np.diff(off) == 0
    return dict(ref, through=missing, seed=raw['seed'],
                offsets=off+np.r_[0, np.cumsum(missing)],
                taps=np.insert(raw['primary'], off[1:][missing], straight[missing], axis=0))


def load_file(folder, file, hashes, source, seed):
    f = folder/file
    if digest(f) != hashes[file]:
        raise ValueError(f'checksum mismatch: {f}')
    a = read(f)
    if a['source'] != source or int(a['seed']) != seed:
        raise ValueError(f'wrong RF run: {f}')
    return a


def prepare(item, args, bank, seeds, checks):
    task, sig = item['task'], item['sha256']
    file = task.split(':')[0]+'.npz'
    q = args.joint/'inputs'/file
    if digest(q) != sig:
        raise ValueError('changed input')
    x = read(q)
    direct = load_file(args.direct, 'straight/'+file, bank['direct'], sig, 86)
    t = direct['taps']
    ref = []
    for root, name in [(args.joint, 'fixed'), (args.stage, 'seedfixed')]:
        f = root/name/file
        if digest(f) != checks[task][name]:
            raise ValueError('changed baseline')
        ref.append(read(f))
    add_straight(x, ref[0], direct)  # validates lengths, arrival vectors and source
    for j, arm in enumerate(seeds.T):
        groups = []
        for idx, seed in enumerate(arm):
            key = 'old' if seed < 288 else 'extra' if seed < 490 else 'fresh'
            meta = load_file(getattr(args, key), f'{seed}/{file}', bank[key], sig, seed)
            if key == 'old':
                z = ref[j]
                if not np.array_equal(np.diff(meta['offsets']),
                                      np.diff(z['offsets'])*(~z['through'])):
                    raise ValueError('offset mismatch')
                data = z['taps'][np.repeat(~z['through'], np.diff(z['offsets']))]
            else:
                data = meta['primary']
                if idx == 0:
                    z = complete(meta, ref[j], t)
            groups.append(rows(meta, data))
        shared = expand(groups, z, t)
        out = args.output/str(arm[0])
        out.mkdir(exist_ok=True)
        # Cache per-arm tap tables only. The two arms never share stochastic paths.
        np.savez(out/file, **{k: shared[k] for k in ('support', 'taps', 'offsets', 'through')},
                 source=sig, seeds=arm, base=z['taps'], base_ptr=z['offsets'],
                 base_through=z['through'])
    print('prepared', task, flush=True)


def packets(x, z, direct, table, wide, echo, pairs=False, delay=False):
    single = dict(z, taps=table['base'], offsets=table['base_ptr'], seed=table['seeds'][0],
                  through=table['base_through'])
    united = dict(z, **table)
    if delay:
        yield 'single', single
        for name in ('pair_field', 'late_field', 'late_union'):
            yield name, weighted(united, name)
        return
    if pairs:
        for name in ('pair_power', 'pair_field'):
            yield name, weighted(united, name)
        return
    if echo is None:
        yield 'single', single
        if wide is not None:
            yield 'single800', wide
        yield 'single_direct', add_straight(x, single, direct)[0]
    else:
        yield 'single_floor', add_echo(single, echo)
    for name in MODES[2:]:
        changed = weighted(united, name)
        if echo is None:
            yield name, changed
        else:
            yield name+'_floor', add_echo(changed, echo)


def evaluate(item, args, bank, seeds, checks):
    task, sig = item['task'], item['sha256']
    file = task.split(':')[0]+'.npz'
    src = args.joint/'inputs'/file
    if digest(src) != sig:
        raise ValueError('changed input')
    x = read(src)
    ref = read(args.joint/'fixed'/file)
    d = load_file(args.direct, 'straight/'+file, bank['direct'], sig, 86)
    echo = read(args.echo/file) if args.echo else None
    frames = {}
    for j, arm in enumerate(seeds.T):
        cached = read(args.output/str(arm[0])/file)
        if not np.array_equal(cached['seeds'], arm) or cached['source'] != sig:
            raise ValueError('wrong cached arm')
        wide = (load_file(args.trial, f'fixed{arm[0]}/{file}', bank['trial'], sig, arm[0])
                if arm[0] in (86, 187) else None)
        for name, z in packets(x, ref, d, cached, wide, echo, args.pairs, args.delay or args.confirm):
            p = synth(x, z, RADIO)
            if not p['valid'].all():
                raise ValueError('invalid replay')
            if name == 'single' and arm[0] == 86:
                check_saved(args.joint/'packets'/file, p)
            h = p['csi'].reshape(-1, 2, 242)
            shape = x['trend'].shape
            a = phases(h.astype(complex)).reshape(*shape, 2)
            spec = spectral(h, p['bins'])[:, :, 0]
            raw = phases(p['raw_csi'].reshape(-1, 2, 242).astype(complex))[:, 0]
            align_err = np.max(abs(np.angle(raw*a[:, :, 0].ravel().conj(), deg=True)))
            if align_err > .001:
                raise ValueError('non-scalar alignment')
            active = np.add.reduceat((z['taps'][:, :2] != 0).any(axis=1).astype(int),
                                     z['offsets'][:-1])
            frames.setdefault(name, []).append((a, spec, p['correction_db'].ravel(),
                                               p['aligned_dbm'].ravel(), align_err, active))
    result = {}
    for name, pair in frames.items():
        v, w = pair
        mismatch = abs(np.angle(v[0]*w[0].conj(), deg=True)).reshape(-1, 2)
        result[name] = dict(phase=mismatch, spread=np.stack([v[1], w[1]]),
                            correction=np.stack([v[2], w[2]]), align=max(v[4], w[4]),
                            power=abs(v[3]-w[3]), active=np.stack([v[5], w[5]]), routes=[])
    for ap in range(x['tx'].shape[0]):
        for leg in (0, 1):
            m = x['route'] == leg
            xy = x['rx'][m][:, [0, 2]]*[1, -1]
            yaw = p['baseline_yaw'][m]
            # Frozen early_robust. Neither truth nor tap labels enter the estimator.
            obs = np.stack([r[0][m, ap, 1] for pair in frames.values() for r in pair], axis=1)
            pred = locate(xy, yaw, obs, half=60.)[1::2].reshape(len(frames), 2, 2)
            truth = x['tx'][ap, [0, 2]]*[1, -1]
            if np.any(abs(truth-xy.mean(axis=0)) > 60.):
                raise ValueError('out of bounds')
            for name, pair in zip(frames, pred):
                result[name]['routes'].append(dict(task=task, ap=ap, leg=leg,
                    errors=np.linalg.norm(pair-truth, axis=1).tolist(),
                    drift=float(np.linalg.norm(pair[0]-pair[1])),
                    edge=(np.max(abs(pair-xy.mean(axis=0)), axis=1) >= 59.99).tolist()))
    print('scored', task, flush=True)
    return task, result


def summarize(data):
    out = {}
    for mode in data[0][1]:
        parts = [r[mode] for _, r in data]
        phase = np.concatenate([d['phase'] for d in parts])
        s = np.concatenate([d['spread'] for d in parts], axis=1)
        corr = np.concatenate([d['correction'] for d in parts], axis=1)
        power = np.concatenate([d['power'] for d in parts])
        active = np.concatenate([d['active'] for d in parts], axis=1)
        routes = [r for d in parts for r in d['routes']]
        if len(routes) != 30 or phase.shape != (7205, 2) or not np.isfinite(phase).all():
            raise ValueError('incomplete evaluation')
        err = np.asarray([r['errors'] for r in routes])
        out[mode] = dict(phase_p95=np.percentile(phase, 95, axis=0).tolist(),
            only_one=(active == 1).sum(axis=1).tolist(), active_taps=active.sum(axis=1).tolist(),
            phase_median=np.median(phase, axis=0).tolist(), gt90=(phase > 90).sum(axis=0).tolist(),
            task_p95={k: float(np.percentile(v[mode]['phase'][:, 0], 95)) for k, v in data},
            power_p95=float(np.percentile(power, 95)), max_align_deg=float(max(d['align'] for d in parts)),
            correction_gt20=(abs(corr) > 20).sum(axis=1).tolist(),
            spread_db=np.median(s, axis=(1, 2)).tolist(), spread_both_db=float(np.median(s)),
            spread_delta_p95=float(np.percentile(abs(s[0]-s[1]), 95)),
            location=describe(err.ravel()), per_arm=[describe(e) for e in err.T],
            edge=int(np.sum([r['edge'] for r in routes])),
            drift=describe(np.asarray([r['drift'] for r in routes])), routes=routes)
    return out


def run(args):
    args.output.mkdir(exist_ok=True)
    manifest = args.joint/'inputs/manifest.json'
    if digest(manifest) != PILOT or digest(args.compare) != BASE:
        raise ValueError('unexpected pilot')
    tasks = json.loads(manifest.read_text())['pilot']
    checks = json.loads(args.compare.read_text())['trace_sha256']
    bank = {k: checked_hashes(getattr(args, k), pin) for k, pin in
            [('old', OLD), ('extra', EXTRA), ('trial', TRIAL), ('direct', DIRECT),
             ('fresh', args.fresh_sha256)]}
    with ProcessPoolExecutor(max_workers=args.workers) as pool:
        for i, seeds in enumerate(CONFIRM if args.confirm else SEEDS):
            kw = dict(args=args, bank=bank, seeds=seeds, checks=checks)
            if not (args.echo or args.pairs or args.delay):
                list(pool.map(partial(prepare, **kw), tasks))
            data = list(pool.map(partial(evaluate, **kw), tasks))
            out = dict(seeds=seeds.T.tolist(), pilot=PILOT, fresh=args.fresh_sha256,
                       half_m=60, phase=['wide', 'early'], location='early_robust',
                       modes=summarize(data))
            stem = ('floor' if args.echo else 'pairs' if args.pairs else 'delay' if args.delay
                    else 'confirm' if args.confirm else 'result')
            target = args.output/stem
            with Path(str(target)+str(i)+'.json').open('x') as f:
                json.dump(out, f, indent=2, allow_nan=False)
            for name, v in out['modes'].items():
                print(name, v['phase_p95'], v['spread_both_db'], v['location'], flush=True)


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    for key in ('joint', 'stage', 'compare', 'old', 'extra', 'trial', 'direct', 'fresh', 'output'):
        cli.add_argument(key, type=Path)
    cli.add_argument('--fresh-sha256', required=True)
    cli.add_argument('--workers', type=int, default=4)
    mode = cli.add_mutually_exclusive_group()
    mode.add_argument('--echo', type=Path, help='evaluate floor echo using the first pass caches')
    mode.add_argument('--pairs', action='store_true', help='test pair support using the first pass caches')
    mode.add_argument('--delay', action='store_true', help='test delay weighting with existing caches')
    mode.add_argument('--confirm', action='store_true', help='independent seeded replication')
    run(cli.parse_args())

"""Build the offline WSR trace browser from the validated run folder."""
import argparse
import json
from pathlib import Path

import numpy as np

from wifinav_wsr_probe import N, TONES, feature, power, verified


def build(root, output):
    result = json.loads((root/'results.json').read_text())
    methods = ['sionna', 'witwin_iso', 'vct_kernel', 'friis']
    metrics = [result['methods'][m]['heldout'] for m in methods]
    data = dict(keys=result['order'], tones=TONES.tolist(), metrics=metrics, sites={})
    if N != 48 or metrics[0]['n'] != 1440 or metrics[0]['tones_n'] != 43198:
        raise ValueError('The template is specific to this WSR subset')
    for i, key in enumerate(result['order']):
        scene = json.loads((root/'scenes'/(key+'.json')).read_text())
        with np.load(root/'scenes'/(key+'.npz')) as rec:
            np.testing.assert_array_equal(scene['rx'], rec['xyz'])
            np.testing.assert_array_equal(rec['loc'], np.arange(1, 11).repeat(N))
            fit, test = rec['loc'] <= 5, rec['loc'] >= 6
            meas = rec['h'][test]
            y = rec['r'][test]
            rss, csi = [y], [feature(meas)]
            for name in methods:
                sim = verified(root, key, name)[0]
                offset = np.median(rec['r'][fit] - power(sim[fit]))
                info = result['methods'][name]
                np.testing.assert_allclose(offset, info['calibration_db'][i], rtol=0, atol=1e-9)
                p = power(sim[test]) + offset
                np.testing.assert_allclose(info['per_site'][key]['mae_db'], abs(p-y).mean(),
                                           rtol=0, atol=1e-9)
                rss.append(p)
                csi.append(feature(sim[test]))
            tracks = []
            for j in range(5):
                sl = slice(j*N, (j+1)*N)
                times = rec['time'][test][sl]
                amp = np.array(csi[:4])[:, sl, :].round(4).tolist()
                for ii, jj in zip(*np.where(abs(meas[sl]) == 0)):
                    amp[0][ii][jj] = None
                tracks.append(dict(t=(times-times[0]).round(6).tolist(),
                                   id=rec['ids'][test][sl].tolist(),
                                   r=np.array(rss)[:, sl].round(5).tolist(), a=amp))
            data['sites'][key] = dict(tx=scene['tx'], tracks=tracks)
    template = Path(__file__).with_suffix('.html.in').read_text()
    encoded = json.dumps(data, separators=(',', ':'), allow_nan=False)
    output.write_text(template.replace('DATASET', encoded))


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('root', type=Path)
    cli.add_argument('output', type=Path)
    args = cli.parse_args()
    build(args.root, args.output)

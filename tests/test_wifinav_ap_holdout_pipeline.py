"""Exercise both selection locks and the result writer with a synthetic batch, no radio calls."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import wifinav_ap_holdout as batch
from test_wifinav_ap_holdout import option


class TestStages(unittest.TestCase):
    def test_blinded_final(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            s, f = root/'screen', root/'final'
            s.mkdir()
            fake = dict(tasks={}, jobs={})
            original = option(0, .12)
            original['base']['points'] = [[0, 0], [5, 0]]
            # Two tasks per floor. Same signalled sites shared by both arms.
            for k in ['s%d.L1' % i for i in range(10)]:
                names = [k+'.'+str(x) for x in range(1, 7)]
                for idx, key in enumerate(names, 1):
                    fake['jobs'][key] = dict(site=option(idx)['site'], prior=original['site'])
                for i in ('1', '2'):
                    fake['tasks'][k+':'+i] = dict(floor=k, row=i, n2=100, rx2='mock', order=names[:4],
                                                   random=names[4:], xy=original['base']['points'])
            batch.write(s/'pool.json', fake)
            pin = batch.digest(s/'pool.json')
            for k in {t['floor'] for t in fake['tasks'].values()}:
                scores, picks = {}, {}
                for n, t in fake['tasks'].items():
                    if t['floor'] == k:
                        scores[n] = {key: dict(lower=10-i, contrast=float(i == 2))
                                     for i, key in enumerate(t['order'])}
                        picks[n] = dict(batch.pool.select(scores[n]), random=t['random'])
                batch.write(s/(k+'.rank.json'), dict(pool=pin, scores=scores, picks=picks))
                fields = {}
                for key, ns in batch.nominations(root, fake, k).items():
                    r = fake['jobs'][key]['site']['rank']
                    fields[key] = dict(pool=pin, options={n: option(r) for n in ns})
                batch.write(s/(k+'.solved.json'), fields)

            with patch.object(batch, 'read_plan', return_value=fake), patch.object(
                    batch, 'old', return_value={'rows': {'1': original, '2': original}}):
                batch.freeze(root)
                lock = batch.digest(f/'pool.json')
                (f/'selection.sha256').write_text(lock)
                m = batch.locked(root)
                for key, ns in m['pairs'].items():
                    r = m['jobs'][key]['site']['rank']
                    o = option(r, gap=.19 if r > 3 else .3)
                    o['base']['points'] = original['base']['points']
                    batch.write(f/(key+'.solved.json'), {key: dict(pool=lock, options={n: o for n in ns})})
                batch.report(root)
                result = batch.load(root/'result.json')
                self.assertFalse(result['release'])
                self.assertEqual(result['next_candidate'], 'line')
                self.assertEqual(result['table']['line']['net'], 20)
                self.assertEqual(result['table']['random']['strict'], 0)
                self.assertEqual(result['table']['random']['screen'], 20)
                self.assertEqual(batch.digest(f/'pool.json'), lock)
                m['selected'].clear()
                batch.write(f/'pool.json', m)
                with self.assertRaises(ValueError):
                    batch.locked(root)

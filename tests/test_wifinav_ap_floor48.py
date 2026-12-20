import unittest
from wifinav_ap_floor48_score import compare, nominate


class FloorSearch(unittest.TestCase):
    def test_diversity(self):
        x = dict(lower=1., contrast=.1)
        z = dict(lower=0., contrast=None)
        scores = {'i':{'a.1':x,'a.2':x,'a.3':z},'j':{'a.1':z,'a.2':z,'a.3':x}}
        self.assertEqual(nominate(scores,list(scores['i']),2),['a.1','a.3'])

    def test_stable_ties_and_coverage(self):
        scores = {'i':{'a.10':dict(lower=0.),'a.2':dict(lower=0.)}}
        self.assertEqual(nominate(scores,list(scores['i'])),['a.2','a.10'])
        with self.assertRaises(ValueError):
            nominate(scores,['a.3'])

    def test_fallback_only_on_lost_feasibility(self):
        hit = dict(known=True,strict=True,confirmed=True)
        miss = dict(known=True,strict=False,confirmed=True)
        unknown = dict(known=False,strict=False,confirmed=False)
        result = compare({'a':dict(original=hit,small=hit,expanded=miss),
                          'b':dict(original=miss,small=miss,expanded=unknown),
                          'c':dict(original=miss,small=miss,expanded=hit)})
        self.assertEqual(result['fallback'],['b'])
        self.assertEqual(result['summary']['safe']['hits'],['c'])
        self.assertEqual(result['summary']['safe']['loss'],['a'])
        self.assertEqual(result['summary']['expanded']['lost_known'],['b'])
        self.assertEqual(result['summary']['safe']['known'],3)


    def test_late_parallel_commit(self):
        import sqlite3
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from wifinav_ap_floor48_assist import guard
        with TemporaryDirectory() as tmp:
            path = Path(tmp)/'blocks.sqlite'
            a,b = sqlite3.connect(path),sqlite3.connect(path)
            try:
                a.execute('CREATE TABLE blocks (name, pool, receipt, sha, data BLOB)')
                guard(b,'prev',2,'last','p')
                def write(c,name):
                    with c:
                        c.execute('INSERT INTO blocks VALUES (?, ?, ?, ?, ?)',(name,'p','{"points":1}',None,None))
                write(a,'prev')
                write(b,'last')
                write(a,'prev')
                try:
                    write(b,'last')
                except sqlite3.IntegrityError as e:
                    assert str(e)=='primary caught up'
                else:
                    raise AssertionError('late commit accepted')
                write(a,'last')
                assert a.execute('SELECT count(*) FROM blocks').fetchone()[0]==4
                assert not a.execute("SELECT name FROM sqlite_master WHERE type='trigger'").fetchall()
            finally:
                a.close()
                b.close()


if __name__ == '__main__':
    unittest.main()

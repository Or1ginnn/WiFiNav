from pathlib import Path
import sys
import tempfile
import random
import unittest
import sysconfig

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
import wifinav_route_native as n

class NativeTest(unittest.TestCase):
    @unittest.skipUnless((Path(sysconfig.get_path('include'))/'Python.h').exists(),'needs Python headers')
    def test_match_reference(self):
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'search.so'
            n.build(path)
            search=n.native(path)
            rng=random.Random(542)
            for i in range(100):
                graph=[[] for _ in range(8)]
                for a in range(8):
                    for b in range(a+1,8):
                        if rng.random()>.36:
                            continue
                        seq=[(rng.choice([-73.,-75.,-81.]),rng.choice([0.,.012,.025,.05,.12,1.,1.3,2.1]))
                             for _ in range(rng.randint(1,5))]
                        n.core.connect(graph,a,b,seq,.05)
                for exist in (True,False):
                    for cap in (1.9999,2.,3.2):
                        self.assertEqual(search(graph,0,7,cap,existence=exist),
                                         n.ORIGINAL(graph,0,7,cap,existence=exist))
            with self.assertRaises(ValueError):
                search([[(1,)]],0,1,2.)

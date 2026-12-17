import unittest
import numpy as np

from wifinav_site import shortlist,screen,probe_ids
from wifinav_site_focus import focus
from wifinav_site_audit import overlap,sensitivity


def fixture():
    segments=[[[0,0],[1,0],[2,0],[3,0]],[[0,0],[0,1],[3,1],[3,0]],[[0,0],[1,0],[2,0],[3,0]]]
    z=dict(pts=np.array(segments).reshape(-1,2),length=np.array([1,1,1,1,3,1,1,1,1]),
           ids=np.arange(9),offset=np.arange(0,10,3))
    probes=[[dict(line=0,islands=[]),dict(line=1,islands=[2])]]
    return z,probes


class TestSite(unittest.TestCase):
    def test_map_only(self):
        z,g=fixture()
        self.assertEqual(probe_ids(g,z).tolist(),list(range(6)))
        hits=np.array([2,2,2,0,0,0,0,0,0])
        dist=np.full(9,7.)
        a=screen(g,z,dist,hits)
        self.assertEqual([x['change'] for x in a],[1,1,0])
        hits[6:]=100
        self.assertEqual(a,screen(g,z,dist,hits))
        hits[3:6]=3
        self.assertEqual([x['over'] for x in screen(g,z,dist,hits)],[1,1,0])

    def test_rank(self):
        a=[dict(change=0,short=0,groups=0,over=1)]*3
        b=[dict(change=3,short=1,groups=1,over=1)]*3
        c=[dict(change=3,short=0,groups=1,over=1)]*3
        d=[dict(change=5,short=3,groups=1,over=12)]*3
        s={0:a,1:c,2:a,3:d,4:b,5:a}
        ids=shortlist('floor',s)
        self.assertEqual(ids[:3],[0,4,1])
        self.assertEqual(len(set(ids)),4)
        self.assertEqual(ids,shortlist('floor',dict(reversed(list(s.items())))))
        self.assertEqual([0],shortlist('empty',{0:a}))

    def test_overlap(self):
        z,g=fixture()
        self.assertEqual(overlap(g,g,z)['aligned'],1)
        changed=[[g[0][0],dict(line=1,islands=[1])]]
        self.assertEqual(overlap(g,changed,z)['aligned'],0)

    def test_critical_cells(self):
        z,g=fixture()
        db=np.full(9,-80.)
        mask=np.zeros(9,bool)
        mask[[3,4,5,7]]=True
        a,ids,freq=focus(g*3,z,db,mask,2)
        self.assertEqual(a['unknown'],3)
        self.assertEqual((ids,freq),([3,4],[3,3]))
        m,details,cells,_=sensitivity(g,z,db,mask)
        self.assertEqual(cells,[3,4,5])
        self.assertEqual(m['change'],0)
        self.assertEqual(details['possible'],1)

    def test_overlay_coordinates_and_diagnostic(self):
        from wifinav_site_report import floor_map,line,example
        import base64
        points=np.array([[-1.,.1],[-1.,.12],[-.96,.12]])
        m=floor_map(points)
        self.assertEqual(m['shape'],[2,3])
        bits=np.unpackbits(np.frombuffer(base64.b64decode(m['mask']),np.uint8))
        self.assertEqual(bits[:6].tolist(),[1,0,0,1,0,1])
        z,g=fixture()
        self.assertEqual(line(z,g[0][0]),[[0,0],[3000,0]])
        r=example(z,g,[dict(channel=True,status='pass',options=[dict(high=.1)])])
        self.assertEqual((r['id'],r['detour'],r['lines']),(0,True,g[0]))

    def test_location_id_filter(self):
        from wifinav_retest_assess import choose
        base=dict(change=1,groups=1,over=1,unknown=4,gain=2,extra=1.)
        scores={0:base,13:dict(base,change=2),8:dict(base,change=5,unknown=6),
                4:dict(base,change=3,over=2)}
        self.assertEqual(choose(scores),13)

    def test_ambiguity_is_not_gain(self):
        from wifinav_site_report import reasons
        z,groups=fixture()
        db=np.full(9,-80.)
        mask=np.zeros(9,bool)
        mask[3:6]=True
        from wifinav_train_check import metrics
        from wifinav_recovery import score
        def result():
            return reasons(groups,metrics(groups,z,db,mask,scorer=score)[1])
        self.assertEqual(result()['uncertain'],1)
        mask[:]=False
        self.assertEqual(result()['other'],1)
        db[3:6]=-60.
        self.assertEqual(result()['detour'],1)
        db[:]=-60.
        self.assertEqual(result()['direct'],1)

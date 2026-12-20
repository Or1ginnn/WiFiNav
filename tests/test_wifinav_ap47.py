import unittest

from wifinav_ap47_policy import allocate, paired, allow_full, PILOT


def option(site, hit=False, known=True, saved=1.):
    return dict(ap=site,strict=hit,known=known,confirmed=known,saved=saved)


class PolicyTest(unittest.TestCase):
    def test_strict_tie_only(self):
        table = {'0':{'a':option(0,True),'b':option(0),'c':option(0,True)},
                 '1':{'a':option(1,True,saved=2.),'b':option(1,True),'c':option(1,saved=4.)}}
        a = allocate(table,'0')
        self.assertEqual(a['first'],dict(a='0',b='1',c='0'))
        self.assertEqual(a['picks'],dict(a='1',b='1',c='0'))

    def test_retain_only_lost_feasibility(self):
        t = paired(option(1,True),option(2),option(3,known=False))
        self.assertEqual(t['safe']['ap'],1)
        self.assertEqual(t['first']['ap'],2)

    def test_gate(self):
        rows = {k+':'+str(i):paired(option(1),option(2),option(3)) for k,n in zip(PILOT,[13,11]) for i in range(n)}
        self.assertFalse(allow_full(rows))
        rows[PILOT[0]+':0']=paired(option(1),option(2),option(3,True))
        self.assertTrue(allow_full(rows))
        for i in (1,2):
            rows[PILOT[0]+':'+str(i)]=paired(option(1),option(2,True),option(3))
        self.assertFalse(allow_full(rows))
        rows.pop(PILOT[1]+':0')
        self.assertFalse(allow_full(rows))

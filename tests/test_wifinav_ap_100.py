import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from wifinav_ap_100_queue import execute
import wifinav_ap_100_run as app


class QueueTest(unittest.TestCase):
    def test_checkpoint_and_order(self):
        with tempfile.TemporaryDirectory() as t:
            root = Path(t)
            def crash(key):
                if key=='b':
                    raise RuntimeError(key)
            with self.assertRaises(RuntimeError):
                execute(root,'line','p',['a','b','c'],crash)
            completed = []
            execute(root,'line','p',['a','b','c'],completed.append)
            self.assertEqual(completed,['b','c'])
            execute(root,'line','p',['a','b','c'],None,verify=True)
            with self.assertRaises(AssertionError):
                execute(root,'line','different',['a','b','c'],None,verify=True)

    def test_all_screen_stages_share_cache(self):
        with patch.object(app,'protocol',return_value={}), patch.object(app,'start'), \
             patch.object(app,'signals') as signals, patch.object(app,'schedule',return_value={'job':'job'}), \
             patch.object(app,'execute'):
            for stage in ['line','side','dense']:
                app.process(Path('fixture'),stage,False)
                signals.assert_called_with(Path('fixture'),{},'screen')

    def test_frozen_coverage(self):
        def pick(i, hit):
            return dict(ap=i,strict=hit,known=True,confirmed=True)
        floor = 'test.L1'
        sites = ['1','2','3','4']
        jobs = {floor+'.'+s:dict(n=8,rx='old') for s in sites}
        p = dict(floors={floor:dict(anchor='1',n2=5013,rx2='new')},jobs=jobs)
        table = {s:{str(i):pick(s,s==str(i)) for i in range(1,5)} for s in sites}
        screen = dict(rows={floor:table},choices={floor:app.shared.choose(table,'1')})
        frozen = app.fine_jobs(p,screen)
        self.assertEqual(set(frozen),{'test.L1.2','test.L1.3'})
        with patch.object(app,'locked',return_value=dict(jobs=frozen)):
            mapping = app.schedule(None,p,'fine')
            for key,job in frozen.items():
                points = [j for name,i in mapping.values() if name==key
                          for j in range(i,min(i+4096,job['n']))]
                self.assertEqual(points,list(range(5013)))
        screen['choices'][floor][-1]['picks']['1']='3'
        with self.assertRaises(AssertionError):
            app.fine_jobs(p,screen)

    def test_full_synthetic_100(self):
        rows = {}
        pilot = {}
        def outcome(ap,hit=False,known=True):
            return dict(ap=ap,strict=hit,known=known,confirmed=known)
        for n in range(22):
            x = outcome(0)
            pilot[str(n)] = dict(original=x,expanded=x,safe=x)
        p = dict(floors={},jobs={})
        final = dict(jobs={},screen='screen',choices={})
        grouped = {}
        for k,(count,*_) in app.SELECTION.items():
            rows[k] = {str(i):outcome(0) for i in range(count)}
            p['floors'][k] = dict(lines=rows[k],anchor='0',base='hash')
            p['jobs'][k+'.0'] = dict(site={'rank':0})
            final['choices'][k] = [dict(picks={i:'1' for i in rows[k]})]
            grouped[k] = {'1':{i:outcome(1,i!='0',i!='0') for i in rows[k]}}
        def old(k):
            return dict(rows=rows[k],field='hash')
        def compact(r):
            return {k:v for k,v in r.items() if k!='site'}
        with tempfile.TemporaryDirectory() as d, patch.object(app,'protocol',return_value=p), \
                patch.object(app,'locked',return_value=final),patch.object(app,'original',return_value=rows), \
                patch.object(app,'solve_all',return_value=(grouped,{})), patch.object(app,'digest',return_value='pin'), \
                patch.object(app,'prior22',return_value=({'rows':pilot},{})), \
                patch.object(app.h,'old',side_effect=old),patch.object(app.shared,'compact',side_effect=compact):
            root = Path(d)
            app.report(root)
            r = app.load(root/'report.json')
            self.assertEqual(len(r['rows']),100)
            self.assertEqual(r['fresh']['expanded']['count'],73)
            self.assertEqual(len(r['fallback']),5)
            self.assertEqual(r['summary']['safe']['known'],100)
            self.assertEqual(r['summary']['expanded']['known'],95)

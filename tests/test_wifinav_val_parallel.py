import sys
import unittest
import tempfile
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
import wifinav_val_parallel as p


class ParallelTest(unittest.TestCase):
    def test_queue_gap(self):
        order=list('abcdefghijklmnopqrst')
        log='start a 1 gpu\nstart c 3 gpu\nstart b 2 gpu\n'
        self.assertTrue(p.ahead(order,11,log))
        self.assertFalse(p.ahead(order,10,log))
        self.assertFalse(p.ahead(order,19,log+'failure c'))
        self.assertFalse(p.ahead(order,19,log+'start t 3 gpu'))
        self.assertFalse(p.ahead(order,19,''))

    @unittest.skipUnless(sys.platform.startswith('linux'),'Linux atomic rename')
    def test_preserve(self):
        with tempfile.TemporaryDirectory() as d:
            a,b=Path(d)/'a',Path(d)/'b'
            a.write_text('original')
            p.move_new(a,b)
            a.write_text('new')
            with self.assertRaises(FileExistsError):
                p.move_new(a,b)
            self.assertEqual(b.read_text(),'original')
            self.assertEqual(a.read_text(),'new')

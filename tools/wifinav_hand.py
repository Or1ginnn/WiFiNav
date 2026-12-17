"""Freeze map-reviewed Train nominations before radio or task scoring."""
from pathlib import Path
import shutil
import sys

from wifinav_branch_dense import BATCH, PLAN
from wifinav_dense_radio import PIN, SOURCE
from wifinav_grid2 import checked, load, digest, commit, write
import wifinav_retest_radio as radio

SECOND = BATCH.parent/'structure01'
STRUCT = '7a44559be9f2fcdbe1f71a4e65b12da7fbb18187667d6cbec5c0ddd21ea56cb6'
# Grid images use +x right, +z down. First nomination is fixed as a direct
# comparison, regardless of outcome. Other sites test opposite sides and bends.
PICKS = {
    'GPyDUnjwZQy.L3': [(42,'右下环路出口'),(0,'中间横廊'),(35,'右上通道口'),(27,'左下支路深处'),(36,'左上区域内侧')],
    'g8Xrdbe9fir.L1': [(18,'下环左侧窄道'),(40,'下环右侧宽道'),(36,'上方入口窄道'),(38,'左侧内弯'),(72,'左侧支路尽头')],
    'QN2dRqwd84J.L1': [(39,'上方环路右侧'),(20,'上方环路左侧'),(87,'主横廊下方支路'),(160,'右侧纵廊'),(144,'左下转角')],
    'URjpCob8MGw.L1': [(211,'左上小环左侧'),(110,'小环下方出口'),(97,'右侧开阔区内侧'),(52,'中央纵廊'),(58,'左侧通道交会处')],
    '5biL7VEkByM.L1': [(207,'左上环路外侧'),(219,'左上环路内侧'),(290,'右上支路深处'),(322,'上方横廊'),(140,'上环向右分支')],
    'nGhNxKrgBPb.L1': [(42,'中央双通道下侧'),(87,'中央双通道上侧'),(6,'下通道左侧入口'),(371,'右侧回廊转角'),(244,'下方支路交会处')],
}
KEEP = {
    'CthA7sQNTPK.L2':'上方横廊连接多条支路',
    'ZNanfzgCdm3.L2':'中央开阔区向两端分支',
    'NEVASPhcrxR.L3':'两侧支路依靠中间长廊连接',
    'Z2DQddYp1fn.L1':'上下区域经狭窄连接段相通',
}


def nominate(key, screen, measured):
    indexed = {v['index']: v['xyz'] for v in screen['ranked']}
    ids = [i for i, label in PICKS[key]]
    if len(set(ids)) != 5 or not set(ids) <= (set(indexed) - measured):
        raise ValueError('duplicate, unscreened or previously measured position')
    return [dict(key=key, j=2000+i, site=dict(index=i, xyz=indexed[i])) for i in ids]


def prepare(root):
    base = load(checked(SOURCE/'fresh/plan.json', PIN))
    cfg = load(checked(SECOND/'fresh/plan.json', STRUCT))
    first = load(checked(BATCH/'fresh/plan.json', PLAN))
    assert cfg['prior'] == PLAN and cfg['geo'] == base['geo'] == first['geo']
    screens = load(checked(SECOND/'fresh/screen.json', cfg['screen']))
    assert set(screens) == set(PICKS) | set(KEEP)
    jobs = []
    for key, s in screens.items():
        if key in KEEP:
            assert 'skip' in s
            continue
        used = {j['site']['index'] for p in (base, first, cfg) for j in p['jobs'] if j['key']==key}
        jobs.extend(nominate(key, s, used))
    assert len(jobs) == 30
    root.mkdir()
    shutil.copytree(SOURCE/'geo', root/'geo')
    out = root/'fresh'
    out.mkdir()
    write(out/'plan.json', dict(commit=commit(), code=digest(Path(radio.__file__)),
          selector=digest(Path(__file__)), scope='fresh', geo=base['geo'], source=PIN,
          prior=STRUCT, jobs=jobs[::-1], seed=86, primary=[200000,12], specs=radio.SPECS,
          controls=KEEP, picks=PICKS))
    print(digest(out/'plan.json'))


if __name__ == '__main__':
    prepare(Path(sys.argv[1]))

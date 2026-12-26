"""Render the verified paired experiment as a standalone, offline HTML report."""
from pathlib import Path
import csv
import json
import sys


def render(root):
    def rows(name):
        with (root/name).open() as f:
            return list(csv.DictReader(f))
    s=json.loads((root/'summary.json').read_bytes())
    check=json.loads((root/'compare.json').read_bytes())
    d=rows('tasks.csv')
    if (s['status']['tasks']!=944 or len(d)!=944 or not check['matched'] or
            not check['complete'] or check['counts']['pairs']!=33984):
        raise ValueError('incomplete comparison')
    for name,v in s['groups'].items():
        for mode in ('held','frozen3','best3','any'):
            if sum(int(row[name+'_'+mode]) for row in d)!=v[mode]:
                raise ValueError((name,mode))
    choices={r['floor']:r for r in rows('floor_choices.csv') if r['group']=='wide_both'}
    compact={}
    for r in d:
        floor,j=r['task'].split(':')
        compact.setdefault(floor,[]).append([j,r['assigned'],round(float(r['assigned_gap_m'])*100,1),
            int(r['assigned_rescue']),int(r['wide_both_frozen3']),int(r['base_both_frozen3']),
            int(r['wide_both_any']),r['example']])
    for floor in s['floors']:
        k=floor['floor']
        floor['layouts']=choices[k]['frozen']
        floor['examples']=compact[k]
    s['pending']=len(check['unresolved'])
    template=Path(__file__).with_suffix('.html.in').read_text()
    (root/'index.html').write_text(template.replace('__PAYLOAD__',json.dumps(s,ensure_ascii=False).replace('<','\\u003c')))


if __name__=='__main__':
    render(Path(sys.argv[1]))

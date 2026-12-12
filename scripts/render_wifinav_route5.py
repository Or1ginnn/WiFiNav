"""Build the local-only 5 cm comparison using the v2 map renderer and palette."""
import json
from pathlib import Path
import sys


def render(data, target):
    text = data.read_text()
    payload = json.loads(text)
    assert len(payload['tasks']) == 20
    assert [payload[k]['stats']['tasks'] for k in ('train','val')] == [10000,1000]
    source = Path(__file__).with_name('wifinav_v2_review.html').read_text()
    page = Path(__file__).with_name('wifinav_route5.html').read_text()
    css = source[source.index('<style>'):source.index('</style>')+8]
    floor = source[source.index(' if(f!==floor)'):source.index(' draw();chart()')]
    draw = source[source.index('function prepare(id)'):source.index('function chart()')]
    draw = draw.replace('...route,...g','...route,...g,...t.old.path')
    at = " if($('yellow').checked)"
    assert at in draw and 'raster=' in floor
    draw = draw.replace(at, " if($('old').checked)path(t.old.path,'#ff9a7a',true);\n"+at)
    layers = source[source.index('<div class="layers">'):source.index('<div class="pad"><div class="scroll">')]
    layers = layers.replace('无线参考 · 蓝线','5 cm · 蓝实线').replace(
        '<label><input type="checkbox" id="yellow" checked>',
        '<label><input type="checkbox" id="old" checked>15 cm · 橙虚线</label>'
        '<label><input type="checkbox" id="yellow">')
    for key,value in [('STYLE',css),('LAYERS',layers),('FLOOR',floor),('DRAW',draw),
                      ('DATA',text.replace('<',r'\u003c'))]:
        assert page.count('__'+key+'__') == 1
        page = page.replace('__'+key+'__',value)
    with target.open('x') as stream:
        stream.write(page)


if __name__=='__main__':
    render(Path(sys.argv[1]),Path(sys.argv[2]))

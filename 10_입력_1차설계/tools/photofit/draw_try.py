import sys, json
sys.path.insert(0, '/home/claude/gui-demo/10_입력_1차설계')
from formproof_input import dimopt
from formproof_input.products import glasses as G, glasses_draw as D
run = sys.argv[1]
r = json.load(open(run + '/optimize_result.json'))
ids = [v['id'] for v in r['vars']]; x0 = [v['x0'] for v in r['vars']]; x1 = [v['x'] for v in r['vars']]
ad, _ = dimopt.adapter_for(run)
def pack(x):
    with ad.patched(x) as geo:
        body, lenses, info = G.build(geo)
        return dict(body=body, info=info, geo=geo, vars=dict(zip(ids, x)))
A, B = pack(x0), pack(x1)
ch = [(v['label'], round(v['x0'], 2), round(v['x'], 2), v.get('unit', '')) for v in r['vars']]
D.compare(A, B, 'cmp.png', None, title=f"AI 글래스 — 초기 대비 최적 설계 · 무게 {r['mass0']} g → {r['mass']} g · 단위 mm", changes=ch)

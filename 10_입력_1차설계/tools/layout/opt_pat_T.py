import json, numpy as np, opt_pat as O
from multiprocessing import Pool
SG = 0.6
def costT(combo, u, fixed_mov=None):
    mov, sheets = O.layout(combo, u)
    if fixed_mov is not None: mov = fixed_mov
    pen = O.check(mov)
    if pen > 0: return 1e4 + 100*pen, None
    r = O.evaluate(mov, sheets)
    return r['skin_T'] + 50*max(0, r['sheet_g'] - SG) + 50*max(0, r['ear_diff_g'] - O.EAR_LIM), r
O.cost = costT
if __name__ == '__main__':
    O.model()
    with Pool(2) as p:
        a, b = p.map(O.search, [((-1, -1), 2000, 800, O.PATENT['mov']), ((-1, -1), 4000, 1200, None)])
    for k, x in (('sheets_only', a), ('layout', b)):
        mov, sh = O.layout((-1, -1), np.array(x[2])); mov = O.PATENT['mov'] if k == 'sheets_only' else mov
        print(k, x[3], [(n, s, round(y)) for n, s, y in mov], [(s['side'], round(s['y0']), round(s['y1']), s['t']) for s in sh], flush=True)
    json.dump(dict(sheets_only=dict(u=a[2], r=a[3]), layout=dict(u=b[2], r=b[3])), open('opt_pat_T_v1.json', 'w'), ensure_ascii=False)

"""시험 1: 겉모양(다리 두께 · 앞쪽 높이 · 뒤쪽 높이, 사진 디자인 ±20%) + 특허 배치 + 직사각형 시트(구리 0.3 g) — 온도 · 총무게.
시험 2용으로 배터리(60) 온도도 기록."""
import sys, json, itertools, time, numpy as np
sys.path.insert(0, '/home/claude/gui-demo/10_입력_1차설계')
from multiprocessing import Pool
def one(x):
    import opt_pat as O, adj, adjopt as X, lay
    from formproof_input import dimopt
    from formproof_input.products import glasses as G
    t, h40, h80 = x
    ad = dimopt.GlassesAdapter({}, dict(template=dict(id='AG-gm', name='AI 글래스 — 렌즈 50')))
    S = G.STYLES['gm']
    with ad.patched([t, h40, h80, S['rim'], S['depth'], 0.0, 60.0]) as geo:
        M = lay.Model(geo)
    M.hgt = {s: np.array([(M.tm[:, j, :] & (np.sign(M.X[:, j, :]) == s)).any(1).sum()*lay.H for j in range(len(M.ys))]) for s in (1, -1)}
    O.M = M; A = adj.Adj(M)
    mov = O.PATENT['mov']; fit = O.check(mov)
    best = None
    for y1 in range(40, 121, 8):
        b = ((A.lay_s == -1) & (A.lay_y >= 8) & (A.lay_y <= y1)).astype(float); b = b*0.3/(b.sum()*A.cu_g_per)
        r = X.verify(A, mov, b)
        if best is None or r['Tmax'] < best['Tmax']: best = dict(r, y1=y1, t_mm=round(0.1*float(b.max()), 3))
    # 배터리 60 온도 (그 칸들의 최고)
    kap = np.zeros(A.nl); b = ((A.lay_s == -1) & (A.lay_y >= 8) & (A.lay_y <= best['y1'])).astype(float); b = b*0.3/(b.sum()*A.cu_g_per)
    T, _ = A.solve(b*A.kmax + 1e-9, X.build_q(M, mov, hard=True))
    cell = M.idx[M.temple(-1, 8, 28)]; best['T_batt60'] = round(float(T[cell].max() + 25), 2)
    best.update(t=t, h40=h40, h80=h80, fit=float(fit))
    return best
if __name__ == '__main__':
    t0 = time.time()
    xs = list(itertools.product((4.4, 5.5, 6.6), (11.8, 14.7, 17.6), (11.0, 13.7, 16.4)))
    with Pool(2) as p:
        res = []
        for r in p.imap_unordered(one, xs):
            res.append(r); print({k: r[k] for k in ('t', 'h40', 'h80', 'Tmax', 'total_g', 'nose_g', 'T_batt60', 'y1', 'fit')}, flush=True)
    json.dump(res, open('ext_sweep_v1.json', 'w'), default=float)
    print('done', round(time.time() - t0), 's')

"""특허 US 12,265,226 (Vuzix) 배치를 초기 설계로 한 부품 배치 최적화. 부품 무게·발열·크기와 시트 물성은 모두 가정 (특허에 수치 없음)."""
import sys, json, time, itertools, numpy as np
sys.path.insert(0, '/home/claude/gui-demo/10_입력_1차설계')
import lay
from lay import Model, G, H, Y_NOSE, Y_EAR
from multiprocessing import Pool
G.K_SPREAD = 400.0            # 특허 시트 재료: 구리·알루미늄 등 → 구리 400 W/mK 가정
# 이름: g, W, L(y) · h(z) · t(x), 부호 = 특허 도면 부호
P = dict(board=dict(g=3.0, W=0.40, L=30, h=9, t=2.5, ko='왼쪽 회로 기판 + 프로세서 (62 · 54)'),
         cellA=dict(g=1.4, W=0, L=20, h=9, t=3.0, ko='다리 배터리 (60)'),
         cell50=dict(g=1.3, W=0, L=25, h=8, t=3.0, ko='오른쪽 뒤 배터리 (50)'),
         cell56=dict(g=1.3, W=0, L=25, h=8, t=3.0, ko='왼쪽 뒤 배터리 (56)'),
         proj=dict(g=2.0, W=0.15, L=30, h=9, t=3.0, ko='프로젝터 (70)'),
         board64=dict(g=0.8, W=0.05, L=18, h=8, t=2.0, ko='오른쪽 회로 기판 (64)'),
         vib=dict(g=0.4, W=0, L=8, h=5, t=3.0, ko='진동 소자 (52 · 58)'),
         speaker=dict(g=1.2, W=0, L=12, h=7, t=3.0, ko='스피커 (분해도 이미지)'),
         camera=dict(g=1.0, W=0.05, L=4, h=6, t=6, ko='카메라 + 조도 센서 (12)'),
         touch=dict(g=0.3, W=0, L=30, h=8, t=0.4, ko='터치 패드 (72)'),
         waveguide=dict(g=0.8, W=0, L=1, h=24, t=30, ko='도파로 모듈 (80)'))
YMAX = 122.0; GAP = 1.0
T_LIM, EAR_LIM = 40.0, 0.5
M = None
def model():
    global M
    if M is None:
        M = Model(G.template_geometry('gm', 50.0))
        M.hgt = {s: np.array([(M.tm[:, j, :] & (np.sign(M.X[:, j, :]) == s)).any(1).sum()*H for j in range(len(M.ys))]) for s in (1, -1)}
    return M
FIXED = [('camera', 1, 2.0), ('waveguide', 1, 1.0), ('proj', 1, 23.0), ('touch', 1, 55.0), ('speaker', 1, 104.0), ('speaker', -1, 104.0),
         ('vib', 1, 116.0), ('vib', -1, 116.0)]
INTERIOR = ('board', 'cellA', 'cell50', 'cell56', 'proj', 'board64', 'vib', 'speaker')
PATENT = dict(mov=[('board', -1, 44.0), ('cellA', -1, 18.0), ('board64', 1, 49.0), ('cell50', 1, 76.0), ('cell56', -1, 76.0)],
              sheets=[dict(side=-1, y0=8.0, y1=60.0, t=0.05)])          # 특허 312 · 314 · 318: 기판 · 배터리 60 과 다리 안쪽 벽을 잇는 시트 (두께 가정)
def layout(combo, u):
    bs, cs = combo
    y = lambda v, L: 8 + L/2 + v*(YMAX - 8 - L)
    mov = [('board', bs, y(u[0], 30)), ('cellA', cs, y(u[1], 20)), ('board64', 1, y(u[2], 18)), ('cell50', 1, y(u[3], 25)), ('cell56', -1, y(u[4], 25))]
    sheets = []
    for s, k in ((1, 5), (-1, 7)):
        a, b = sorted((8 + u[k]*114, 8 + u[k+1]*114)); sheets.append(dict(side=s, y0=a, y1=b, t=round(0.1*u[9 if s == 1 else 9], 3) if False else 0.0))
    t1, t2 = round(0.1*u[9], 3), round(0.1*u[9], 3)
    sheets[0]['t'] = t1 if sheets[0]['y1'] - sheets[0]['y0'] > 1 else 0
    sheets[1]['t'] = t2 if sheets[1]['y1'] - sheets[1]['y0'] > 1 else 0
    return mov, sheets
def check(mov):
    Mo = model(); pen = 0.0
    parts = FIXED + mov
    for s in (1, -1):
        seg = sorted((yc - P[n]['L']/2, yc + P[n]['L']/2) for n, sd, yc in parts if sd == s and n in INTERIOR)
        for (a0, a1), (b0, b1) in zip(seg, seg[1:]): pen += max(0, a1 + GAP - b0)
        for n, sd, yc in mov:
            if sd != s: continue
            j = (Mo.ys > yc - P[n]['L']/2) & (Mo.ys < yc + P[n]['L']/2)
            pen += max(0, P[n]['h'] + 2 - Mo.hgt[s][j].min()) + max(0, 8 - (yc - P[n]['L']/2)) + max(0, yc + P[n]['L']/2 - YMAX)
    return pen
def evaluate(mov, sheets, full=False):
    Mo = model(); parts = FIXED + mov
    src = []
    for n, s, yc in parts:
        W = P[n]['W']
        if W <= 0: continue
        if n == 'camera':
            c = Mo.info['camera']; m = Mo.occ & (np.hypot(Mo.X - s*c['x'], Mo.Z - c['z']) < 4) & (Mo.Y < 7)
        else: m = Mo.temple(s, yc - P[n]['L']/2, yc + P[n]['L']/2)
        src.append((m, W))
    T = Mo.solve(src, sheets)
    ts, ys_, ss = Mo.skin(T)
    occ = Mo.occ; w = Mo.frame_g/occ.sum()
    m_ = [Mo.frame_g, Mo.lens_g]; my = [w*Mo.Y[occ].sum(), Mo.lens_g*1.0]; mx = [0, 0]
    for n, s, yc in parts:
        g = P[n]['g']; m_.append(g); my.append(g*yc); mx.append(g*s*62.0)
    sg = 0.0
    for sh in sheets:
        if sh['t'] > 0.005:
            g = sh['t']*10.0*(sh['y1'] - sh['y0'])*8.96e-3; sg += g; m_.append(g); my.append(g*(sh['y0'] + sh['y1'])/2); mx.append(g*sh['side']*62.0)
    Mt = sum(m_); ycg = sum(my)/Mt; xcg = sum(mx)/Mt
    nose = (Y_EAR - ycg)/(Y_EAR - Y_NOSE); ear = (1 - nose)*Mt
    yb = [yc for n, s, yc in mov if n == 'board'][0]; sb = [s for n, s, yc in mov if n == 'board'][0]
    wire = sum(abs(yc - yb) if s == sb else (yb + yc + 130) for n, s, yc in parts if n in ('cellA', 'cell50', 'cell56', 'proj', 'board64', 'speaker'))
    r = dict(skin_T=round(ts, 1), hot_y=round(ys_), hot_side='R' if ss > 0 else 'L', total_g=round(float(Mt), 1), nose_pct=round(float(100*nose), 1),
             nose_g=round(float(nose*Mt), 1), ear_diff_g=round(float(abs(ear*xcg/62.0)), 2), sheet_g=round(float(sg), 2), wire_mm=round(float(wire)))
    return (r, T) if full else r
def cost(combo, u, sheets_only=None):
    mov, sheets = layout(combo, u)
    if sheets_only is not None: mov = sheets_only
    pen = check(mov)
    if pen > 0: return 1e4 + 100*pen, None
    r = evaluate(mov, sheets)
    v = max(0, r['skin_T'] - T_LIM)*50 + max(0, r['ear_diff_g'] - EAR_LIM)*50
    return r['nose_g'] + 2*r['sheet_g'] + 0.004*r['wire_mm'] + v, r
def search(args):
    combo, n_rand, n_pat, fixed_mov = args
    rng = np.random.default_rng(abs(hash(str(combo))) % 1000); best = (1e9, None, None); ne = 0
    for _ in range(n_rand):
        u = rng.random(10); c, r = cost(combo, u, fixed_mov); ne += r is not None
        if c < best[0]: best = (c, u, r)
    u = best[1].copy(); step = 0.15; it = 0
    while it < n_pat and step > 0.004:
        imp = False
        for k in rng.permutation(10):
            for d in (step, -step):
                v = u.copy(); v[k] = np.clip(v[k] + d, 0, 1); c, r = cost(combo, v, fixed_mov); it += 1; ne += r is not None
                if c < best[0]: best = (c, v, r); u = v; imp = True; break
        if not imp: step /= 2
    return combo, best[0], best[1].tolist(), best[2], ne
if __name__ == '__main__':
    t0 = time.time(); model()
    out = {}
    for nm, sh in (('patent_nosheet', []), ('patent', PATENT['sheets'])):
        r = evaluate(PATENT['mov'], sh); out[nm] = dict(mov=PATENT['mov'], sheets=sh, r=r); print(nm, r, 'fit', check(PATENT['mov']), flush=True)
    with Pool(2) as pool:
        so = pool.map(search, [((-1, -1), 2000, 800, PATENT['mov'])])[0]          # 특허 배치 그대로 + 시트만 최적화
        print('sheets only', so[1], so[3], flush=True)
        res = pool.map(search, [(c, 4000, 1200, None) for c in itertools.product((1, -1), (1, -1))])
    res.sort(key=lambda x: x[1])
    for c, v, u, r, ne in res: print(c, round(v, 2), r, ne, flush=True)
    out['sheets_only'] = dict(combo=[-1, -1], u=so[2], r=so[3], cost=so[1])
    out['res'] = [dict(combo=list(c), cost=v, u=u, r=r, evals=ne) for c, v, u, r, ne in res]
    out['seconds'] = round(time.time() - t0)
    json.dump(out, open('opt_pat_v1.json', 'w'), ensure_ascii=False, indent=1)
    print('done', out['seconds'], 's')

"""AI 글래스 부품 배치 최적화 (분해도 이미지의 부품 14종). 부품값은 모두 가정."""
import sys, json, time, itertools, numpy as np
sys.path.insert(0, '/home/claude/gui-demo/10_입력_1차설계')
from lay import Model, G, H, Y_NOSE, Y_EAR
from multiprocessing import Pool
# 이름: g, W, L(y) · h(z) · t(x) mm  — 가정
P = dict(board=dict(g=3.5, W=0.40, L=30, h=9, t=2.5, ko='메인보드 + AI 칩'), battery=dict(g=4.0, W=0, L=36, h=9, t=3.0, ko='배터리'),
         bat_half=dict(g=2.0, W=0, L=19, h=9, t=3.0, ko='배터리 (절반)'), antenna=dict(g=0.3, W=0, L=20, h=6, t=1.0, ko='안테나 (Wi-Fi · BT)'),
         display=dict(g=1.5, W=0.15, L=12, h=8, t=3.0, ko='디스플레이 광원 (Micro LED)'), speaker=dict(g=1.2, W=0, L=12, h=7, t=3.0, ko='스피커'),
         camera=dict(g=1.0, W=0.05, L=4, h=6, t=6, ko='전면 카메라'), hinge=dict(g=1.0, W=0, L=5, h=10, t=4, ko='스프링 힌지'),
         led=dict(g=0.1, W=0, L=2, h=2, t=2, ko='표시등'), als=dict(g=0.1, W=0, L=2, h=3, t=3, ko='조도 센서'), mic=dict(g=0.15, W=0, L=3, h=3, t=2, ko='마이크'),
         touch=dict(g=0.3, W=0, L=30, h=8, t=0.4, ko='터치 영역'), waveguide=dict(g=0.8, W=0, L=1, h=24, t=30, ko='광도파로'))
SPK = (98.0, 110.0); DISP = (8.0, 20.0); GAP = 1.0; YMAX = 122.0
T_LIM, EAR_LIM = 40.0, 0.5
M = None
def model():
    global M
    if M is None:
        M = Model(G.template_geometry('gm', 50.0))
        ys = M.ys; M.hgt = {s: np.array([(M.tm[:, j, :] & (np.sign(M.X[:, j, :]) == s)).any(1).sum()*H for j in range(len(ys))]) for s in (1, -1)}
    return M
def fixed_parts():
    c = model().info['camera']
    F = []
    for s in (1, -1):
        F += [('camera', s, 2.0), ('hinge', s, 6.0), ('speaker', s, 104.0), ('mic', s, 14.0), ('mic', s, 90.0)]
    F += [('display', 1, 14.0), ('waveguide', 1, 1.0), ('led', 1, 1.0), ('als', 0, 1.0), ('touch', 1, 55.0)]
    return F
def layout(combo, u):
    """combo = (board side, battery mode R/L/S, antenna side). u ∈ [0,1]^10 → 부품 목록 · 시트 2장."""
    bs, bm, as_ = combo
    y = lambda v, L: 8 + L/2 + v*(YMAX - 8 - L)
    mov = [('board', bs, y(u[0], 30))]
    if bm == 'S': mov += [('bat_half', 1, y(u[1], 19)), ('bat_half', -1, y(u[2], 19))]
    else: mov += [('battery', 1 if bm == 'R' else -1, y(u[1], 36))]
    mov += [('antenna', as_, y(u[3], 20))]
    sheets = []
    for s, k in ((1, 4), (-1, 7)):
        a, b = sorted((8 + u[k]*114, 8 + u[k+1]*114)); sheets.append(dict(side=s, y0=a, y1=b, t=round(0.1*u[k+2], 3)))
    return mov, sheets
def check(mov, sheets):
    Mo = model(); pen = 0.0
    for s in (1, -1):
        seg = [(SPK[0], SPK[1], 'speaker')] + ([(DISP[0], DISP[1], 'display')] if s == 1 else [])
        seg += [(yc - P[n]['L']/2, yc + P[n]['L']/2, n) for n, sd, yc in mov if sd == s]
        seg.sort()
        for (a0, a1, _), (b0, b1, _) in zip(seg, seg[1:]): pen += max(0, a1 + GAP - b0)
        for n, sd, yc in mov:
            if sd != s: continue
            j = (Mo.ys > yc - P[n]['L']/2) & (Mo.ys < yc + P[n]['L']/2)
            pen += max(0, P[n]['h'] + 2 - Mo.hgt[s][j].min())
            if n == 'antenna':
                for sh in sheets:
                    if sh['side'] == s and sh['t'] > 0.005: pen += max(0, min(sh['y1'], yc + 10) - max(sh['y0'], yc - 10))
    return pen
def evaluate(mov, sheets, full=False):
    Mo = model(); parts = fixed_parts() + mov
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
    sheet_g = 0
    for sh in sheets:
        if sh['t'] > 0.005:
            g = sh['t']*10.0*(sh['y1'] - sh['y0'])*G.RHO_SPREAD; sheet_g += g; m_.append(g); my.append(g*(sh['y0'] + sh['y1'])/2); mx.append(g*sh['side']*62.0)
    Mt = sum(m_); ycg = sum(my)/Mt; xcg = sum(mx)/Mt
    nose = (Y_EAR - ycg)/(Y_EAR - Y_NOSE); ear = (1 - nose)*Mt
    bs, yb = [(s, yc) for n, s, yc in mov if n == 'board'][0]
    wire = sum(abs(yc - yb) if s == bs else (yb + yc + 130) for n, s, yc in parts if n in ('battery', 'bat_half', 'antenna', 'speaker', 'display', 'touch'))
    r = dict(skin_T=round(ts, 1), hot_y=round(ys_), hot_side='R' if ss > 0 else 'L', total_g=round(float(Mt), 1), nose_pct=round(float(100*nose), 1), nose_g=round(float(nose*Mt), 1),
             ear_diff_g=round(float(abs(ear*xcg/62.0)), 2), sheet_g=round(float(sheet_g), 2), wire_mm=round(float(wire)))
    return (r, T) if full else r
def cost(combo, u):
    mov, sheets = layout(combo, u); pen = check(mov, sheets)
    if pen > 0: return 1e4 + 100*pen, None
    r = evaluate(mov, sheets)
    v = max(0, r['skin_T'] - T_LIM)*50 + max(0, r['ear_diff_g'] - EAR_LIM)*50
    return r['nose_g'] + 2*r['sheet_g'] + 0.004*r['wire_mm'] + v, r
def search(combo, n_rand=6000, n_pat=1500, seed=0):
    rng = np.random.default_rng(seed + hash(combo) % 1000); best = (1e9, None, None); ne = 0
    for _ in range(n_rand):
        u = rng.random(10); c, r = cost(combo, u); ne += r is not None
        if c < best[0]: best = (c, u, r)
    u = best[1].copy(); step = 0.15; it = 0
    while it < n_pat and step > 0.004:
        imp = False
        for k in rng.permutation(10):
            for d in (step, -step):
                v = u.copy(); v[k] = np.clip(v[k] + d, 0, 1); c, r = cost(combo, v); it += 1; ne += r is not None
                if c < best[0]: best = (c, v, r); u = v; imp = True; break
        if not imp: step /= 2
    return combo, best[0], best[1].tolist(), best[2], ne
if __name__ == '__main__':
    t0 = time.time(); model()
    init_mov = [('board', 1, 37.0), ('battery', 1, 72.0), ('antenna', -1, 60.0)]      # 이미지 배치: 한쪽 다리에 보드 · 배터리, 반대쪽에 안테나
    r0 = evaluate(init_mov, []); print('초기 (이미지 배치, 시트 없음)', r0, 'fit pen', check(init_mov, []), flush=True)
    t1 = time.time(); evaluate(init_mov, []); print('eval s', round(time.time() - t1, 3), flush=True)
    combos = list(itertools.product((1, -1), 'RLS', (1, -1)))
    with Pool(2) as pool: res = pool.map(search, combos)
    res.sort(key=lambda x: x[1])
    for c, v, u, r, ne in res: print(c, round(v, 2), r, ne, flush=True)
    json.dump(dict(init=dict(mov=init_mov, sheets=[], r=r0), res=[dict(combo=list(c), cost=v, u=u, r=r, evals=ne) for c, v, u, r, ne in res], seconds=round(time.time() - t0)), open('opt_v2.json', 'w'), ensure_ascii=False, indent=1)
    print('done', round(time.time() - t0), 's')

"""AI 글래스 부품 배치 시제품: 3D 복셀 열전도(정상상태) + 무게 배분(정역학). 단계 1·2 (검증 · 손 배치 비교)."""
import sys, json, time, numpy as np
sys.path.insert(0, '/home/claude/gui-demo/10_입력_1차설계')
import scipy.sparse as sp
from pypardiso import spsolve
from formproof_input.products import glasses as G, glasses_ai as A
H = A.H
# 부품 가정표 (g, W, 길이 mm) — 합계 15 g · 0.5 W 는 기존 가정과 같게
PARTS = dict(board=dict(g=3.5, W=0.40, L=30.0), camera=dict(g=1.5, W=0.10, L=8.0), battery=dict(g=4.0, W=0.0, L=36.0),
             speakerR=dict(g=1.2, W=0, L=12.0), speakerL=dict(g=1.2, W=0, L=12.0), mics=dict(g=0.6, W=0, L=0), antenna=dict(g=0.3, W=0, L=20.0),
             charge=dict(g=0.3, W=0, L=6.0), hinge_wire=dict(g=2.4, W=0, L=0))
Y_NOSE, Y_EAR = 4.0, 118.0
class Model:
    def __init__(self, geo):
        body, lenses, info, occ, o = A.exterior(geo)
        self.info, self.occ, self.o = info, occ, np.asarray(o, float)
        nz, ny, nx = occ.shape
        self.xs = o[0] + H*(np.arange(nx)+.5); self.ys = o[1] + H*(np.arange(ny)+.5); self.zs = o[2] + H*(np.arange(nz)+.5)
        self.Z, self.Y, self.X = np.meshgrid(self.zs, self.ys, self.xs, indexing='ij')
        mb = G.mass_budget(body, lenses, info, None)
        self.frame_g, self.lens_g = mb['frame_g'], mb['lens_g']
        self.idx = -np.ones(occ.shape, int); self.idx[occ] = np.arange(occ.sum())
        p = [q for q in info['pods'] if q['side'] > 0][0]; self.pod = p
        tm = occ & (np.abs(self.X) > 50) & (self.Y > p['y0'])       # 다리 칸
        self.tm = tm
        ax = np.where(tm, np.abs(self.X), 1e9)
        self.axmin = ax.min(axis=2, keepdims=True)                 # (z, y) 줄마다 머리 쪽 첫 칸의 |x|
        self.depth = np.where(tm, np.round((np.abs(self.X) - self.axmin)/H), -1).astype(int)   # 머리 쪽 면에서 몇 번째 칸
    def temple(self, side, y0, y1):
        return self.tm & (np.sign(self.X) == side) & (self.Y >= y0) & (self.Y < y1)
    HEAD = dict(T=34.0, h=50.0, y0=15.0, y1=95.0)      # 가정: 피부 34 °C, 관자놀이~귀 앞 다리 안쪽 면이 가볍게 닿음 50 W/m²K (견고성 확인 범위 0–200)
    def contact(self):
        return self.tm & (self.depth == 0) & (self.Y >= self.HEAD['y0']) & (self.Y <= self.HEAD['y1'])
    def solve(self, sources, sheet=None, head=True):
        """sources: [(mask, W)], sheet: dict(side, y0, y1, t) — 흑연 시트 (다리 안쪽 면에서 한 칸 안)."""
        occ = self.occ; n = occ.sum()
        k = np.where(occ, G.K_FRAME, 0.0)
        kin = np.zeros(occ.shape)                         # 면 방향(y, z) 추가 전도 (W/K 단위, 시트 = K·t)
        for sh_ in ([sheet] if isinstance(sheet, dict) else (sheet or [])):
            if sh_['t'] > 0.005 and sh_['y1'] > sh_['y0']:
                m = self.temple(sh_['side'], sh_['y0'], sh_['y1'])
                kin[m & (self.depth == 1)] = G.K_SPREAD * sh_['t'] * 1e-3
        rows, cols, vals = [], [], []; diag = np.zeros(n); rhs = np.zeros(n)
        hm = H*1e-3
        for ax_ in range(3):
            sl_a = [slice(None)]*3; sl_b = [slice(None)]*3; sl_a[ax_] = slice(0, -1); sl_b[ax_] = slice(1, None)
            a, b = occ[tuple(sl_a)], occ[tuple(sl_b)]
            both = a & b
            g = G.K_FRAME * hm * np.ones(both.sum())
            if ax_ != 2:                                  # 축 0 = z, 1 = y (면 방향), 2 = x (두께 방향)
                g = g + np.minimum(kin[tuple(sl_a)][both], kin[tuple(sl_b)][both])
            ia, ib = self.idx[tuple(sl_a)][both], self.idx[tuple(sl_b)][both]
            rows += [ia, ib]; cols += [ib, ia]; vals += [-g, -g]
            np.add.at(diag, ia, g); np.add.at(diag, ib, g)
            # 노출면 대류
            for s_, o_ in ((a & ~b, tuple(sl_a)), (b & ~a, tuple(sl_b))):
                i = self.idx[o_][s_]; np.add.at(diag, i, G.H_CONV*hm*hm)
        # 격자 경계면도 노출
        for ax_ in range(3):
            for end in (0, -1):
                sl = [slice(None)]*3; sl[ax_] = end
                i = self.idx[tuple(sl)][occ[tuple(sl)]]; np.add.at(diag, i, G.H_CONV*hm*hm)
        if head:                                          # 머리 접촉: 안쪽 면 칸 → 피부 (T_skin) 로 열이 빠짐
            ic = self.idx[self.contact()]; gc = self.HEAD['h']*hm*hm
            np.add.at(diag, ic, gc); rhs[ic] += gc*(self.HEAD['T'] - G.T_AMB)
        for m, W in sources:
            i = self.idx[m]; rhs[i] += W/len(i)
        K = sp.csr_matrix((np.r_[np.concatenate(vals), diag], (np.r_[np.concatenate(rows), np.arange(n)], np.r_[np.concatenate(cols), np.arange(n)])), shape=(n, n))
        T = np.zeros(occ.shape); T[occ] = G.T_AMB + spsolve(K, rhs)
        return T
    def skin(self, T):
        """머리 쪽 다리 면 (양쪽 다리 안쪽 첫 칸) 최고 온도 · 위치."""
        m = self.tm & (self.depth == 0) & (self.Y > 12)
        i = np.argmax(np.where(m, T, 0)); k = np.unravel_index(i, T.shape)
        return float(T[k]), float(self.Y[k]), float(np.sign(self.X[k]))
    def balance(self, lay):
        """lay: {part: (side, y_center)} — 코/귀 하중 · 좌우 차."""
        occ = self.occ; w = self.frame_g/occ.sum()
        m = [w*occ.sum(), self.lens_g]; my = [w*self.Y[occ].sum(), self.lens_g*1.0]; mx = [0.0, 0.0]
        for nme, (side, y) in lay.items():
            g = PARTS[nme]['g']; m.append(g); my.append(g*y); mx.append(g*side*62.0)
        M = sum(m); ycg = sum(my)/M; xcg = sum(mx)/M
        nose = (Y_EAR - ycg)/(Y_EAR - Y_NOSE)
        ear = (1-nose)*M; dear = ear*xcg/62.0             # 오른쪽 귀 − 왼쪽 귀 (g)
        return dict(total=round(float(M), 1), ycg=round(float(ycg), 1), nose_pct=round(float(100*nose), 1), nose_g=round(float(nose*M), 1), ear_g=round(float(ear), 1), ear_diff_g=round(float(dear), 2))
def evaluate(M, lay, sheet=None):
    src = []
    for nme, (side, y) in lay.items():
        P = PARTS[nme]
        if P['W'] > 0:
            if nme == 'camera':
                c = M.info['camera']; m = M.occ & (np.hypot(M.X - c['x'], M.Z - c['z']) < 4) & (M.Y < 7)
            else:
                m = M.temple(side, y - P['L']/2, y + P['L']/2)
            src.append((m, P['W']))
    T = M.solve(src, sheet)
    ts, ys, ss = M.skin(T)
    b = M.balance(lay)
    # 배선: 메인보드에서 각 부품까지 (같은 쪽 = y 차, 반대쪽 = 앞 테를 건넘)
    sb, yb = lay['board']; wire = 0
    for nme, (side, y) in lay.items():
        if nme in ('board', 'hinge_wire', 'mics'): continue
        wire += abs(y - yb) if side == sb or side == 0 else (yb + y + 130)
    return dict(skin_T=round(ts, 1), hot_y=round(ys), hot_side='R' if ss > 0 else 'L', Tmax=round(float(T.max()), 1), wire_mm=round(wire), **b), T
if __name__ == '__main__':
    geo = G.template_geometry('gm', 50.0)
    t0 = time.time(); M = Model(geo); print('model', round(time.time()-t0, 1), 's', M.occ.sum(), 'vox', 'frame', M.frame_g, 'lens', M.lens_g, 'pod', M.pod['y0'], M.pod['y1'], 'temple vox', int(M.tm.sum()))
    fixed = dict(camera=(1, 2.0), speakerR=(1, 104.0), speakerL=(-1, 104.0), mics=(0, 20.0), charge=(1, 112.0), hinge_wire=(0, 8.0))
    LAY = {
        'A 현재 (오른쪽 앞에 몰림)': dict(fixed, board=(1, 22.0), battery=(1, 58.0), antenna=(-1, 30.0)),
        'B 배터리 뒤로': dict(fixed, board=(1, 22.0), battery=(1, 84.0), antenna=(-1, 30.0)),
        'C 배터리 왼쪽 다리': dict(fixed, board=(1, 22.0), battery=(-1, 26.0), antenna=(-1, 70.0)),
        'D 배터리 왼쪽 뒤 · 보드 뒤로': dict(fixed, board=(1, 40.0), battery=(-1, 84.0), antenna=(-1, 30.0)),
    }
    # 검증: 1차원 모델과 비교 (보드 0.5 W 한 곳)
    th = G.thermal(M.info, None)
    P0 = PARTS['board']['W']; PARTS['board']['W'] = 0.5; PARTS['camera']['W'] = 0.0
    r, _ = evaluate(M, LAY['A 현재 (오른쪽 앞에 몰림)']); print('검증 0.5 W 한 곳: 3D', r['skin_T'], 'Tmax', r['Tmax'], '| 1D', th['T'])
    PARTS['board']['W'] = P0; PARTS['camera']['W'] = 0.10
    out = {}
    for nme, lay in LAY.items():
        t0 = time.time(); r, T = evaluate(M, lay); out[nme] = r
        print(nme, r, round(time.time()-t0, 1), 's', flush=True)
    sh = dict(side=1, y0=37.0, y1=100.0, t=0.085)
    r, _ = evaluate(M, LAY['A 현재 (오른쪽 앞에 몰림)'], sh); print('A + 시트', r)
    json.dump(out, open('step2.json', 'w'), ensure_ascii=False, indent=1)

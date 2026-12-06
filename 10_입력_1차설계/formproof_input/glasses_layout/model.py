"""3D 정상상태 열전도 복셀 모델 (특허 형상 · 마네킹 머리 접촉) + 방열 시트 설계 변수의 adjoint 미분.
가정 (특허에 수치 없음): 하우징 플라스틱 k 0.2, 공기 0.03, 기판 10, 프로세서 30, 배터리 2, 프로젝터 15, 렌즈 1.0 W/mK,
바깥면 자연대류+복사 10 W/m²K · 25 °C, 머리에 닿는 면(머리까지 1.5 mm 안) 50 W/m²K · 피부 34 °C, 시트 구리 400 W/mK."""
import numpy as np, scipy.sparse as sp
from pypardiso import factorized
from . import geom as GM, parts as PT, head as HD

K_SHELL, K_AIR, K_LENS, K_CU = 0.2, 0.03, 1.0, 400.0
H_CONV, T_AMB, H_HEAD, T_SKIN = 10.0, 25.0, 50.0, 34.0
GAP_FAR = 6.0                # 머리와 6 mm 안의 면: 공기층 전도 + 복사로 피부와 열교환 (k_air/간격 + 5, 최대 50 W/m²K)
CU_DENS = 8.96e-3            # g/mm³
GAP_CONTACT = 1.5
R_PART = 0.3e-3/0.03         # 서로 다른 부품이 맞닿는 면: 0.3 mm 공기층 (가정, 특허 316 단열재 자리) — 격자 크기와 무관하게

class _Full:
    """M.X[M.occ] 처럼 쓰던 코드를 그대로 두기 위한 얇은 감싸개 (occ 칸 값만 가짐)."""
    def __init__(self, M, v):
        self.M, self.v = M, v
    def __getitem__(self, k):
        if k is self.M.occ:
            return self.v
        raise KeyError('occ 칸만 지원')


class Model:
    _CACHE = {}

    def __init__(self, h=1.0, swap=False):
        """현재 형상(geom.set_shape)으로 격자를 만든다. 머리 · 앞 테 · 렌즈는 형상과 무관해 격자 크기별로 저장해 다시 씀."""
        self.h = h; self.swap = swap
        lo, hi = np.array(GM.BBOX[0]) + h/2, np.array(GM.BBOX[1])
        self.xs = np.arange(lo[0], hi[0], h); self.ys = np.arange(lo[1], hi[1], h); self.zs = np.arange(lo[2], hi[2], h)
        sh = (len(self.xs), len(self.ys), len(self.zs))
        C = Model._CACHE.get(h)
        if C is None:
            C = dict(front=np.zeros(sh, bool), lens=np.zeros(sh, bool), head=np.zeros(sh, np.float32))
            ch = max(1, int(4e6//(sh[1]*sh[2])))
            for i in range(0, sh[0], ch):
                X, Y, Z = np.meshgrid(self.xs[i:i + ch], self.ys, self.zs, indexing='ij')
                P = np.stack([X, Y, Z], -1)
                dfr = np.minimum(GM.front_sdf(P), GM.nosepad_sdf(P)); dle = GM.lens_sdf(P)
                C['front'][i:i + ch] = dfr < 0; C['lens'][i:i + ch] = (dle < 0) & (dfr >= 0)
                C['head'][i:i + ch] = HD.sdf(P)
            Model._CACHE[h] = C
        self.headgap = C['head']
        solid = C['front'] | C['lens']; cav = np.zeros(sh, bool); temple = np.zeros(sh, bool)
        self.dp = np.zeros(sh, np.float32)
        # 다리는 다리 둘레 상자 안에서만 계산 (|x| > 40)
        ix = np.where(np.abs(self.xs) > 40)[0]
        ch = max(1, int(4e6//(sh[1]*sh[2])))
        for s0 in range(0, len(ix), ch):
            ii = ix[s0:s0 + ch]
            X, Y, Z = np.meshgrid(self.xs[ii], self.ys, self.zs, indexing='ij')
            P = np.stack([X, Y, Z], -1)
            dts = np.minimum(GM.temple_sdf(P, 1), GM.temple_sdf(P, -1))
            dcv = np.minimum(GM.temple_sdf(P, 1, inset=GM.WALL), GM.temple_sdf(P, -1, inset=GM.WALL))
            temple[ii] = dts < 0; cav[ii] = (dcv < 0) & (Y > 9.0); solid[ii] |= dts < 0
            sd = np.sign(X)                                   # 왼쪽 · 오른쪽 다리 형상이 다를 수 있음
            xc, hw, zb = GM.path(Y, sd)
            self.dp[ii] = (np.abs(X) - xc)/np.sqrt(1 + GM.slope(Y, sd)**2)
        lens = C['lens'] & ~temple
        self.occ = solid
        o = np.nonzero(solid)
        self.Xo, self.Yo, self.Zo = self.xs[o[0]], self.ys[o[1]], self.zs[o[2]]
        self.kind = np.zeros(sh, np.int8)              # 0 없음 1 껍데기 2 공기 3 렌즈
        self.kind[solid] = 1; self.kind[lens] = 3; self.kind[cav & solid] = 2
        Yb = self.ys[None, :, None]
        wall = solid & (self.kind == 1) & temple & ~cav & (Yb > 9.0) & (Yb < 177.0)
        air = self.kind == 2
        nb = np.zeros(sh, bool)                               # 속 빈 칸(공기·부품 자리)과 맞닿은 벽 = 시트가 붙는 안쪽 면 (격자 크기와 무관하게 한 겹)
        for ax in range(3):
            nb |= np.roll(air, 1, ax) | np.roll(air, -1, ax)
        self.wall = wall & nb
        self.idx = -np.ones(sh, np.int32); self.idx[solid] = np.arange(solid.sum()); self.n = int(solid.sum())
        self._faces()
        self.wcell = self.idx[self.wall]                     # 설계 칸 (하우징 벽)
        self._wall_links()

    # 칸 좌표 (occ 순서) — 예전 X/Y/Z 배열 대신
    @property
    def X(self):
        return _Full(self, self.Xo)
    @property
    def Y(self):
        return _Full(self, self.Yo)
    @property
    def Z(self):
        return _Full(self, self.Zo)

    def _faces(self):
        occ, h = self.occ, self.h*1e-3
        L = []; ga = np.zeros(self.n); gs = np.zeros(self.n); near_any = np.zeros(self.n, bool)
        for ax in range(3):
            a = [slice(None)]*3; b = [slice(None)]*3; a[ax] = slice(0, -1); b[ax] = slice(1, None)
            A, B = occ[tuple(a)], occ[tuple(b)]
            both = A & B
            L.append(np.stack([self.idx[tuple(a)][both], self.idx[tuple(b)][both], np.full(both.sum(), ax)], 1))
            for m_, o_, nb in ((A & ~B, tuple(a), tuple(b)), (B & ~A, tuple(b), tuple(a))):
                i = self.idx[o_][m_]
                gap = self.headgap[nb][m_]
                hh = np.where(gap < GAP_FAR, np.minimum(H_HEAD, 26.0/np.maximum(gap, 0.05) + 5.0), 0.0)
                np.add.at(ga, i, np.where(gap < GAP_FAR, 0.0, H_CONV)*h*h)
                np.add.at(gs, i, hh*h*h)
                near_any[i[gap < GAP_FAR]] = True
        self.links = np.concatenate(L)
        self.g_amb, self.g_skin = ga, gs
        self.contact_cells = np.where(near_any)[0]          # 머리를 마주 보는 면 칸 (간격 6 mm 안)
        self.outer_cells = np.where((ga > 0) & ~near_any)[0]  # 바깥(손 · 공기)에 드러난 면 칸

    def _wall_links(self):
        isw = np.zeros(self.n, bool); isw[self.wcell] = True
        a, b = self.links[:, 0], self.links[:, 1]
        self.wl = np.where(isw[a] & isw[b])[0]               # 벽-벽 연결 (시트가 깔리는 면 방향)
        pos = -np.ones(self.n, int); pos[self.wcell] = np.arange(len(self.wcell))
        self.wl_a, self.wl_b = pos[a[self.wl]], pos[b[self.wl]]

    def materials(self, lay=None, parts=None):
        """칸별 열전도율 · 발열 (W). lay = {부품: y 중심}."""
        parts = parts or PT.placed(lay or {}, swap=self.swap)
        k = np.zeros(self.n); kind = self.kind[self.occ]
        k[kind == 1] = K_SHELL; k[kind == 2] = K_AIR; k[kind == 3] = K_LENS
        q = np.zeros(self.n)
        Xo, Yo, Zo, dpo = self.Xo, self.Yo, self.Zo, self.dp[self.occ]; so = np.sign(Xo).astype(int)
        air = kind == 2
        owner = np.full(self.n, '', object)
        for nme, p in parts.items():
            a, b = PT.lat_range(p, Yo)
            m = air & (so == p['side']) & (Yo >= p['y'][0]) & (Yo < p['y'][1]) & (Zo >= p['z'][0]) & (Zo < p['z'][1]) & (dpo >= a - 1e-6) & (dpo < b + self.h*0.5)
            m &= owner == ''                                  # 먼저 놓인 부품 칸을 덮어쓰지 않음 (발열이 다른 부품 안에 남는 오류 방지)
            if not m.any():
                m = air & (so == p['side']) & (np.abs(Yo - np.mean(p['y'])) < self.h) & (np.abs(Zo - np.mean(p['z'])) < self.h) & (np.abs(dpo - (a + b)/2) < self.h)
            k[m] = p['k']; owner[m] = nme
            if p['W'] > 0:
                q[m] += p['W']/m.sum()
        for nme, p in PT.FRONT_PARTS.items():
            m = (np.abs(Xo - p['c'][0]) < p['half'][0]) & (np.abs(Yo - p['c'][1]) < p['half'][1]) & (np.abs(Zo - p['c'][2]) < p['half'][2])
            if p['W'] > 0 and m.any():
                q[m] += p['W']/m.sum()
            k[m] = p.get('k', 15.0); owner[m] = nme
        return k, q, owner

    def assemble(self, k, gw=None, own=None):
        """gw: 벽-벽 연결마다 더할 시트 전도 (W/K). own: 칸별 부품 이름 (다른 부품끼리 맞닿는 면에 공기층)."""
        h = self.h*1e-3
        a, b = self.links[:, 0], self.links[:, 1]
        g = 2*k[a]*k[b]/(k[a] + k[b] + 1e-30)*h
        if own is not None:
            oa, ob = own[a], own[b]
            m = (oa != ob) & (oa != '') & (ob != '') & ~(((oa == 'cpu') & (ob == 'board')) | ((oa == 'board') & (ob == 'cpu')))
            g = np.where(m, 1/(1/np.maximum(g, 1e-30) + R_PART/(h*h)), g)
        if gw is not None:
            g = g.copy(); g[self.wl] += gw
        diag = np.zeros(self.n)
        np.add.at(diag, a, g); np.add.at(diag, b, g)
        diag += self.g_amb + self.g_skin
        K = sp.coo_matrix((np.r_[-g, -g, diag], (np.r_[a, b, np.arange(self.n)], np.r_[b, a, np.arange(self.n)])), shape=(self.n, self.n)).tocsr()
        return K

    def rhs(self, q):
        h = self.h*1e-3
        return q + self.g_skin*(T_SKIN - T_AMB)

    def sheet_g(self, rho, t, p=3.0):
        """rho: 벽 칸 밀도 (0..1), t: 시트 두께 mm → 벽-벽 연결 전도 (W/K)."""
        r = rho**p
        return K_CU*t*1e-3*0.5*(r[self.wl_a] + r[self.wl_b])

    def cu_mass(self, rho, t):
        return float(rho.sum()*self.h**2*t*CU_DENS)

    def mass(self, cu_g=0.0):
        """무게 g: 하우징 · 앞 테(플라스틱 1.2 g/cm³, 가정) + 렌즈(유리 2.5, 가정) + 부품 + 구리."""
        kind = self.kind[self.occ]; v = self.h**3*1e-3
        parts = sum(p['g'] for p in PT.PARTS.values()) + sum(p['g'] for p in PT.FRONT_PARTS.values())
        return float((kind == 1).sum()*v*1.2 + (kind == 3).sum()*v*2.5 + parts + cu_g)

    def skin_cells(self):
        return self.contact_cells

"""방열 시트 자유 형상 + 부품 위치 동시 최적화 (adjoint 미분, Adam). 정밀 판정은 이진화한 시트로 다시 계산.
목적: 머리를 마주 보는 표면 최고 온도(p-norm) 최소, 제약: 배터리(60) ≤ 45 °C (가정), 구리 질량 = 특허 구조와 같게."""
import numpy as np, scipy.sparse as sp
from pypardiso import factorized
from . import model as MD, parts as PT

P_NORM, P_SIMP = 16.0, 3.0
W_ALL = 0.5                   # 목표 = 머리 쪽 면 최고 + W_ALL × 기기 전체 최고 (가정, 사양 표에서 수정)
T_BATT = 45.0
T_SIDE = None                   # 바깥 옆면(손에 닿는 다리 겉면) 최고 온도 한도 °C
CU_G = 0.40                   # 시트 구리 질량 (가정) — 특허 구조와 최적 구조 모두 같게
BAL = dict(nose=None, eard=None)   # 착용 균형 상한 (study 가 특허 값으로)
def bal_ok(M, lay):
    if BAL['nose'] is None and BAL['eard'] is None: return True
    from . import balance as BL
    W, c = BL.com(M, lay); L = BL.loads(W, c)
    return (BAL['nose'] is None or 100*L['nose']/W <= BAL['nose'] + 1e-6) and (BAL['eard'] is None or abs(L['ear_l'] - L['ear_r']) <= BAL['eard'] + 1e-6)

MOVE = dict(board=(34.0, 56.0), cell60=(30.0, 60.0), board64=(20.0, 71.0))   # 앞 하우징 안에서 옮길 수 있는 범위 (y 중심) — 특허 형상 기준

def move_ranges():
    """현재 형상에서 기판(길이 48) · 배터리 60(길이 40) 중심이 갈 수 있는 범위: 앞 = y 10, 뒤 = 하우징 끝 + 8."""
    from . import geom as GM
    end = GM.Y_E                                     # 부품은 하우징 전체 높이 구간 안에 (특허: 기판 24–72, 배터리 20–60)
    er = GM.Y_E_R                                    # 오른쪽: 기판 64 (길이 16) — 특허 63–79 (하우징 끝 쪽)
    return dict(board=(34.0, max(34.0, end - 24.0)), cell60=(30.0, max(30.0, end - 20.0)), board64=(20.0, max(20.0, er - 1.0)))

def pnorm(T, p):
    m = T.max(); w = np.exp(p*np.log(np.maximum(T, 1e-9)/m))
    s = w.sum(); val = m*s**(1/p)/len(T)**(1/p)
    return val, (val/s)*w/np.maximum(T, 1e-9)   # 값, dval/dT

class Problem:
    def __init__(self, M):
        self.M = M
        Yw = M.Yo[M.wcell]; Xw = M.Xo[M.wcell]; Zw = M.Zo[M.wcell]
        self.Yw, self.Xw, self.Zw = Yw, Xw, Zw
        # 밀도 필터 (반지름 1.6 mm)
        from scipy.spatial import cKDTree
        P = np.stack([Xw, Yw, Zw], 1); tr = cKDTree(P)
        pairs = tr.query_pairs(1.6*M.h, output_type='ndarray')
        n = len(P); r = 1.6*M.h
        d = np.linalg.norm(P[pairs[:, 0]] - P[pairs[:, 1]], axis=1); w = r - d
        W = sp.coo_matrix((np.r_[np.full(n, r), w, w], (np.r_[np.arange(n), pairs[:, 0], pairs[:, 1]], np.r_[np.arange(n), pairs[:, 1], pairs[:, 0]])), shape=(n, n)).tocsr()
        self.W = sp.diags(1/np.asarray(W.sum(1)).ravel()) @ W
        # 벽 칸의 위치 정보: 머리 쪽 / 바깥 / 위·아래 (화면 설명용)
        self.dpw = M.dp[M.occ][M.wcell]
        R = move_ranges()
        self.lay = {n: float(np.clip(np.mean(PT.PARTS[n]['y']), *R[n])) for n in MOVE}
        self.cache = {}

    def mats(self, lay):
        key = tuple(round(lay[n], 2) for n in sorted(lay))
        if key not in self.cache:
            if len(self.cache) > 6: self.cache.clear()
            self.cache[key] = self.M.materials(lay)
        return self.cache[key]

    def solve(self, lay, rho, t, adj=True):
        M = self.M
        k, q, own = self.mats(lay)
        K = M.assemble(k, M.sheet_g(rho, t, P_SIMP), own)
        f = factorized(K)
        T = MD.T_AMB + f(M.rhs(q))
        sk = M.contact_cells; bt = np.where(own == 'cell60')[0]; al = np.arange(M.n)
        Js, dJs = pnorm(T[sk], P_NORM)
        Jb, dJb = pnorm(T[bt], P_NORM)
        Ja, dJa = pnorm(T, P_NORM)
        tem = sk[np.abs(M.Xo[sk]) > 40]
        so_ = getattr(M, '_side_out', None)
        if so_ is None:                                     # 바깥 옆면: 머리 반대쪽(dp > 1.5)으로 드러난 다리 겉면 칸 — 손에 닿는 면
            oc = M.outer_cells; so_ = oc[(M.dp[M.occ][oc] > 1.5) & (np.abs(M.Xo[oc]) > 50)]; M._side_out = so_
        Jo, dJo = pnorm(T[so_], P_NORM)
        out = dict(T=T, skin=float(T[sk].max()), skin_p=Js, batt=float(T[bt].max()), batt_p=Jb, cpu=float(T[own == 'cpu'].max()), own=own,
                   tmax=float(T.max()), tmax_p=Ja, skin_temple=float(T[tem].max()), outer=float(T[M.outer_cells].max()),
                   board=float(T[own == 'board'].max()), proj=float(T[own == 'proj'].max()), J=float(Js + W_ALL*Ja),
                   side_out=float(T[so_].max()), side_out_p=Jo)
        if adj:
            out.update(f=f, dJs=(sk, dJs), dJb=(bt, dJb), dJa=(al, dJa), dJo=(so_, dJo))
        return out

    def grad_sheet(self, S, rho, t, wts):
        """wts: [(가중치, (칸, dJ/dT))] → d/dρ, d/dt."""
        M = self.M; T = S['T']
        rhs = np.zeros(M.n)
        for c, (cells, d) in wts:
            rhs[cells] += c*d
        lam = S['f'](rhs)
        a, b = M.links[M.wl, 0], M.links[M.wl, 1]
        dg = -(lam[a] - lam[b])*(T[a] - T[b])                  # dJ/dg (벽-벽 연결마다)
        base = MD.K_CU*t*1e-3*0.5
        drho = np.zeros(len(rho))
        r1 = P_SIMP*rho**(P_SIMP - 1)
        np.add.at(drho, M.wl_a, dg*base*r1[M.wl_a]); np.add.at(drho, M.wl_b, dg*base*r1[M.wl_b])
        g = M.sheet_g(rho, t, P_SIMP)
        dt = float((dg*g).sum()/max(t, 1e-9))
        return drho, dt

def heav(x, beta, eta=0.5):
    a = np.tanh(beta*eta); b = np.tanh(beta*(x - eta)); c = np.tanh(beta*(1 - eta))
    return (a + b)/(a + c), beta*(1 - b**2)/(a + c)

def patent_sheet(pb, y0, y1, side=-1, faces=('in', 'out')):
    """특허 310: 왼쪽 앞 하우징 머리 쪽 벽(312) + 배터리 바깥 벽(318), 직사각형 (위아래 전체 높이)."""
    m = (np.sign(pb.Xw) == side) & (pb.Yw >= y0) & (pb.Yw <= y1)
    sel = np.zeros(len(m), bool)
    if 'in' in faces: sel |= m & (pb.dpw < 0)
    if 'out' in faces: sel |= m & (pb.dpw > 0)
    return sel.astype(float)

def t_for_mass(M, rho):
    return CU_G/max(rho.sum()*M.h**2*MD.CU_DENS, 1e-12)

T_MIN, T_MAX = 0.012, 0.10          # 시트 두께 범위 mm (가정: 구리 박 12 µm ~ 0.1 mm)

def run(M, iters=60, on_frame=None, lay0=None, x0=None, log=print, move_every=4, beta0=1.0, lr=0.05):
    """구리 질량은 늘 CU_G: 두께 t = CU_G / (덮인 면적 × 밀도) — 넓게 깔면 얇아지고 좁게 깔면 두꺼워진다."""
    pb = Problem(M)
    lay = dict(lay0 or pb.lay)
    n = len(M.wcell)
    x = np.full(n, 0.3) if x0 is None else x0.copy()
    beta = beta0
    m1 = np.zeros(n); v1 = np.zeros(n)
    lam_b, mu_b = 0.0, 2.0
    lam_s, mu_s = 0.0, 2.0          # 바깥 옆면 한도 (T_SIDE, 최고값 기준)
    A_lo, A_hi = CU_G/(T_MAX*M.h**2*MD.CU_DENS), CU_G/(T_MIN*M.h**2*MD.CU_DENS)
    hist = []
    for it in range(iters + 1):
        if it and it % 12 == 0 and beta < 32: beta *= 2
        rt = pb.W @ x; rho, drh = heav(rt, beta)
        A = rho.sum(); t = float(np.clip(CU_G/(A*M.h**2*MD.CU_DENS), T_MIN, T_MAX))
        S = pb.solve(lay, rho, t)
        mass = M.cu_mass(rho, t)
        cb = S['batt_p'] - T_BATT
        cs = (S['side_out'] - T_SIDE) if T_SIDE is not None else -1.0
        rec = dict(it=it, iters=iters, skin=round(S['skin'], 2), batt=round(S['batt'], 2), side_out=round(S['side_out'], 2), cpu=round(S['cpu'], 2), tmax=round(S['tmax'], 2), mass=round(mass, 3), t_um=round(t*1e3, 1),
                   area=round(float(A)*M.h**2), lay={k_: round(v_, 1) for k_, v_ in lay.items()}, beta=beta)
        hist.append(rec)
        if on_frame: on_frame(rec, rho, S)
        if log and (it % 5 == 0 or it == iters): log(rec)
        if it == iters: break
        wb = max(0.0, lam_b + mu_b*cb); ws = max(0.0, lam_s + mu_s*cs) if T_SIDE is not None else 0.0
        drho, dt = pb.grad_sheet(S, rho, t, [(1.0, S['dJs']), (W_ALL, S['dJa']), (wb, S['dJb']), (ws, S['dJo'])])
        if A_lo < A < A_hi:
            drho = drho + dt*(-t/A)                              # 두께가 면적에 따라 바뀜
        drho = drho + 0.02*(np.maximum(0, A_lo - A) - np.maximum(0, A - A_hi))*(-1)/A_lo  # 두께 한계 밖으로 못 가게
        gx = pb.W.T @ (drho*drh)
        m1 = 0.9*m1 + 0.1*gx; v1 = 0.999*v1 + 0.001*gx**2
        x = np.clip(x - lr*(m1/(1 - 0.9**(it + 1)))/(np.sqrt(v1/(1 - 0.999**(it + 1))) + 1e-12), 0, 1)
        lam_b = max(0.0, lam_b + mu_b*cb*0.5)
        if T_SIDE is not None: lam_s = max(0.0, lam_s + mu_s*cs*0.5)
        if move_every and it % move_every == move_every - 1:
            J0 = S['skin_p'] + W_ALL*S['tmax_p'] + wb*S['batt_p'] + ws*S['side_out']
            for nme, (lo, hi) in move_ranges().items():
                y = lay[nme]; d = {}
                for s_ in (-2.0, 2.0):
                    L2 = dict(lay); L2[nme] = float(np.clip(y + s_, lo, hi))
                    if L2[nme] == y: continue
                    if not PT.part_ok(PT.placed(L2, swap=M.swap), nme): continue     # 부품끼리 틈 ≥ 0.3 mm · 하우징 안 (제조 가능)
                    if not bal_ok(M, L2): continue                                  # 착용 균형 (코받침 비율 · 귀 좌우 차이) ≤ 특허
                    S2 = pb.solve(L2, rho, t, adj=False)
                    d[s_] = S2['skin_p'] + W_ALL*S2['tmax_p'] + wb*S2['batt_p'] + ws*S2['side_out']
                if d:
                    best = min(d, key=d.get)
                    if d[best] < J0 - 1e-3:
                        lay[nme] = float(np.clip(y + best, lo, hi))
    return dict(x=x, rho=rho, t=t, lay=lay, hist=hist, pb=pb, S=S)

def transfer(Mc, rho_c, Mf):
    """거친 격자 시트 밀도 → 고운 격자 벽 칸 (가장 가까운 칸), 0/1 로 이진화."""
    from scipy.spatial import cKDTree
    Pc = np.stack([Mc.Xo[Mc.wcell], Mc.Yo[Mc.wcell], Mc.Zo[Mc.wcell]], 1)
    Pf = np.stack([Mf.Xo[Mf.wcell], Mf.Yo[Mf.wcell], Mf.Zo[Mf.wcell]], 1)
    _, j = cKDTree(Pc).query(Pf)
    return (rho_c[j] > 0.5).astype(float)

def verify(Mf, lay, rho_f):
    """정밀 판정: 고운 격자 · 이진 시트 · 같은 구리 질량."""
    pb = Problem.__new__(Problem); pb.M = Mf; pb.cache = {}
    t = t_for_mass(Mf, rho_f) if rho_f.sum() > 0 else 0.05
    S = pb.solve(lay, rho_f, t, adj=False)
    return dict(skin=round(S['skin'], 2), batt=round(S['batt'], 2), cpu=round(S['cpu'], 2), tmax=round(S['tmax'], 2), skin_temple=round(S['skin_temple'], 2),
                outer=round(S['outer'], 2), side_out=round(S['side_out'], 2), board=round(S['board'], 2), proj=round(S['proj'], 2), J=round(S['J'], 2),
                t_um=round(t*1e3, 1), mass=round(Mf.cu_mass(rho_f, t), 3)), S

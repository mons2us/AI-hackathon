"""물리 AI: 형상(하우징 5 값) + 부품 배치(기판 · 배터리 60 위치, 자리 바꿈) → 머리 쪽 면 · 배터리 온도 · 무게 예측.
학습 데이터 = 3D 열계산(model.py) 결과. 시트는 특허 방식(하우징 머리 쪽 + 바깥 벽 직사각형, 구리 질량 같게)으로 고정해 계산 —
시트 모양은 다음 단계(adjoint)가 형상마다 따로 최적화한다. 신경망 앙상블(5 개): 평균 = 예측, 흩어짐 = 불확실성."""
import os, json, time, numpy as np
from . import geom as GM, model as MD, opt as OP, parts as PT

SHP = ['len', 'h', 'w', 'gap', 'pod', 'len_r', 'h_r', 'w_r', 'gap_r', 'pod_r']   # 왼쪽 다리 5 + 오른쪽 다리 5 (따로)
POS = ['board', 'cell60', 'board64']                                             # 기판 62 · 배터리 60 (왼쪽), 기판 64 (오른쪽)
FEAT = SHP + POS + ['swap']
NS, NP = len(SHP), len(POS)
def _rng(k): return GM.SHAPE_RANGE[k.replace('_r', '')]
OUT = ['skin', 'batt', 'mass', 'tmax', 'side', 'nose', 'eard']   # + 코받침 비율 (%) · 귀 좌우 하중 차이 (g)
BAL = dict(nose=None, eard=None)   # 착용 균형 상한 (study 가 특허 값으로 채움, None = 제약 없음)
def _bal_ok(P, U, s=1.0):
    ok = np.ones(len(P), bool)
    if BAL['nose'] is not None: ok &= P[:, 5] + s*U[:, 5] <= BAL['nose']
    if BAL['eard'] is not None: ok &= P[:, 6] + s*U[:, 6] <= BAL['eard']
    return ok
def _bal_ok_y(y):
    return (BAL['nose'] is None or y.get('nose', 0) <= BAL['nose']) and (BAL['eard'] is None or y.get('eard', 0) <= BAL['eard'])          # + 바깥 옆면 최고                 # 머리 쪽 면 최고 · 배터리 60 · 무게 · 기기 전체 최고
FEAT_KO = dict(len='앞 하우징 길이', h='하우징 높이', w='하우징 너비', gap='앞쪽 머리 간격', pod='뒤 배터리 칸 높이',
               board='기판 62 위치', cell60='배터리 60 위치', board64='기판 64 위치 (오른쪽)', swap='기판 ↔ 배터리 자리',
               len_r='오른쪽 앞 하우징 길이', h_r='오른쪽 하우징 높이', w_r='오른쪽 하우징 너비', gap_r='오른쪽 앞쪽 머리 간격', pod_r='오른쪽 뒤 배터리 칸 높이')

def sheet_std(M):
    """특허 방식 시트: 왼쪽 앞 하우징 머리 쪽 + 바깥 벽, y 12 ~ 하우징 끝."""
    Yw = M.Yo[M.wcell]; Xw = M.Xo[M.wcell]
    r = ((Xw < 0) & (Yw >= 12) & (Yw <= min(78.0, GM.Y_E + 6)) & (np.abs(M.dp[M.occ][M.wcell]) > 1.5)).astype(float)
    return r

def evaluate(x, h=1.0):
    """x: dict(FEAT) — 위치 두 개는 0..1 (현재 형상에서 갈 수 있는 범위의 비율). 실제 계산."""
    sh = {k: x[k] for k in SHP if k in x}
    GM.set_shape(sh)
    lay = place(x)
    if lay is None: return dict(error='부품 간섭 — 제조 불가 형상 (틈 0.3 mm · 하우징 안에 둘 자리 없음)', infeasible=True)
    M = MD.Model(h, swap=bool(round(x['swap'])))
    k, q, own = M.materials(lay)
    r = sheet_std(M); t = OP.CU_G/(r.sum()*M.h**2*MD.CU_DENS)
    K = M.assemble(k, M.sheet_g(r, t, OP.P_SIMP), own)
    from pypardiso import spsolve
    T = MD.T_AMB + spsolve(K, M.rhs(q))
    pen = int((M.headgap[M.occ] < -0.3).sum())
    oc = M.outer_cells; so = oc[(M.dp[M.occ][oc] > 1.5) & (np.abs(M.Xo[oc]) > 50)]   # 바깥 옆면 (손에 닿는 다리 겉면)
    return dict(skin=float(T[M.contact_cells].max()), batt=float(T[own == 'cell60'].max()), cpu=float(T[own == 'cpu'].max()),
                tmax=float(T.max()), outer=float(T[M.outer_cells].max()), side=float(T[so].max()), mass=M.mass(OP.CU_G), lay=lay, pen=pen,
                **_bal(M, lay))

def _bal(M, lay):
    from . import balance as BL
    W, c = BL.com(M, lay); L = BL.loads(W, c)
    return dict(nose=float(100*L['nose']/W), eard=float(abs(L['ear_l'] - L['ear_r'])))

def place(x):
    """현재 형상(set_shape 된 상태)에서 위치 비율 0..1 → 제조 가능한 y 중심 (부품끼리 틈 ≥ 0.3 mm, 하우징 안).
    비율은 '갈 수 있는 자리들' 위에서 매김 → 어떤 x 든 간섭 없는 배치. 둘 자리가 없으면 None."""
    R = OP.move_ranges(); sw = bool(round(x.get('swap', 0)))
    lay = {n: float(np.mean(PT.PARTS[n]['y'])) for n in POS}
    for n in POS:
        C = PT.feasible_centers(lay, n, *R[n], swap=sw)
        if not len(C): return None
        lay[n] = float(C[int(round(float(x.get(n, 0.5))*(len(C) - 1)))])
    return lay

def feasible(x):
    sh = {k: x[k] for k in SHP if k in x}; GM.set_shape(sh)
    return place(x) is not None

def lhs(n, rng):
    """라틴 하이퍼큐브 표본: 형상 5 값 + 위치 2 값 (0..1) + 자리 바꿈 (0/1)."""
    U = np.stack([(rng.permutation(n) + rng.random(n))/n for _ in FEAT], 1)
    X = []
    for u in U:
        d = {k: _rng(k)[0] + u[i]*(_rng(k)[1] - _rng(k)[0]) for i, k in enumerate(SHP)}
        d.update({k: float(u[NS + i]) for i, k in enumerate(POS)}); d['swap'] = float(u[NS + NP] > 0.5)
        X.append(d)
    return X

def _work(x):
    try:
        return x, evaluate(x)
    except Exception as e:                                   # noqa: BLE001
        return x, dict(error=str(e))

def dataset(n, on_sample=None, seed=0, procs=None):
    procs = procs or (1 if os.name == 'nt' else 2)          # 윈도우는 한 프로세스 (fork 없음)
    rng = np.random.default_rng(seed)
    X = lhs(n, rng)
    # 특허 형상 · 특허 배치도 넣어 둠 (기준점)
    X[0] = dict(len=1.0, h=1.0, w=1.0, gap=0.0, pod=1.0, len_r=1.0, h_r=1.0, w_r=1.0, gap_r=0.0, pod_r=1.0, board=1.0, cell60=(40 - 30)/(52 - 30), board64=1.0, swap=0.0)   # 특허 (기판 48 = 범위 끝)
    out = []
    if procs > 1:
        from multiprocessing import get_context
        with get_context('fork').Pool(procs) as pool:
            for i, (x, y) in enumerate(pool.imap(_work, X)):
                out.append(dict(x=x, y=y))
                if on_sample: on_sample(i, x, y)
    else:
        for i, x in enumerate(X):
            x, y = _work(x); out.append(dict(x=x, y=y))
            if on_sample: on_sample(i, x, y)
    GM.set_shape()
    return out

def _xy(data):
    D = [d for d in data if 'error' not in d['y']]
    X = np.array([[d['x'][k] for k in FEAT] for d in D]); Y = np.array([[d['y'][k] for k in OUT] for d in D])
    return X, Y

class Surrogate:
    def __init__(self, data, seed=0, n_models=5):
        from sklearn.neural_network import MLPRegressor
        from sklearn.preprocessing import StandardScaler
        X, Y = _xy(data)
        rng = np.random.default_rng(seed); idx = rng.permutation(len(X)); nt = int(0.8*len(X))
        tr, te = idx[:nt], idx[nt:]
        self.sx = StandardScaler().fit(X[tr]); self.sy = StandardScaler().fit(Y[tr])
        self.models = []
        for m in range(n_models):
            b = rng.choice(tr, len(tr), replace=True)
            net = MLPRegressor(hidden_layer_sizes=(64, 64), activation='tanh', alpha=1e-3, max_iter=4000, learning_rate_init=3e-3,
                               random_state=seed + m, tol=1e-6)
            net.fit(self.sx.transform(X[b]), self.sy.transform(Y[b]))
            self.models.append(net)
        P, _ = self.predict(X[te])
        err = np.abs(P - Y[te])
        self.test = dict(n_train=int(nt), n_test=int(len(te)), mae=err.mean(0).round(3).tolist(), max=err.max(0).round(3).tolist(),
                         r2=[float(1 - ((P[:, j] - Y[te, j])**2).sum()/((Y[te, j] - Y[te, j].mean())**2).sum()) for j in range(Y.shape[1])])
        self.Xte, self.Yte, self.Pte = X[te], Y[te], P

    def predict(self, X):
        Z = np.stack([self.sy.inverse_transform(m.predict(self.sx.transform(X))) for m in self.models])
        return Z.mean(0), Z.std(0)

def search(sur, mass_max, t_batt, n=200000, seed=1, k=4, w_all=0.5, t_side=None):
    """물리 AI 로 많은 후보를 순식간에 평가 → 제약(무게 ≤ 특허, 배터리 ≤ 한도) 안에서 머리 쪽 면이 낮은 순 (불확실성만큼 보수적으로)."""
    rng = np.random.default_rng(seed)
    X = np.empty((n, len(FEAT)))
    for i, kk in enumerate(SHP):
        X[:, i] = rng.uniform(*_rng(kk), n)
    X[:, NS:NS + NP] = rng.random((n, NP)); X[:, NS + NP] = (rng.random(n) > 0.5)
    t = time.time(); P, U = sur.predict(X); dt = time.time() - t
    score = P[:, 0] + U[:, 0] + w_all*(P[:, 3] + U[:, 3])     # 목표 = 머리 쪽 면 + w_all × 기기 전체 최고 (불확실성만큼 보수적으로)
    ok = (P[:, 2] + U[:, 2] <= mass_max) & (P[:, 1] + U[:, 1] <= t_batt) & _bal_ok(P, U)
    if t_side is not None: ok &= P[:, 4] + U[:, 4] <= t_side
    order = np.argsort(np.where(ok, score, 1e9))
    picks = []
    for i in order:
        if not ok[i] or len(picks) >= k: break
        x = dict(zip(FEAT, X[i].tolist())); x['swap'] = float(round(x['swap']))
        if any(np.allclose([x[f] for f in SHP], [p['x'][f] for f in SHP], atol=0.03*1) and p['x']['swap'] == x['swap'] for p in picks):
            continue
        picks.append(dict(x=x, pred=dict(skin=float(P[i, 0]), batt=float(P[i, 1]), mass=float(P[i, 2]), tmax=float(P[i, 3])), unc=dict(skin=float(U[i, 0]))))
    return dict(n=n, seconds=round(dt, 2), n_ok=int(ok.sum()), picks=picks)


# ---------------------------------------------------------------- 물리 AI 미분 (형상 · 배치를 기울기 방향으로 한 걸음씩)
def _net_grad(net, z):
    """sklearn MLP(tanh) 하나: 입력 z (스케일된, (d,)) → 출력 (3,), d출력/dz (3, d)."""
    W, B = net.coefs_, net.intercepts_
    h = [z]
    for i in range(len(W) - 1):
        h.append(np.tanh(h[-1] @ W[i] + B[i]))
    y = h[-1] @ W[-1] + B[-1]
    G = np.zeros((len(y), len(z)))
    for j in range(len(y)):
        g = W[-1][:, j].copy()
        for i in range(len(W) - 2, -1, -1):
            g = (g*(1 - h[i + 1]**2)) @ W[i].T
        G[j] = g
    return y, G

def pred_grad(sur, x):
    """x: 원래 단위 (8,) → 평균 예측 (3,), 표준편차 (3,), d평균/dx (3, 8), d표준편차/dx (3, 8)."""
    sx, sy = sur.sx.scale_, sur.sy.scale_
    z = (x - sur.sx.mean_)/sx
    Ys, Gs = [], []
    for net in sur.models:
        y, G = _net_grad(net, z)
        Ys.append(y*sy + sur.sy.mean_); Gs.append(G*sy[:, None]/sx[None, :])
    Ys, Gs = np.array(Ys), np.array(Gs)
    m, gm = Ys.mean(0), Gs.mean(0)
    s = Ys.std(0) + 1e-9
    gs = ((Ys - m)[:, :, None]*(Gs - gm)).mean(0)/s[:, None]
    return m, s, gm, gs

CONT = FEAT[:NS + NP]                                   # 미분으로 바꾸는 값 (자리 바꿈은 갈래로)

def set_sym(on):
    """on: 좌우 다리 같은 형상 (형상 5 값) — 비대칭 이득 비교용. off: 좌우 따로 (형상 10 값)."""
    global SHP, FEAT, NS, CONT
    SHP = ['len', 'h', 'w', 'gap', 'pod'] + ([] if on else ['len_r', 'h_r', 'w_r', 'gap_r', 'pod_r'])
    FEAT = SHP + POS + ['swap']; NS = len(SHP); CONT = FEAT[:NS + NP]

def descend(sur, x0, mass_max, t_batt, steps=60, lr=0.04, kappa=1.0, check_every=12, on_step=None, real=None, data=None, retrain=None):
    """물리 AI 기울기로 형상 5 값 + 위치 2 값을 한 걸음씩 (Adam, 범위 안). check_every 걸음마다 실제 3D 열계산으로 확인 → 학습 데이터에 더해 다시 학습.
    목적 = 머리 쪽 면 예측 + kappa·불확실성 + 무게 · 배터리 넘으면 벌점."""
    lo = np.array([_rng(k)[0] for k in SHP] + [0.0]*NP); hi = np.array([_rng(k)[1] for k in SHP] + [1.0]*NP)
    u = (np.array([x0[k] for k in CONT]) - lo)/(hi - lo)
    sw = float(x0['swap'])
    m1 = np.zeros(7); v1 = np.zeros(7); hist = []
    for it in range(steps + 1):
        x = np.r_[lo + u*(hi - lo), sw]
        m, s, gm, gs = pred_grad(sur, x)
        pm = max(0.0, m[2] + s[2] - mass_max + 0.05); pb = max(0.0, m[1] + s[1] - (t_batt - 0.5))
        J = m[0] + kappa*s[0] + 20*pm**2 + 2*pb**2
        g = gm[0] + kappa*gs[0] + 40*pm*(gm[2] + gs[2]) + 4*pb*(gm[1] + gs[1])
        gu = g[:7]*(hi - lo)
        rec = dict(it=it, swap=int(sw), x={k: float(v) for k, v in zip(FEAT, x)}, pred=dict(skin=float(m[0]), batt=float(m[1]), mass=float(m[2])), unc=float(s[0]), J=float(J))
        if real is not None and (it % check_every == 0 or it == steps) and it > 0:
            y = real(rec['x']); rec['real'] = dict(skin=y['skin'], batt=y['batt'], mass=y['mass'])
            if data is not None:
                data.append(dict(x=rec['x'], y=y))
                if retrain is not None and it < steps:
                    sur = retrain(data); rec['retrained'] = len(data)
        hist.append(rec)
        if on_step: on_step(rec, sur)
        if it == steps: break
        m1 = 0.9*m1 + 0.1*gu; v1 = 0.999*v1 + 0.001*gu**2
        u = np.clip(u - lr*(m1/(1 - 0.9**(it + 1)))/(np.sqrt(v1/(1 - 0.999**(it + 1))) + 1e-12), 0, 1)
    return hist, sur


# ---------------------------------------------------------------- 능동 학습 + 파레토 (머리 쪽 면 ↔ 기기 전체 최고)
def front(P):
    """P (n, 2) 둘 다 낮을수록 좋음 → 파레토 점 번호 (머리 쪽 오름차순)."""
    o = np.argsort(P[:, 0]); best = np.inf; keep = []
    for i in o:
        if P[i, 1] < best - 1e-9:
            keep.append(i); best = P[i, 1]
    return np.array(keep, int)

def hv(F, ref):
    """2목표 초부피 (F: 파레토 점, 머리 쪽 오름차순)."""
    if len(F) == 0: return 0.0
    F = F[np.argsort(F[:, 0])]; a = np.r_[F[:, 0], ref[0]]
    return float(sum((a[i + 1] - a[i])*max(0.0, ref[1] - F[i, 1]) for i in range(len(F)) if F[i, 0] < ref[0]))

def hvi(C, F, ref):
    """후보 C (m, 2) 각각이 파레토 F 에 더하는 초부피 (벡터)."""
    F = F[np.argsort(F[:, 0])]
    box = np.clip(ref[0] - C[:, 0], 0, None)*np.clip(ref[1] - C[:, 1], 0, None)
    if len(F) == 0: return box
    a = np.maximum(F[None, :, 0], C[:, None, 0]); b = np.maximum(F[None, :, 1], C[:, None, 1])
    a = np.minimum(a, ref[0]); b = np.minimum(b, ref[1])
    an = np.concatenate([a[:, 1:], np.full((len(C), 1), ref[0])], 1)
    inter = ((an - a).clip(0)*(ref[1] - b).clip(0)).sum(1)
    return box - inter

def real_points(data, mass_max, t_batt, t_side=None):
    D = [d for d in data if 'error' not in d['y'] and d['y']['mass'] <= mass_max and d['y']['batt'] <= t_batt and d['y'].get('pen', 0) <= 20
         and (t_side is None or d['y'].get('side', 0) <= t_side) and _bal_ok_y(d['y'])]
    return D, np.array([[d['y']['skin'], d['y']['tmax']] for d in D]) if D else np.zeros((0, 2))

def active_learning(data, mass_max, t_batt, ref, rounds=8, q=4, n=200000, kappa=1.0, seed=3, on_round=None, t_side=None):
    """라운드마다: 물리 AI 학습 → 후보 n 개 예측 → 조건 충족 후보 중 '낙관 예측(평균 - kappa·불확실성)'이 파레토를 가장 넓히는 q 개
    → 실제 3D 열계산 → 학습 데이터에 더함. 이 과정에서 실제 계산으로 확인된 점만 파레토로 인정."""
    rng = np.random.default_rng(seed)
    hist = []
    for r in range(rounds):
        t0 = time.time()
        sur = Surrogate(data, seed=r)
        X = np.empty((n, len(FEAT)))
        for i, kk in enumerate(SHP):
            X[:, i] = rng.uniform(*_rng(kk), n)
        X[:, NS:NS + NP] = rng.random((n, NP)); X[:, NS + NP] = (rng.random(n) > 0.5)
        P, U = sur.predict(X)
        ok = (P[:, 2] + U[:, 2] <= mass_max) & (P[:, 1] + U[:, 1] <= t_batt) & _bal_ok(P, U, -1.0)   # 착용 균형도 낙관 예측 (확인은 실제 계산)
        if t_side is not None: ok &= P[:, 4] - U[:, 4] <= t_side          # 바깥 옆면: 낙관 예측으로 (확인은 실제 계산)
        L = np.stack([P[:, 0] - kappa*U[:, 0], P[:, 3] - kappa*U[:, 3]], 1)
        idx = np.where(ok)[0]
        _, Freal = real_points(data, mass_max, t_batt, t_side)
        F = Freal[front(Freal)] if len(Freal) else Freal
        hv0 = hv(F, ref)
        cand = idx[np.argsort(L[idx, 0] + L[idx, 1])[:20000]]           # 계산 줄이려 먼저 2만 개로
        picks = []; Ff = F.copy()
        while len(picks) < q and len(cand):
            g = hvi(L[cand], Ff, ref)
            j = int(np.argmax(g))
            if g[j] <= 1e-9:
                j = int(np.argmin(L[cand, 0] + L[cand, 1]))         # 더 넓힐 게 없으면 합이 가장 낮은 것 (탐색 지속)
            i = cand[j]
            xi = dict(zip(FEAT, X[i].tolist())); xi['swap'] = float(round(xi['swap']))
            if not feasible(xi):                                   # 부품 간섭 형상은 고르지 않음 (제조 가능한 것만 실제 계산)
                cand = np.delete(cand, j); continue
            picks.append(i)
            Ff = np.vstack([Ff, L[i]]); Ff = Ff[front(Ff)]
            cand = np.delete(cand, j)
        t_ai = time.time() - t0
        rec = dict(round=r + 1, n_data=len(data), hv=round(hv0, 3), test=sur.test, ai_s=round(t_ai, 1), picks=[])
        for i in picks:
            x = dict(zip(FEAT, X[i].tolist())); x['swap'] = float(round(x['swap']))
            y = evaluate(x); data.append(dict(x=x, y=y, al=r + 1))
            rec['picks'].append(dict(x={k: round(v, 3) for k, v in x.items()}, pred=dict(skin=round(float(P[i, 0]), 2), tmax=round(float(P[i, 3]), 2)),
                                     real=dict(skin=round(y['skin'], 2), tmax=round(y['tmax'], 2), batt=round(y['batt'], 2), mass=round(y['mass'], 2), side=round(y['side'], 2)),
                                     ok=bool(y['mass'] <= mass_max and y['batt'] <= t_batt and (t_side is None or y['side'] <= t_side) and _bal_ok_y(y))))
        _, Freal = real_points(data, mass_max, t_batt, t_side)
        rec['hv_after'] = round(hv(Freal[front(Freal)], ref), 3)
        hist.append(rec)
        if on_round: on_round(rec)
    GM.set_shape()
    D, Pr = real_points(data, mass_max, t_batt, t_side)
    fi = front(Pr)
    return [D[i] for i in fi], hist

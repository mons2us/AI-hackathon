"""물리 AI: 형상(하우징 5 값) + 부품 배치(기판 · 배터리 60 위치, 자리 바꿈) → 머리 쪽 면 · 배터리 온도 · 무게 예측.
학습 데이터 = 3D 열계산(model.py) 결과. 시트는 특허 방식(하우징 머리 쪽 + 바깥 벽 직사각형, 구리 질량 같게)으로 고정해 계산 —
시트 모양은 다음 단계(adjoint)가 형상마다 따로 최적화한다. 신경망 앙상블(5 개): 평균 = 예측, 흩어짐 = 불확실성."""
import os, json, time, numpy as np
from . import geom as GM, model as MD, opt as OP, parts as PT

FEAT = ['len', 'h', 'w', 'gap', 'pod', 'board', 'cell60', 'swap']
FEAT_KO = dict(len='앞 하우징 길이', h='하우징 높이', w='하우징 너비', gap='앞쪽 머리 간격', pod='뒤 배터리 칸 높이',
               board='기판 62 위치', cell60='배터리 60 위치', swap='기판 ↔ 배터리 자리')

def sheet_std(M):
    """특허 방식 시트: 왼쪽 앞 하우징 머리 쪽 + 바깥 벽, y 12 ~ 하우징 끝."""
    Yw = M.Yo[M.wcell]; Xw = M.Xo[M.wcell]
    r = ((Xw < 0) & (Yw >= 12) & (Yw <= min(78.0, GM.Y_E + 6)) & (np.abs(M.dp[M.occ][M.wcell]) > 1.5)).astype(float)
    return r

def evaluate(x, h=1.0):
    """x: dict(FEAT) — 위치 두 개는 0..1 (현재 형상에서 갈 수 있는 범위의 비율). 실제 계산."""
    sh = {k: x[k] for k in ('len', 'h', 'w', 'gap', 'pod')}
    GM.set_shape(sh)
    M = MD.Model(h, swap=bool(round(x['swap'])))
    R = OP.move_ranges()
    lay = {n: R[n][0] + x[n]*(R[n][1] - R[n][0]) for n in ('board', 'cell60')}
    k, q, own = M.materials(lay)
    r = sheet_std(M); t = OP.CU_G/(r.sum()*M.h**2*MD.CU_DENS)
    K = M.assemble(k, M.sheet_g(r, t, OP.P_SIMP), own)
    from pypardiso import spsolve
    T = MD.T_AMB + spsolve(K, M.rhs(q))
    pen = int((M.headgap[M.occ] < -0.3).sum())
    return dict(skin=float(T[M.contact_cells].max()), batt=float(T[own == 'cell60'].max()), cpu=float(T[own == 'cpu'].max()),
                mass=M.mass(OP.CU_G), lay=lay, pen=pen)

def lhs(n, rng):
    """라틴 하이퍼큐브 표본: 형상 5 값 + 위치 2 값 (0..1) + 자리 바꿈 (0/1)."""
    U = np.stack([(rng.permutation(n) + rng.random(n))/n for _ in FEAT], 1)
    X = []
    for u in U:
        d = {k: GM.SHAPE_RANGE[k][0] + u[i]*(GM.SHAPE_RANGE[k][1] - GM.SHAPE_RANGE[k][0]) for i, k in enumerate(FEAT[:5])}
        d.update(board=float(u[5]), cell60=float(u[6]), swap=float(u[7] > 0.5))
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
    X[0] = dict(len=1.0, h=1.0, w=1.0, gap=0.0, pod=1.0, board=(48 - 34)/(56 - 34), cell60=(40 - 30)/(60 - 30), swap=0.0)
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
    X = np.array([[d['x'][k] for k in FEAT] for d in D]); Y = np.array([[d['y']['skin'], d['y']['batt'], d['y']['mass']] for d in D])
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
                         r2=[float(1 - ((P[:, j] - Y[te, j])**2).sum()/((Y[te, j] - Y[te, j].mean())**2).sum()) for j in range(3)])
        self.Xte, self.Yte, self.Pte = X[te], Y[te], P

    def predict(self, X):
        Z = np.stack([self.sy.inverse_transform(m.predict(self.sx.transform(X))) for m in self.models])
        return Z.mean(0), Z.std(0)

def search(sur, mass_max, t_batt, n=200000, seed=1, k=4):
    """물리 AI 로 많은 후보를 순식간에 평가 → 제약(무게 ≤ 특허, 배터리 ≤ 한도) 안에서 머리 쪽 면이 낮은 순 (불확실성만큼 보수적으로)."""
    rng = np.random.default_rng(seed)
    X = np.empty((n, len(FEAT)))
    for i, kk in enumerate(FEAT[:5]):
        X[:, i] = rng.uniform(*GM.SHAPE_RANGE[kk], n)
    X[:, 5:7] = rng.random((n, 2)); X[:, 7] = (rng.random(n) > 0.5)
    t = time.time(); P, U = sur.predict(X); dt = time.time() - t
    score = P[:, 0] + U[:, 0]
    ok = (P[:, 2] + U[:, 2] <= mass_max) & (P[:, 1] + U[:, 1] <= t_batt)
    order = np.argsort(np.where(ok, score, 1e9))
    picks = []
    for i in order:
        if not ok[i] or len(picks) >= k: break
        x = dict(zip(FEAT, X[i].tolist())); x['swap'] = float(round(x['swap']))
        if any(np.allclose([x[f] for f in FEAT[:5]], [p['x'][f] for f in FEAT[:5]], atol=0.03*1) and p['x']['swap'] == x['swap'] for p in picks):
            continue
        picks.append(dict(x=x, pred=dict(skin=float(P[i, 0]), batt=float(P[i, 1]), mass=float(P[i, 2])), unc=dict(skin=float(U[i, 0]))))
    return dict(n=n, seconds=round(dt, 2), n_ok=int(ok.sum()), picks=picks)

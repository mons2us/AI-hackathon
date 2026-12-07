"""무게 배분 (정역학 계산, 착용감 측정 아님): 무게 중심과 코받침 · 양쪽 귀가 받는 무게.
받침 3 곳 (가정): 코받침 가운데 (x 0, y 9.5 mm — 코받침 패드 중심), 양쪽 귀 윗부분 (x ±72, y 116 mm — 마네킹 귀 맨 위).
정역학: 세로(z) 힘 평형 + x · y 축 모멘트 평형 → 코 · 왼쪽 귀 · 오른쪽 귀 하중 (g).
무게: 하우징 · 앞 테 플라스틱 1.2 g/cm³ · 렌즈 2.5 g/cm³ (가정, model.mass 와 같음) + 부품 무게 (parts.py) + 구리 시트."""
import numpy as np
from . import model as MD, parts as PT

Y_NOSE, X_EAR, Y_EAR = 9.5, 72.0, 116.0

def com(M, lay, rho=None, t=0.0):
    k, q, own = M.materials(lay)
    kind = M.kind[M.occ]; v = M.h**3*1e-3
    m = np.where(kind == 1, 1.2*v, np.where(kind == 3, 2.5*v, 0.0))
    for n, p in PT.PARTS.items():
        c = own == n
        if c.any(): m[c] = p["g"]/c.sum()
    P = np.stack([M.Xo, M.Yo, M.Zo], 1); W = m.sum(); S = (m[:, None]*P).sum(0)
    for n, p in PT.FRONT_PARTS.items():
        W += p['g']; S += p['g']*np.array(p['c'])
    if rho is not None and t > 0:
        mc = rho*M.h**2*t*MD.CU_DENS; Pw = P[M.wcell]
        W += mc.sum(); S += (mc[:, None]*Pw).sum(0)
    return W, S/W

def loads(W, c):
    """코 · 왼쪽 귀 · 오른쪽 귀 받는 무게 (g)."""
    ears = W*(c[1] - Y_NOSE)/(Y_EAR - Y_NOSE); nose = W - ears
    d = W*c[0]/X_EAR                       # 오른쪽 − 왼쪽 (x 오른쪽 +)
    return dict(mass=round(float(W), 1), com=[round(float(x), 1) for x in c], nose=round(float(nose), 1),
                ear_l=round(float((ears - d)/2), 1), ear_r=round(float((ears + d)/2), 1), nose_pct=round(float(100*nose/W), 1))

"""부품 배치 + 자유 형상 방열 구조의 미분 최적화 (adjoint). 정상상태 3D 열전도 (lay.Model 과 같은 이산화).
변수: ① 움직이는 부품 위치 y (연속, 발열 분포를 부드럽게) ② 방열층 밀도 ρ (다리 바깥에서 두 번째 칸 층, 양쪽 다리 · 앞~뒤 전체, (y,z) 자유 형상).
목표: 피부 쪽 면 온도의 p-노름 (최고 온도의 부드러운 근사) + 코 하중 · 배선 · 겹침 벌점, 구리 무게 ≤ 예산."""
import numpy as np, scipy.sparse as sp
from pypardiso import factorized
import lay
from lay import G, H
hm = H*1e-3
class Adj:
    def __init__(self, M, K_SHEET=400.0, T_MAX=0.1, p=8):
        self.M, self.p = M, p
        occ, idx = M.occ, M.idx; n = int(occ.sum()); self.n = n
        rows, cols, vals = [], [], []; diag = np.zeros(n); rhs0 = np.zeros(n)
        lay_mask = M.tm & (M.depth == 1) & (M.Y > 7.5)            # 방열층 후보 칸
        self.lid = -np.ones(occ.shape, int); self.lid[lay_mask] = np.arange(lay_mask.sum()); self.nl = int(lay_mask.sum())
        self.lay_y = M.Y[lay_mask]; self.lay_z = M.Z[lay_mask]; self.lay_s = np.sign(M.X[lay_mask])
        ea, eb, la, lb = [], [], [], []
        for ax in range(3):
            sa = [slice(None)]*3; sb = [slice(None)]*3; sa[ax] = slice(0, -1); sb[ax] = slice(1, None)
            a, b = occ[tuple(sa)], occ[tuple(sb)]; both = a & b
            ia, ib = idx[tuple(sa)][both], idx[tuple(sb)][both]
            g = G.K_FRAME*hm*np.ones(len(ia))
            rows += [ia, ib]; cols += [ib, ia]; vals += [-g, -g]; np.add.at(diag, ia, g); np.add.at(diag, ib, g)
            for s_, o_ in ((a & ~b, tuple(sa)), (b & ~a, tuple(sb))):
                np.add.at(diag, idx[o_][s_], G.H_CONV*hm*hm)
            if ax != 2:                                             # 면 방향: 방열층 칸끼리 이어진 변
                lA, lB = self.lid[tuple(sa)][both], self.lid[tuple(sb)][both]
                k = (lA >= 0) & (lB >= 0); ea.append(ia[k]); eb.append(ib[k]); la.append(lA[k]); lb.append(lB[k])
        for ax in range(3):
            for end in (0, -1):
                sl = [slice(None)]*3; sl[ax] = end
                np.add.at(diag, idx[tuple(sl)][occ[tuple(sl)]], G.H_CONV*hm*hm)
        if M.HEAD['h'] > 0:
            ic = idx[M.contact()]; gc = M.HEAD['h']*hm*hm; np.add.at(diag, ic, gc); rhs0[ic] += gc*(M.HEAD['T'] - G.T_AMB)
        self.K0 = sp.csr_matrix((np.r_[np.concatenate(vals), diag], (np.r_[np.concatenate(rows), np.arange(n)], np.r_[np.concatenate(cols), np.arange(n)])), shape=(n, n))
        self.rhs0 = rhs0
        self.ea, self.eb, self.la, self.lb = map(np.concatenate, (ea, eb, la, lb))
        self.kmax = K_SHEET*T_MAX*1e-3                              # 칸 하나가 꽉 찼을 때 면 방향 전도 (W/K), 두께 T_MAX
        self.cu_g_per = H*H*T_MAX*8.96e-3                           # 칸 하나 구리 무게 (g)
        skin = M.tm & (M.depth == 0) & (M.Y > 12); self.skin = idx[skin]
        self.Ee = sp.csr_matrix((np.r_[np.ones(len(self.ea)), -np.ones(len(self.ea))], (np.r_[np.arange(len(self.ea)), np.arange(len(self.ea))], np.r_[self.ea, self.eb])), shape=(len(self.ea), n))
    def K(self, kap):
        g = 0.5*(kap[self.la] + kap[self.lb])                       # 변 전도 = 두 칸 평균
        return self.K0 + self.Ee.T @ sp.diags(g) @ self.Ee, g
    def solve(self, kap, q):
        K, g = self.K(kap); f = factorized(K.tocsr())
        T = f(q + self.rhs0); return T, f
    def pnorm(self, T):
        t = T[self.skin]; p = self.p; m = t.max()
        J = m*(np.mean((t/m)**p))**(1/p)
        dJ = np.zeros_like(T); dJ[self.skin] = (np.mean((t/m)**p))**(1/p - 1)*(t/m)**(p - 1)/len(t)
        return J, dJ
    def grad_kap(self, T, lam):
        dT = self.Ee @ T; dl = self.Ee @ lam                        # 변 양끝 차
        ge = -dl*dT                                                 # dJ/dg_e = -λᵀ (dK/dg_e) T
        gk = np.zeros(self.nl); np.add.at(gk, self.la, 0.5*ge); np.add.at(gk, self.lb, 0.5*ge)
        return gk

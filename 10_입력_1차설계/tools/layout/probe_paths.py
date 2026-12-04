"""가설 확인: 특허 구조(다리 안쪽 벽 시트) 밖의 열 경로 — ① 바깥 벽 쪽 시트 ② 앞 테까지 이어지는 시트 ③ 둘 다. 같은 구리 무게."""
import numpy as np, scipy.sparse as sp
from pypardiso import spsolve
import opt_pat as O, adjopt as X
from lay import G, H
O.model(); M = O.M; hm = H*1e-3
def solve_kin(kin_mask_t, q):
    occ = M.occ; n = occ.sum(); idx = M.idx
    kin = np.zeros(occ.shape); kin[kin_mask_t[0]] = 400.0*kin_mask_t[1]*1e-3
    rows, cols, vals = [], [], []; diag = np.zeros(n); rhs = np.zeros(n)
    for ax in range(3):
        sa = [slice(None)]*3; sb = [slice(None)]*3; sa[ax] = slice(0, -1); sb[ax] = slice(1, None)
        a, b = occ[tuple(sa)], occ[tuple(sb)]; both = a & b
        g = G.K_FRAME*hm*np.ones(both.sum())
        ka, kb = kin[tuple(sa)][both], kin[tuple(sb)][both]
        g = g + 0.5*(ka + kb)*((ka > 0) & (kb > 0))               # 판 안에서는 모든 방향으로 전도 (판이 굽어도 이어짐)
        ia, ib = idx[tuple(sa)][both], idx[tuple(sb)][both]
        rows += [ia, ib]; cols += [ib, ia]; vals += [-g, -g]; np.add.at(diag, ia, g); np.add.at(diag, ib, g)
        for s_, o_ in ((a & ~b, tuple(sa)), (b & ~a, tuple(sb))): np.add.at(diag, idx[o_][s_], G.H_CONV*hm*hm)
    for ax in range(3):
        for end in (0, -1):
            sl = [slice(None)]*3; sl[ax] = end; np.add.at(diag, idx[tuple(sl)][occ[tuple(sl)]], G.H_CONV*hm*hm)
    ic = idx[M.contact()]; gc = M.HEAD['h']*hm*hm; np.add.at(diag, ic, gc); rhs[ic] += gc*(M.HEAD['T'] - G.T_AMB)
    K = sp.csr_matrix((np.r_[np.concatenate(vals), diag], (np.r_[np.concatenate(rows), np.arange(n)], np.r_[np.concatenate(cols), np.arange(n)])), shape=(n, n))
    T = spsolve(K, q + rhs); skin = idx[M.tm & (M.depth == 0) & (M.Y > 12)]
    return T[skin].max() + G.T_AMB
q = X.build_q(M, O.PATENT['mov'], hard=True)
L = -1; side = np.sign(M.X) == L
dmax = np.where(M.tm, M.depth, -1).max(axis=2, keepdims=True)
inner = M.tm & side & (M.depth == 1) & (M.Y >= 8) & (M.Y <= 72)
outer = M.tm & side & (M.depth == dmax - 1) & (M.Y >= 8) & (M.Y <= 72)
front = M.occ & ~M.tm & side & (np.abs(M.X) > 20) & (M.Z > 12) & (M.Y < 4) & (M.Y > 1)   # 왼쪽 렌즈 위 테 안 (위 림)
cell = H*H*8.96e-3*1e-3*1e3                                         # g per 칸 per mm 두께
def run(name, mask):
    nvox = mask.sum(); t = 0.3/(nvox*H*H*8.96e-3)                     # 구리 0.3 g 맞춤 두께 (mm)
    print(f'{name:28s} 칸 {nvox:5d}  두께 {t:.3f} mm  피부 최고 {solve_kin((mask, t), q):.2f} °C', flush=True)
print('시트 없음', round(solve_kin((np.zeros_like(inner), 0), q), 2))
run('① 특허: 안쪽 벽 8–72', inner)
run('② 바깥 벽 8–72', outer)
run('③ 안쪽 + 앞 테', inner | front)
run('④ 바깥 + 앞 테', outer | front)

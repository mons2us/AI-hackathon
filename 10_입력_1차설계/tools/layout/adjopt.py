"""미분 최적화 (adjoint + Adam) — 특허 배치 기준 vs 자유 형상 방열 vs 배치 + 자유 형상. 결과는 단단한 형상으로 다시 해석해 판정."""
import sys, json, time, numpy as np
from scipy import ndimage
import opt_pat as O, adj
from lay import G, H, Y_NOSE, Y_EAR
P = O.P
MOV = ['board', 'cellA', 'board64', 'cell50', 'cell56']
HEAT_FIXED = [('proj', 1, 23.0), ('camera', 1, 2.0)]
def smooth_w(M, s, y0, y1, sig=1.5):
    m = M.tm & (np.sign(M.X) == s)
    Y = M.Y[m]; w = 1/(1+np.exp(-(Y-y0)/sig))/(1+np.exp(-(y1-Y)/sig)); return M.idx[m], w
def build_q(M, mov, hard=False):
    q = np.zeros(int(M.occ.sum()))
    for n, s, yc in HEAT_FIXED + [m for m in mov if P[m[0]]['W'] > 0]:
        W = P[n]['W']
        if n == 'camera':
            c = M.info['camera']; mm = M.occ & (np.hypot(M.X - s*c['x'], M.Z - c['z']) < 4) & (M.Y < 7); i = M.idx[mm]; q[i] += W/len(i); continue
        if hard:
            i = M.idx[M.temple(s, yc - P[n]['L']/2, yc + P[n]['L']/2)]; q[i] += W/len(i)
        else:
            i, w = smooth_w(M, s, yc - P[n]['L']/2, yc + P[n]['L']/2); q[i] += W*w/w.sum()
    return q
def mass_terms(mov, cu_g=0.0, cu_y=60.0, cu_x=0.0):
    M = O.M; occ = M.occ; w = M.frame_g/occ.sum()
    parts = O.FIXED + mov
    m_ = [M.frame_g, M.lens_g, cu_g]; my = [w*M.Y[occ].sum(), M.lens_g*1.0, cu_g*cu_y]; mx = [0, 0, cu_x]
    for n, s, yc in parts: g = P[n]['g']; m_.append(g); my.append(g*yc); mx.append(g*s*62.0)
    Mt = sum(m_); ycg = sum(my)/Mt; xcg = sum(mx)/Mt
    nose = (Y_EAR - ycg)/(Y_EAR - Y_NOSE)
    return nose*Mt, abs((1-nose)*Mt*xcg/62.0), Mt
class Opt:
    def __init__(self, A, sides, budget, free_pos, w_nose=0.1, rect=False):
        self.A, self.M, self.sides, self.budget, self.free_pos, self.w_nose, self.rect = A, O.M, sides, budget, free_pos, w_nose, rect
        # 방열층 밀도 필터 (같은 쪽 다리, (y,z) 거리 ≤ R)
        A_ = A; R = 2.2*H
        from scipy.spatial import cKDTree
        pts = np.c_[A_.lay_y, A_.lay_z, A_.lay_s*1000]; tr = cKDTree(pts)
        pr = tr.query_pairs(R, output_type='ndarray'); ii = np.r_[pr[:, 0], pr[:, 1], np.arange(A_.nl)]; jj = np.r_[pr[:, 1], pr[:, 0], np.arange(A_.nl)]
        d = np.r_[np.linalg.norm(pts[pr[:, 0]] - pts[pr[:, 1]], axis=1), np.linalg.norm(pts[pr[:, 0]] - pts[pr[:, 1]], axis=1), np.zeros(A_.nl)]
        import scipy.sparse as sp
        Wf = sp.csr_matrix((R - d, (ii, jj)), shape=(A_.nl, A_.nl)); self.F = sp.diags(1/np.asarray(Wf.sum(1)).ravel()) @ Wf
        Mo = self.M
        self.ok_y = {}
        for n in MOV:
            for s in (1, -1):
                hh = Mo.hgt[s]; self.ok_y[(n, s)] = Mo.ys[hh >= P[n]['h'] + 2]
    def parts(self, y):
        s = dict(zip(MOV, self.sides)); return [(n, s[n], float(yy)) for n, yy in zip(MOV, y)]
    def penalty(self, mov):
        """겹침 · 범위 벌점 (부드러운 제곱), 기울기는 수치 (변수 5개)."""
        pen = 0.0; parts = O.FIXED + mov
        for side in (1, -1):
            iv = [(yc - P[n]['L']/2, yc + P[n]['L']/2) for n, s, yc in parts if s == side and n in O.INTERIOR]
            for i in range(len(iv)):
                for j in range(i+1, len(iv)):
                    ov = min(iv[i][1], iv[j][1]) - max(iv[i][0], iv[j][0]) + O.GAP; pen += max(0, ov)**2
        for n, s, yc in mov:
            ys = self.ok_y[(n, s)]; lo, hi = ys.min() + P[n]['L']/2, min(ys.max(), O.YMAX) - P[n]['L']/2
            pen += max(0, lo - yc)**2 + max(0, yc - hi)**2
        return pen
    def wire(self, mov):
        d = {n: (s, yc) for n, s, yc in mov}; sb, yb = d['board']; w = 0
        for n, s, yc in O.FIXED + mov:
            if n in ('cellA', 'cell50', 'cell56', 'proj', 'board64', 'speaker'):
                w += np.sqrt((yc - yb)**2 + 1) if s == sb else (yb + yc + 130)
        return w
    def rho_of(self, z, beta):
        r0 = 1/(1+np.exp(-z)); rf = self.F @ r0
        e = 0.5; num = np.tanh(beta*e) + np.tanh(beta*(rf - e)); den = np.tanh(beta*e) + np.tanh(beta*(1 - e))
        rp = num/den; dp = beta*(1 - np.tanh(beta*(rf - e))**2)/den
        return rp, (lambda g: r0*(1-r0)*(self.F.T @ (g*dp)))
    def run(self, y0, z0=None, iters=260, log=None):
        A = self.A; y = np.array(y0, float); z = np.full(A.nl, -1.0) if z0 is None else z0.copy()
        zt = 0.0; mt = vt = 0.0                                     # 두께 로짓: t = 0.02 + 0.08·σ(zt)
        mz = np.zeros_like(z); vz = np.zeros_like(z); my = np.zeros_like(y); vy = np.zeros_like(y); lamM = 0.0; muM = 2.0
        hist = []
        for it in range(iters):
            beta = 1 + 7*min(1, it/(0.7*iters))
            rho, back = self.rho_of(z, beta); st = 1/(1+np.exp(-zt)); tf = (0.02 + 0.08*st)/0.1
            kap = rho**3*A.kmax*tf + 1e-9
            mov = self.parts(y); q = build_q(self.M, mov)
            T, f = A.solve(kap, q); J, dJ = A.pnorm(T); lam = f(dJ)
            gk = A.grad_kap(T, lam); grho = gk*3*rho**2*A.kmax*tf
            gt = (gk*rho**3*A.kmax).sum()*0.8*st*(1-st)
            cu = rho.sum()*A.cu_g_per*tf; c = cu/self.budget - 1
            mult = (lamM + muM*max(0, c)) if (c > 0 or lamM > 0) else 0.0
            grho += mult*A.cu_g_per*tf/self.budget; gt += mult*rho.sum()*A.cu_g_per*0.8*st*(1-st)/self.budget
            gz = back(grho)
            # 위치 기울기: dJ/dy = λᵀ dq/dy (수치) + 코 하중 · 배선 · 벌점 (수치)
            gy = np.zeros_like(y)
            if self.free_pos:
                def aux(yv):
                    mv = self.parts(yv); nz, ed, _ = mass_terms(mv); return self.w_nose*nz + 0.002*self.wire(mv) + 0.05*self.penalty(mv)
                for k in range(len(y)):
                    e = np.zeros_like(y); e[k] = 0.25
                    dq = (build_q(self.M, self.parts(y+e)) - build_q(self.M, self.parts(y-e)))/0.5
                    gy[k] = lam @ dq + (aux(y+e) - aux(y-e))/0.5
            # Adam
            t = it + 1
            mz = 0.9*mz + 0.1*gz; vz = 0.999*vz + 0.001*gz**2; z -= 0.3*(mz/(1-0.9**t))/(np.sqrt(vz/(1-0.999**t)) + 1e-12)
            mt = 0.9*mt + 0.1*gt; vt = 0.999*vt + 0.001*gt**2; zt -= 0.1*(mt/(1-0.9**t))/(np.sqrt(vt/(1-0.999**t)) + 1e-12)
            if self.free_pos:
                my = 0.9*my + 0.1*gy; vy = 0.999*vy + 0.001*gy**2; y -= 1.5*(my/(1-0.9**t))/(np.sqrt(vy/(1-0.999**t)) + 1e-12)
            if it % 10 == 9: lamM = max(0, lamM + muM*c)
            Tmax = T[A.skin].max() + G.T_AMB
            hist.append(dict(it=it, J=float(J), Tmax=float(Tmax), cu=float(cu), t_mm=float(0.1*tf), y=[float(v) for v in y]))
            if log and it % 40 == 0: log(it, round(Tmax, 2), round(cu, 3), round(0.1*tf, 3), [round(v, 1) for v in y])
        self.t_mm = float(0.02 + 0.08/(1+np.exp(-zt)))
        return y, z, hist
def verify(A, mov, rho_bin, t_mm=0.1):
    """정밀 판정: 단단한 부품 상자 + 0/1 구리 형상(두께 t_mm 한 장)으로 다시 해석. rho_bin 이 소수면 그 비율만큼 얇은 판."""
    rho_bin = rho_bin*(t_mm/0.1)
    kap = rho_bin*A.kmax + 1e-9; q = build_q(O.M, mov, hard=True)
    T, _ = A.solve(kap, q); Tmax = float(T[A.skin].max() + G.T_AMB)
    cu = float(rho_bin.sum()*A.cu_g_per)
    cy = float((rho_bin*A.lay_y).sum()/max(rho_bin.sum(), 1)); cx = float((rho_bin*A.lay_s*62).sum()/max(rho_bin.sum(), 1))
    nz, ed, Mt = mass_terms(mov, cu, cy, cx*cu)
    return dict(Tmax=round(Tmax, 2), cu_g=round(cu, 3), nose_g=round(nz, 2), ear_diff_g=round(ed, 2), total_g=round(Mt, 1), pen=O.check(mov))
def binarize(A, rho, budget, t_mm=0.1):
    per = A.cu_g_per*t_mm/0.1
    o = np.argsort(-rho); k = int(min((rho > 0.5).sum(), budget/per)); b = np.zeros(A.nl); b[o[:k]] = 1; return b
def rect_best(A, mov, budget, side=-1):
    """공정 기준: 특허 구조 (직사각형 시트, 다리 전체 높이) — 같은 구리 예산에서 범위 (y0, y1) 최선을 격자 탐색."""
    best = None
    for y0 in np.arange(8, 100, 4):
        for y1 in np.arange(y0 + 8, 123, 4):
            b = ((A.lay_s == side) & (A.lay_y >= y0) & (A.lay_y <= y1)).astype(float)
            if b.sum()*A.cu_g_per > budget:                       # 두께로 맞춤 (얇게)
                b = b*budget/(b.sum()*A.cu_g_per)
            r = verify(A, mov, b)
            if best is None or r['Tmax'] < best[0]['Tmax']: best = (r, (float(y0), float(y1)), b)
    return best

"""구리 시트 CAD 형상 탐색 — 제작 가능한 모양(벽면마다 둥근 모서리 직사각형 1 장)으로 다시 찾기.
자유 형상(칸마다 0/1) 미분 최적화 결과는 톱니 · 가는 가지 · 섬이 남아 그대로 자를 수 없음 → 같은 형상 · 부품 배치에서
시트를 CAD 변수(벽면별 직사각형의 앞뒤 끝 y0 · y1, 위아래 z0 · z1, 모서리 반경 R_C)로 바꿔 탐색한다.
  · 벽면: 왼쪽 · 오른쪽 다리 × (머리 쪽 · 바깥 · 위 · 아래). 위 · 아래 벽은 폭 전체, 앞뒤 끝만 변수
  · 같은 구리 질량(0.4 g): 넓이가 정해지면 두께가 정해짐 (12 ~ 100 µm)
  · 출발점 2 개: 자유 형상 결과를 직사각형으로 맞춘 것 · 특허 310 직사각형 → 패턴 탐색 (4 → 2 → 1 mm), 매번 3D 열계산 (1 mm 격자)
  · 가장 좋은 CAD 형상을 0.5 mm 격자로 정밀 판정
출력: 벽면별 직사각형 치수, DXF (벽면 펼친 그림), 화면용 프레임."""
import numpy as np, time, json, base64, os

R_C = 2.0          # 모서리 반경 mm (가정: 금형 · 레이저 절단 기본값)
MIN_L = 6.0        # 이보다 짧은 직사각형은 없앰 (붙이기 어려움, 가정)
EXTEND = False     # 옆벽 시트를 앞 하우징 너머 다리 전체로 (시험용)
SIDE_LIM = None    # 바깥 옆면(손에 닿는 다리 겉면) 최고 온도 한도 °C (None = 없음)
W_SIDE = 2.0
FACES = [(s, f) for s in (-1, 1) for f in ('in', 'out', 'top', 'bot')]
FACE_KO = {'in': '머리 쪽 벽', 'out': '바깥 벽', 'top': '윗벽', 'bot': '아랫벽'}

def face_of(M):
    """벽 칸 → (옆, 벽면) 번호, 벽면 좌표 (y, z)."""
    from . import geom as GM
    X, Y, Z = M.Xo[M.wcell], M.Yo[M.wcell], M.Zo[M.wcell]
    dpw = M.dp[M.occ][M.wcell]
    _, _, zb = GM.path(Y, np.sign(X)); zc = (GM.TOP + zb)/2
    kind = np.where(dpw < -1.5, 0, np.where(dpw > 1.5, 1, np.where(Z > zc, 2, 3)))
    fid = np.where(np.sign(X) < 0, 0, 4) + kind
    # 시트는 앞 하우징의 평평한 벽(높이 일정 · 경사 시작 전)에만: 경사진 목 부분 · 휜 다리로 넘어가면 평판에서 자른 직사각형이
    # 비틀린 띠가 되어 붙일 수 없고, DXF 와 실제 모양이 달라짐
    ye = np.where(X < 0, GM.Y_E, GM.Y_E_R)
    fid = np.where((Y <= ye - 0.6) | (EXTEND & (kind <= 1)), fid, -1)   # EXTEND: 옆벽(수직 벽 → 펼침 가능)은 다리 끝까지
    return fid, Y, Z

def raster(p, fid, Y, Z):
    """p: {face_index: [y0, y1, z0, z1]} → 칸 0/1 (둥근 모서리 직사각형)."""
    on = np.zeros(len(fid), bool)
    for i, (y0, y1, z0, z1) in p.items():
        if y1 - y0 < MIN_L: continue
        m = fid == i
        if i % 4 >= 2:                                      # 위 · 아래 벽: 폭 전체, 앞뒤 끝만 둥글게 보지 않음 (폭 8 mm 안팎)
            on |= m & (Y >= y0) & (Y <= y1); continue
        if z1 - z0 < 2*R_C: continue
        dy = np.maximum(np.maximum(y0 + R_C - Y, Y - (y1 - R_C)), 0); dz = np.maximum(np.maximum(z0 + R_C - Z, Z - (z1 - R_C)), 0)
        on |= m & (Y >= y0) & (Y <= y1) & (Z >= z0) & (Z <= z1) & (dy*dy + dz*dz <= R_C*R_C)
    return on

def fit(on, fid, Y, Z):
    """자유 형상 → 벽면마다 직사각형 (칸이 적으면 없음): 10 · 90 % 분위."""
    p = {}
    for i in range(8):
        m = (fid == i) & on
        if m.sum() < 25: p[i] = [0.0, 0.0, 0.0, 0.0]; continue
        p[i] = [float(np.percentile(Y[m], 5)), float(np.percentile(Y[m], 95)), float(np.percentile(Z[m], 5)), float(np.percentile(Z[m], 95))]
    return p

def search(pb, lay, fid, Y, Z, p0, on_step=None, sweeps=6):
    from . import opt as OP
    M = pb.M; v_ = fid >= 0; zlo, zhi = float(Z[v_].min()), float(Z[v_].max()); ylo, yhi = float(Y[v_].min()), float(Y[v_].max())
    n = [0]
    def J(p):
        r = raster(p, fid, Y, Z).astype(float); A = r.sum()
        if A < 10: return 1e9, None, r, 0.05
        t = OP.t_for_mass(M, r); pen = 0.0
        if t < OP.T_MIN: pen += 50*(OP.T_MIN - t)/OP.T_MIN
        if t > OP.T_MAX: pen += 50*(t - OP.T_MAX)/OP.T_MAX
        t = float(np.clip(t, OP.T_MIN, OP.T_MAX))
        S = pb.solve(lay, r, t, adj=False); n[0] += 1
        pen += 2.0*max(0.0, S['batt'] - OP.T_BATT)
        if SIDE_LIM is not None: pen += W_SIDE*max(0.0, S['side_out'] - SIDE_LIM)      # 최고값 그대로 (패턴 탐색은 미분 불필요)
        return S['skin_p'] + OP.W_ALL*S['tmax_p'] + pen, S, r, t
    p = {i: list(v) for i, v in p0.items()}
    best, S, r, t = J(p)
    for step in (4.0, 2.0, 1.0):
        for _ in range(sweeps):
            imp = False
            for i in range(8):
                ks = (0, 1) if i % 4 >= 2 else (0, 1, 2, 3)
                if p[i][1] - p[i][0] < MIN_L:                # 없는 면: 가운데에 작은 직사각형으로 켜 보기
                    yc = 0.5*(ylo + yhi)
                    for y0 in np.arange(ylo, yhi - 10, 12.0):
                        q = {k: list(v) for k, v in p.items()}; q[i] = [y0, y0 + 12, zlo, zhi]
                        j, S2, r2, t2 = J(q)
                        if j < best - 1e-4: best, S, r, t, p, imp = j, S2, r2, t2, q, True; break
                    continue
                for k in ks:
                    for s in (-step, step):
                        q = {kk: list(v) for kk, v in p.items()}; q[i][k] += s
                        lo, hi = (ylo, yhi) if k < 2 else (zlo, zhi)
                        q[i][k] = float(np.clip(q[i][k], lo, hi))
                        if q[i][1] < q[i][0] or q[i][3] < q[i][2]: continue
                        j, S2, r2, t2 = J(q)
                        if j < best - 1e-4:
                            best, S, r, t, p, imp = j, S2, r2, t2, q, True
                            if on_step: on_step(p, S, r, t, n[0], step)
                            break
            if not imp: break
    return dict(p=p, J=best, S=S, rho=r, t=t, evals=n[0])

def dxf(p, path, t_um):
    import ezdxf
    doc = ezdxf.new('R2010'); msp = doc.modelspace(); off = 0.0
    for i, (y0, y1, z0, z1) in sorted(p.items()):
        if y1 - y0 < MIN_L: continue
        s, f = FACES[i]
        if f in ('top', 'bot'): z0, z1, rc = 0.0, 8.0, 0.0
        else: rc = R_C
        w, h = y1 - y0, z1 - z0
        pts = [(rc, 0, 0), (w - rc, 0, -0.4142 if rc else 0), (w, rc, 0), (w, h - rc, -0.4142 if rc else 0), (w - rc, h, 0), (rc, h, -0.4142 if rc else 0), (0, h - rc, 0), (0, rc, -0.4142 if rc else 0)]
        if not rc: pts = [(0, 0, 0), (w, 0, 0), (w, h, 0), (0, h, 0)]
        # bulge -0.4142 = 90° 호 (시계 방향 아님 → 부호는 진행 방향 기준). 볼록 모서리가 되도록 + 부호 사용
        pts = [(x, y + off, abs(b)) for x, y, b in pts]
        msp.add_lwpolyline(pts, format='xyb', close=True)
        msp.add_text(f'{"왼" if s < 0 else "오른"}쪽 {FACE_KO[f]}  {w:.1f} x {h:.1f} mm  R{rc:g}  t{t_um:.0f}um  (y {y0:.1f}~{y1:.1f}, z {z0:.1f}~{z1:.1f})',
                     dxfattribs=dict(height=2.0)).set_placement((0, off + h + 1.5))
        off += h + 10
    doc.saveas(path)

def postprocess(memo_path):
    """저장된 계산 기록에 'CAD 형상 탐색' 단계를 덧붙임 (같은 형상 · 배치)."""
    from . import geom as GM, model as MD, opt as OP, study, patent as PA
    from scipy.spatial import cKDTree
    Mm = json.load(open(memo_path, encoding='utf-8')); ev = Mm['events']; R = Mm['result']
    ev[:] = [e for e in ev if not (e.get('tag') in ('final_mfg', 'cad', 'final_cad') or (e.get('kind') == 'stage' and e.get('stage') in ('mfg', 'cad')))]
    R.pop('mfg', None)
    p_ = PA.params(R['params']); old = (OP.CU_G, OP.T_BATT, OP.W_ALL); OP.CU_G, OP.T_BATT, OP.W_ALL = p_['cu_g'], p_['t_batt'], p_['w_all']
    t0 = time.time(); op = R['opt']; lay = op['lay']
    GM.set_shape(op['shape']); M = MD.Model(1.0, swap=op['swap']); pb = OP.Problem(M)
    fid, Y, Z = face_of(M)
    sc = [e for e in ev if e['kind'] == 'scene'][-1]; fin = next(e for e in ev if e.get('tag') == 'final')
    Pw = np.frombuffer(base64.b64decode(sc['wall']), np.float32).reshape(-1, 3)
    free = np.frombuffer(base64.b64decode(fin['rho']), np.uint8)[:len(Pw)] > 127
    _, j = cKDTree(Pw).query(np.stack([M.Xo[M.wcell], M.Yo[M.wcell], M.Zo[M.wcell]], 1)); on1 = free[j]
    # 0.5 mm 장면 칸의 벽면 번호 · 좌표 (화면 프레임 · 정밀 판정용)
    Mf = MD.Model(0.5, swap=op['swap']); fidf, Yf, Zf = face_of(Mf)
    frames = []
    def on_step(p, S, r, t, n, step):
        frames.append(dict(kind='frame', tag='cad', rho=study._b64((raster(p, fidf, Yf, Zf)*255).astype(np.uint8)),
                           rec=dict(it=n, step=step, skin=round(S['skin'], 2), tmax=round(S['tmax'], 2), batt=round(S['batt'], 2), cpu=round(S['cpu'], 2), t_um=round(t*1e3, 1))))
    starts = [('자유 형상을 직사각형으로 맞춤', fit(on1, fid, Y, Z))]
    pp = {i: [0.0, 0.0, 0.0, 0.0] for i in range(8)}; pp[0] = [12.0, 72.0, float(Z.min()), float(Z.max())]; pp[1] = list(pp[0])
    starts.append(('특허 310 직사각형 (왼쪽 머리 쪽 · 바깥 12–72 mm)', pp))
    res = []
    for why, p0 in starts:
        k0 = len(frames); r = search(pb, lay, fid, Y, Z, p0, on_step=on_step); r['why'] = why; r['frames'] = (k0, len(frames)); res.append(r)
    best = min(res, key=lambda r: r['J'])
    fr_keep = frames[best['frames'][0]:best['frames'][1]]
    if len(fr_keep) > 30: fr_keep = [fr_keep[int(i)] for i in np.linspace(0, len(fr_keep) - 1, 30)]
    xf = raster(best['p'], fidf, Yf, Zf).astype(float)
    v, S = OP.verify(Mf, lay, xf)
    study._TC[0] = np.frombuffer(base64.b64decode(sc['tcells']), np.uint32)
    # 화면용 시트 곡면: 조밀한 곡면 (자유 형상 · CAD 시트가 놓일 수 있는 곳 둘레) — 경계가 삼각형 크기에 끌려 톱니처럼 보이지 않게
    import trimesh
    Pf = np.stack([Mf.Xo[Mf.wcell], Mf.Yo[Mf.wcell], Mf.Zo[Mf.wcell]], 1); on_any = xf > 0.5
    for e in ev + fr_keep:
        if e.get('kind') == 'frame' and e.get('tag') in ('fine', 'final', 'cad'):
            on_any |= np.frombuffer(base64.b64decode(e['rho']), np.uint8)[:len(Pf)] > 60
    dm = GM.cavity_mesh(0.4); dv, _ = cKDTree(Pf[on_any]).query(dm.vertices, distance_upper_bound=3.0)
    sm = trimesh.Trimesh(dm.vertices, dm.faces[np.isfinite(dv)[dm.faces].all(1)], process=True); sm.remove_unreferenced_vertices()
    d, jj = cKDTree(Pf).query(sm.vertices); vi = np.where(d < 1.2*Mf.h, jj, -1).astype(np.int32)
    sm.vertices = sm.vertices - sm.vertex_normals*0.15
    sc['sheet'] = study._mesh_dict(sm); sc['sheet_vi'] = study._b64(vi); sc['sheet_dense'] = True
    faces = []
    for i, (y0, y1, z0, z1) in sorted(best['p'].items()):
        if y1 - y0 < MIN_L: continue
        s, f = FACES[i]; rect = f in ('in', 'out')
        faces.append(dict(side='왼쪽' if s < 0 else '오른쪽', face=FACE_KO[f], y0=round(y0, 1), y1=round(y1, 1), z0=round(z0, 1) if rect else None, z1=round(z1, 1) if rect else None,
                          length=round(y1 - y0, 1), height=round(z1 - z0, 1) if rect else None, r=R_C if rect else 0))
    rec = dict(label=f'CAD 형상: 벽면별 둥근 직사각형 {len(faces)}장 (R {R_C:g} mm)', **{k: v[k] for k in ('skin', 'batt', 'cpu', 'tmax', 'outer', 'side_out', 'board', 'proj')}, t_um=v['t_um'])
    i = next(k for k, e in enumerate(ev) if e.get('tag') == 'final') + 1
    new = [dict(kind='stage', stage='cad', note=f'구리 시트 CAD 형상 탐색: 벽면별 둥근 직사각형 (y0 · y1 · z0 · z1, R {R_C:g} mm) — 출발점 2 개, 3D 열계산 {sum(r["evals"] for r in res)}회')]
    new += fr_keep
    new.append(dict(kind='frame', tag='final_cad', rec=rec, rho=study._b64((xf*255).astype(np.uint8)), T=study._q(S['T']), parts=fin.get('parts')))
    ev[i:i] = new
    R['cad'] = dict(r_c=R_C, min_len=MIN_L, faces=faces, starts=[dict(why=r['why'], J=round(r['J'], 2), evals=r['evals'], skin=round(r['S']['skin'], 2), tmax=round(r['S']['tmax'], 2)) for r in res],
                    pick=best['why'], evals=sum(r['evals'] for r in res), seconds=round(time.time() - t0, 1),
                    free=dict(skin=R['fine']['opt']['skin'], tmax=R['fine']['opt']['tmax'], batt=R['fine']['opt']['batt'], t_um=R['fine']['opt']['t_um']), **v)
    # 착용 균형 (0.5 mm): 특허 구조 · 최적 설계
    from . import balance as BL
    W1, c1 = BL.com(Mf, lay, xf, v['t_um']*1e-3); GM.set_shape(); Mp = MD.Model(0.5); pbp = OP.Problem(Mp); rp = OP.patent_sheet(pbp, 12, 72).astype(float)
    W0, c0 = BL.com(Mp, pbp.lay, rp, OP.t_for_mass(Mp, rp))
    R['balance'] = dict(patent=BL.loads(W0, c0), opt=BL.loads(W1, c1), support=dict(nose_y=BL.Y_NOSE, ear_x=BL.X_EAR, ear_y=BL.Y_EAR))
    OP.CU_G, OP.T_BATT, OP.W_ALL = old; GM.set_shape()
    with open(memo_path, 'w', encoding='utf-8') as f:
        json.dump(Mm, f, ensure_ascii=False)
    return R['cad']



# ---------------------------------------------------------------- 0.5 mm 정밀 계산 + 미분(adjoint)으로 CAD 치수 탐색
def soft(p, fid, Y, Z, w):
    """둥근 모서리 직사각형의 부드러운 칸 값 (가장자리 폭 w): ρ = σ(−거리/w). 미분이 이어지게."""
    rho = np.zeros(len(fid))
    for i, (y0, y1, z0, z1) in p.items():
        if y1 - y0 < MIN_L: continue
        m = fid == i
        if i % 4 >= 2:
            sd = np.maximum(y0 - Y[m], Y[m] - y1)
        else:
            cy, cz, hy, hz = (y0 + y1)/2, (z0 + z1)/2, (y1 - y0)/2 - R_C, (z1 - z0)/2 - R_C
            qy, qz = np.abs(Y[m] - cy) - hy, np.abs(Z[m] - cz) - hz
            sd = np.hypot(np.maximum(qy, 0), np.maximum(qz, 0)) + np.minimum(np.maximum(qy, qz), 0) - R_C
        rho[m] = 1/(1 + np.exp(np.clip(sd/w, -30, 30)))
    return np.clip(rho, 1e-3, 1.0)

def grad_search(pb, lay, fid, Y, Z, p0, iters=36, on_frame=None, log=print):
    """CAD 변수 p 에 대해 J = 머리 쪽 p-norm + W_ALL·기기 p-norm + 배터리 벌점 의 기울기 = (칸 기울기, adjoint) · (∂ρ/∂p, 칸 값 수치 미분)."""
    from . import opt as OP, model as MD
    M = pb.M; v_ = fid >= 0; zlo, zhi = float(Z[v_].min()), float(Z[v_].max()); ylo, yhi = float(Y[v_].min()), float(Y[v_].max())
    keys = [(i, k) for i in sorted(p0) if p0[i][1] - p0[i][0] >= MIN_L for k in ((0, 1) if i % 4 >= 2 else (0, 1, 2, 3))]
    x = np.array([p0[i][k] for i, k in keys], float); m1 = np.zeros_like(x); v1 = np.zeros_like(x)
    A_lo, A_hi = OP.CU_G/(OP.T_MAX*M.h**2*MD.CU_DENS), OP.CU_G/(OP.T_MIN*M.h**2*MD.CU_DENS)
    def P(x):
        p = {i: list(v) for i, v in p0.items()}
        for (i, k), v in zip(keys, x): p[i][k] = float(v)
        return p
    def project(x):
        p = P(x)
        for i, v in p.items():
            if v[1] - v[0] < MIN_L and p0[i][1] - p0[i][0] < MIN_L: continue
            v[0], v[1] = np.clip(v[0], ylo, yhi), np.clip(v[1], ylo, yhi)
            if v[1] - v[0] < MIN_L: c = (v[0] + v[1])/2; v[0], v[1] = c - MIN_L/2, c + MIN_L/2
            if i % 4 < 2:
                v[2], v[3] = np.clip(v[2], zlo, zhi), np.clip(v[3], zlo, zhi)
                if v[3] - v[2] < 2*R_C + 1: c = (v[2] + v[3])/2; v[2], v[3] = c - R_C - 0.5, c + R_C + 0.5
        return np.array([p[i][k] for i, k in keys], float)
    hist = []; eps = 0.05
    for it in range(iters + 1):
        w = 1.0 if it < iters//3 else (0.7 if it < 2*iters//3 else 0.5)
        p = P(x); rho = soft(p, fid, Y, Z, w); A = rho.sum()
        t = float(np.clip(OP.CU_G/(A*M.h**2*MD.CU_DENS), OP.T_MIN, OP.T_MAX))
        S = pb.solve(lay, rho, t)
        wb = 2.0 if S['batt_p'] > OP.T_BATT else 0.0
        # 미분용: p-norm 은 최고값보다 낮게 나옴 → 한도를 (최고 − p-norm) 만큼 내려 같은 뜻으로 맞춤
        wo = W_SIDE if (SIDE_LIM is not None and S['side_out'] > SIDE_LIM) else 0.0
        J = S['skin_p'] + OP.W_ALL*S['tmax_p'] + wb*(S['batt_p'] - OP.T_BATT) + (wo*(S['side_out'] - SIDE_LIM) if wo else 0.0)
        rec = dict(it=it, iters=iters, skin=round(S['skin'], 2), tmax=round(S['tmax'], 2), batt=round(S['batt'], 2), cpu=round(S['cpu'], 2), side_out=round(S['side_out'], 2), t_um=round(t*1e3, 1), J=round(J, 3), w=w)
        hist.append(rec)
        if on_frame: on_frame(p, rec, rho, S)
        if log and (it % 6 == 0 or it == iters): log(rec)
        if it == iters: break
        drho, dt = pb.grad_sheet(S, rho, t, [(1.0, S['dJs']), (OP.W_ALL, S['dJa']), (wb, S['dJb']), (wo, S['dJo'])])
        if A_lo < A < A_hi: drho = drho + dt*(-t/A)
        g = np.zeros_like(x)
        for j, (i, k) in enumerate(keys):
            m = fid == i
            pa, pm = P(x), P(x); pa[i][k] += eps; pm[i][k] -= eps
            g[j] = float(drho[m] @ ((soft({i: pa[i]}, fid[m], Y[m], Z[m], w) - soft({i: pm[i]}, fid[m], Y[m], Z[m], w))/(2*eps)))
        lr = 0.6*(0.25 ** (it/iters))
        m1 = 0.8*m1 + 0.2*g; v1 = 0.95*v1 + 0.05*g*g
        x = project(x - lr*(m1/(1 - 0.8**(it + 1)))/(np.sqrt(v1/(1 - 0.95**(it + 1))) + 1e-12))
    return dict(p=P(x), hist=hist)

def _dense_sheet(M, cells_on, GM, study):
    """조밀한 시트 곡면 (줄이지 않은 0.4 mm 곡면, cells_on 칸 3 mm 둘레만) → 장면 시트 자료."""
    import trimesh
    from scipy.spatial import cKDTree
    P = np.stack([M.Xo[M.wcell], M.Yo[M.wcell], M.Zo[M.wcell]], 1)
    dm = GM.cavity_mesh(0.4); dv, _ = cKDTree(P[cells_on]).query(dm.vertices, distance_upper_bound=3.0)
    sm = trimesh.Trimesh(dm.vertices, dm.faces[np.isfinite(dv)[dm.faces].all(1)], process=True); sm.remove_unreferenced_vertices()
    d, jj = cKDTree(P).query(sm.vertices); sm.vertices = sm.vertices - sm.vertex_normals*0.15
    return dict(sheet=study._mesh_dict(sm), sheet_vi=study._b64(np.where(d < 1.2*M.h, jj, -1).astype(np.int32)), sheet_dense=True)

def stage(ev, R, emit=None):
    """② 제조 CAD → ③ 정밀 검증. ev: 지금까지의 사건 (장면 · 1 mm 미분 프레임 포함, 마지막 장면 = 0.5 mm 장면), R: 결과 dict (params · opt).
    emit 이 있으면 (실시간) 사건을 바로 보내고, 없으면 (저장 기록) 새 사건 목록을 돌려준다. R 에 'cad' · 'balance' 를 채운다."""
    from . import geom as GM, model as MD, opt as OP, study, patent as PA, balance as BL
    from scipy.spatial import cKDTree
    out_ev = []
    def put(e):
        out_ev.append(e)
        if emit: emit(e)
    p_ = PA.params(R['params']); old = (OP.CU_G, OP.T_BATT, OP.W_ALL); OP.CU_G, OP.T_BATT, OP.W_ALL = p_['cu_g'], p_['t_batt'], p_['w_all']
    global SIDE_LIM; SIDE_LIM = p_.get('t_side')
    try:
        t0 = time.time(); op = R['opt']; lay = op['lay']; win = op['start']
        cur = None; last = None
        for e in ev:
            if e['kind'] == 'scene': cur = e
            elif e.get('tag') == 'opt' and cur is not None and cur.get('start') == win: last = (cur, e)
        sc = [e for e in ev if e['kind'] == 'scene'][-1]; sc1 = last[0]
        parts = last[1].get('parts') or next((e.get('parts') for e in reversed(ev) if e.get('kind') == 'frame' and e.get('parts')), None)
        GM.set_shape(op['shape']); M = MD.Model(1.0, swap=op['swap']); pb = OP.Problem(M); fid, Y, Z = face_of(M)
        W1 = np.frombuffer(base64.b64decode(sc1['wall']), np.float32).reshape(-1, 3)
        free1 = np.frombuffer(base64.b64decode(last[1]['rho']), np.uint8)[:len(W1)] > 127
        _, j = cKDTree(W1).query(np.stack([M.Xo[M.wcell], M.Yo[M.wcell], M.Zo[M.wcell]], 1)); on1 = free1[j]
        Mf = MD.Model(0.5, swap=op['swap']); fidf, Yf, Zf = face_of(Mf); pf = OP.Problem(Mf)
        # 시트가 놓일 수 있는 곳 (앞 하우징 평평한 벽) 전체로 조밀한 시트 곡면 — 1 mm 장면 · 0.5 mm 장면
        d1 = _dense_sheet(M, fid >= 0, GM, study); d2 = _dense_sheet(Mf, fidf >= 0, GM, study)
        sc1.update(d1); sc.update(d2)
        if emit:
            put(dict(kind='sheet', start=win, **d1)); put(dict(kind='sheet', fine=True, **d2))
        put(dict(kind='stage', stage='cad', note=f'② 제조 CAD: 벽면별 둥근 직사각형 치수 (R {R_C:g} mm) — 1 mm 3D 열계산으로 넓게 (출발점 2 개)', parts=parts))
        # ② 1 mm 탐색 — 이긴 출발점의 1 mm 장면 위 (같은 형상 · 배치 · 칸 순서), 온도 색도 1 mm 계산 그대로
        study._TC[0] = np.frombuffer(base64.b64decode(sc1['tcells']), np.uint32)
        first = [True]
        def on_step(p, S, r, t, n, step):
            e = dict(kind='frame', tag='cad', use_start=win, rho=study._b64((raster(p, fid, Y, Z)*255).astype(np.uint8)), T=study._q(S['T']),
                     rec=dict(it=n, step=step, skin=round(S['skin'], 2), tmax=round(S['tmax'], 2), batt=round(S['batt'], 2), cpu=round(S['cpu'], 2), side_out=round(S['side_out'], 2), t_um=round(t*1e3, 1)))
            if first[0]: e['parts'] = last[1].get('parts') or parts; first[0] = False
            put(e)
        starts = [('1 mm 자유 형상(① 미분 결과)을 직사각형으로 맞춤', fit(on1, fid, Y, Z))]
        pp = {i: [0.0, 0.0, 0.0, 0.0] for i in range(8)}; pp[0] = [12.0, min(72.0, GM.Y_E - 0.6), float(Z[fid >= 0].min()), float(Z[fid >= 0].max())]; pp[1] = list(pp[0])
        starts.append(('특허 310 직사각형 (왼쪽 머리 쪽 · 바깥 12–72 mm)', pp))
        res = []
        for why, p0 in starts:
            r = search(pb, lay, fid, Y, Z, p0, on_step=on_step); r['why'] = why; res.append(r)
        best = min(res, key=lambda r: r['J']); t1 = time.time() - t0
        # 0.5 mm: 1 mm 결과 판정 → 미분
        study._TC[0] = np.frombuffer(base64.b64decode(sc['tcells']), np.uint32)
        xc = raster(best['p'], fidf, Yf, Zf).astype(float); vc, _ = OP.verify(Mf, lay, xc)
        put(dict(kind='stage', stage='cad_fine', note='② 제조 CAD: 0.5 mm 정밀 계산 (약 50만 칸) + 미분(adjoint)으로 치수 다듬기'))
        firstf = [True]
        def on_frame(p, rec, rho, S):
            if rec['it'] % 2 == 0 or rec['it'] == rec['iters']:
                e = dict(kind='frame', tag='cad_fine', rho=study._b64((np.clip(rho, 0, 1)*255).astype(np.uint8)), T=study._q(S['T']), rec=dict(rec))
                if firstf[0]: e['parts'] = parts; firstf[0] = False
                put(e)
        t2 = time.time(); g = grad_search(pf, lay, fidf, Yf, Zf, best['p'], on_frame=on_frame, log=None); t2 = time.time() - t2
        xg = raster(g['p'], fidf, Yf, Zf).astype(float); vg, Sg = OP.verify(Mf, lay, xg)
        ok_t = lambda vv: OP.T_MIN*1e3 - 1e-6 <= vv['t_um'] <= OP.T_MAX*1e3 + 1e-6      # 두께 범위 (가정 12 ~ 100 µm) 밖이면 쓰지 않음
        okc = lambda vv: SIDE_LIM is None or vv['side_out'] <= SIDE_LIM + 1e-6
        use_g = ok_t(vg) and okc(vg) and (vg['J'] <= vc['J'] or not (ok_t(vc) and okc(vc)))
        pfin, xf, v = (g['p'], xg, vg) if use_g else (best['p'], xc, vc)
        if not use_g: _, Sg = OP.verify(Mf, lay, xc)
        faces = []
        for i, (y0, y1, z0, z1) in sorted(pfin.items()):
            if y1 - y0 < MIN_L: continue
            s_, f = FACES[i]; rect = f in ('in', 'out')
            faces.append(dict(side='왼쪽' if s_ < 0 else '오른쪽', face=FACE_KO[f], y0=round(y0, 1), y1=round(y1, 1), z0=round(z0, 1) if rect else None, z1=round(z1, 1) if rect else None,
                              length=round(y1 - y0, 1), height=round(z1 - z0, 1) if rect else None, r=R_C if rect else 0))
        rec = dict(label=f'CAD 형상: 벽면별 둥근 직사각형 {len(faces)}장 (R {R_C:g} mm)', **{k: v[k] for k in ('skin', 'batt', 'cpu', 'tmax', 'outer', 'side_out', 'board', 'proj')}, t_um=v['t_um'])
        put(dict(kind='stage', stage='verify', note='③ 정밀 검증: 최종 CAD 형상 (경계 그대로) 0.5 mm 판정'))
        put(dict(kind='frame', tag='final_cad', rec=rec, rho=study._b64((xf*255).astype(np.uint8)), T=study._q(Sg['T']), parts=parts))
        sl = lambda vv: {k: round(vv[k], 2) for k in ('skin', 'tmax', 'batt', 'outer', 'side_out', 't_um')}
        fr = R.get('fine', {}).get('opt') or R.get('opt_transfer') or {}
        R['cad'] = dict(r_c=R_C, min_len=MIN_L, faces=faces, pick=best['why'],
                        coarse=dict(evals=sum(r['evals'] for r in res), seconds=round(t1, 1), starts=[dict(why=r['why'], J=round(r['J'], 2), evals=r['evals'], skin=round(r['S']['skin'], 2), tmax=round(r['S']['tmax'], 2)) for r in res], fine_check=sl(vc)),
                        fine=dict(iters=len(g['hist']) - 1, seconds=round(t2, 1), start=g['hist'][0], end=g['hist'][-1], verify=sl(vg), used=bool(use_g)),
                        seconds=round(time.time() - t0, 1), evals=sum(r['evals'] for r in res), free={k: fr.get(k) for k in ('skin', 'tmax', 'batt', 't_um')}, **v)
        # 착용 균형 (0.5 mm): 특허 구조 · 최적 설계
        W1_, c1 = BL.com(Mf, lay, xf, v['t_um']*1e-3); GM.set_shape(); Mp = MD.Model(0.5); pbp = OP.Problem(Mp); rp = OP.patent_sheet(pbp, 12, 72).astype(float)
        W0, c0 = BL.com(Mp, pbp.lay, rp, OP.t_for_mass(Mp, rp))
        R['balance'] = dict(patent=BL.loads(W0, c0), opt=BL.loads(W1_, c1), support=dict(nose_y=BL.Y_NOSE, ear_x=BL.X_EAR, ear_y=BL.Y_EAR))
        return out_ev
    finally:
        OP.CU_G, OP.T_BATT, OP.W_ALL = old; GM.set_shape()

def postprocess2(memo_path, backup_path=None):
    """저장 기록용: 자유 형상 0.5 mm 다듬기 프레임을 빼고 ② 제조 CAD → ③ 정밀 검증 사건을 0.5 mm 장면 뒤에 끼워 넣는다."""
    Mm = json.load(open(backup_path or memo_path, encoding='utf-8')); ev = Mm['events']; R = Mm['result']
    ev[:] = [e for e in ev if not (e.get('tag') in ('fine', 'final', 'final_mfg', 'cad', 'cad_fine', 'final_cad') or e.get('kind') == 'sheet'
                                   or (e.get('kind') == 'stage' and e.get('stage') in ('fine', 'mfg', 'cad', 'cad_fine')))]
    sc = [e for e in ev if e['kind'] == 'scene'][-1]
    new = stage(ev, R)
    fr = [e for e in new if e.get('tag') == 'cad']
    if len(fr) > 40:                                        # 저장 기록은 1 mm 탐색 프레임을 40 개로 줄임 (재생 시간)
        keep = set(int(i) for i in np.linspace(0, len(fr) - 1, 40)); keep_ids = {id(fr[k]) for k in keep}
        par = fr[0].get('parts'); new = [e for e in new if e.get('tag') != 'cad' or id(e) in keep_ids]
        nf = next(e for e in new if e.get('tag') == 'cad'); nf['parts'] = par
    i = next(k for k, e in enumerate(ev) if e is sc) + 1
    ev[i:i] = new
    with open(memo_path, 'w', encoding='utf-8') as f:
        json.dump(Mm, f, ensure_ascii=False)
    return R['cad']

if __name__ == '__main__':
    import sys
    print(json.dumps(postprocess2(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else None), ensure_ascii=False, indent=1))

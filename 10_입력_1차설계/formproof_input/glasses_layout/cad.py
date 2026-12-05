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
FACES = [(s, f) for s in (-1, 1) for f in ('in', 'out', 'top', 'bot')]
FACE_KO = {'in': '머리 쪽 벽', 'out': '바깥 벽', 'top': '윗벽', 'bot': '아랫벽'}

def face_of(M):
    """벽 칸 → (옆, 벽면) 번호, 벽면 좌표 (y, z)."""
    from . import geom as GM
    X, Y, Z = M.Xo[M.wcell], M.Yo[M.wcell], M.Zo[M.wcell]
    dpw = M.dp[M.occ][M.wcell]
    _, _, zb = GM.path(Y); zc = (GM.TOP + zb)/2
    kind = np.where(dpw < -1.5, 0, np.where(dpw > 1.5, 1, np.where(Z > zc, 2, 3)))
    fid = np.where(np.sign(X) < 0, 0, 4) + kind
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
    M = pb.M; zlo, zhi = float(Z.min()), float(Z.max()); ylo, yhi = float(Y.min()), float(Y.max())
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
    rec = dict(label=f'CAD 형상: 벽면별 둥근 직사각형 {len(faces)}장 (R {R_C:g} mm)', **{k: v[k] for k in ('skin', 'batt', 'cpu', 'tmax', 'outer', 'board', 'proj')}, t_um=v['t_um'])
    i = next(k for k, e in enumerate(ev) if e.get('tag') == 'final') + 1
    new = [dict(kind='stage', stage='cad', note=f'구리 시트 CAD 형상 탐색: 벽면별 둥근 직사각형 (y0 · y1 · z0 · z1, R {R_C:g} mm) — 출발점 2 개, 3D 열계산 {sum(r["evals"] for r in res)}회')]
    new += fr_keep
    new.append(dict(kind='frame', tag='final_cad', rec=rec, rho=study._b64((xf*255).astype(np.uint8)), T=study._q(S['T']), parts=fin.get('parts')))
    ev[i:i] = new
    R['cad'] = dict(r_c=R_C, min_len=MIN_L, faces=faces, starts=[dict(why=r['why'], J=round(r['J'], 2), evals=r['evals'], skin=round(r['S']['skin'], 2), tmax=round(r['S']['tmax'], 2)) for r in res],
                    pick=best['why'], evals=sum(r['evals'] for r in res), seconds=round(time.time() - t0, 1),
                    free=dict(skin=R['fine']['opt']['skin'], tmax=R['fine']['opt']['tmax'], batt=R['fine']['opt']['batt'], t_um=R['fine']['opt']['t_um']), **v)
    OP.CU_G, OP.T_BATT, OP.W_ALL = old; GM.set_shape()
    with open(memo_path, 'w', encoding='utf-8') as f:
        json.dump(Mm, f, ensure_ascii=False)
    return R['cad']

if __name__ == '__main__':
    import sys
    print(json.dumps(postprocess(sys.argv[1]), ensure_ascii=False, indent=1))

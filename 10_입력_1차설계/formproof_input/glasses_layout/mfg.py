"""구리 시트 제작 가능 형상 정리 (미분 최적화 결과 → 실제로 자를 수 있는 모양).
최적화 결과는 0.5 mm 칸 단위 0/1 이라 가장자리가 톱니 · 가는 가지 · 작은 섬 · 작은 구멍이 남음.
규칙 (가정, 얇은 구리 포일 레이저 · 프레스 절단 기준):
  ① 최소 폭 2 × R_MIN: 열림(침식 → 팽창)으로 가는 가지 · 톱니 제거, 닫힘(팽창 → 침식)으로 좁은 틈 · 홈 메움
  ② 넓이 A_MIN 보다 작은 섬 제거, 작은 구멍 메움
  ③ 경계를 반경 R_SM 평균 후 0.5 로 다시 잘라 매끈하게
같은 구리 질량(0.4 g)을 유지 — 넓이가 바뀌면 두께가 바뀜. 정리 후 0.5 mm 정밀 계산으로 다시 판정."""
import numpy as np
from scipy.spatial import cKDTree
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components

R_MIN, A_MIN, R_SM = 1.0, 12.0, 1.0      # mm, mm², mm (가정)

def _graph(P, r):
    tr = cKDTree(P); pairs = tr.query_pairs(r, output_type='ndarray'); n = len(P)
    i = np.concatenate([pairs[:, 0], pairs[:, 1], np.arange(n)]); j = np.concatenate([pairs[:, 1], pairs[:, 0], np.arange(n)])
    return coo_matrix((np.ones(len(i)), (i, j)), shape=(n, n)).tocsr()

def clean(P, on, h, side=None):
    """P: 벽 칸 좌표 (n×3), on: bool (시트 있음). side: 같은 벽면끼리만 이웃 (머리 쪽 · 바깥 · 위아래가 모서리로 이어지지 않게)."""
    Ar = _graph(P, R_MIN + 1e-6); deg = np.asarray(Ar.sum(1)).ravel()
    def erode(x): return np.asarray(Ar @ x.astype(float)).ravel() >= deg - 0.5
    def dilate(x): return np.asarray(Ar @ x.astype(float)).ravel() > 0.5
    x = on.copy()
    x = dilate(erode(x))            # 열림: 가는 가지 · 톱니
    x = erode(dilate(x))            # 닫힘: 좁은 틈 · 홈
    Ac = _graph(P, h*1.01*np.sqrt(2))
    area = h*h
    for val in (True, False):       # 작은 섬 제거 / 작은 구멍 메움
        idx = np.where(x == val)[0]
        if not len(idx): continue
        sub = Ac[idx][:, idx]; nc, lab = connected_components(sub, directed=False)
        cnt = np.bincount(lab, minlength=nc)
        small = cnt[lab]*area < A_MIN
        x[idx[small]] = not val
    As = _graph(P, R_SM + 1e-6); ds = np.asarray(As.sum(1)).ravel()
    x = np.asarray(As @ x.astype(float)).ravel()/ds >= 0.5
    return x

def stats(P, on, h):
    Ac = _graph(P, h*1.01*np.sqrt(2)); idx = np.where(on)[0]
    if not len(idx): return dict(pieces=0, area_mm2=0.0, holes=0)
    nc, lab = connected_components(Ac[idx][:, idx], directed=False)
    off = np.where(~on)[0]; nh, labh = connected_components(Ac[off][:, off], directed=False)
    return dict(pieces=int(nc), area_mm2=round(float(on.sum()*h*h), 1), min_piece_mm2=round(float(np.bincount(lab).min()*h*h), 1))

def postprocess(memo_path):
    """저장된 최적화 기록에 '제작 형상 정리' 단계를 덧붙임 (같은 형상 · 배치 · 0.5 mm 격자에서 다시 판정)."""
    import json, base64, time
    from . import geom as GM, model as MD, opt as OP, study, patent as PA
    M = json.load(open(memo_path, encoding='utf-8')); ev = M['events']; R = M['result']
    ev[:] = [e for e in ev if not (e.get('tag') == 'final_mfg' or (e.get('kind') == 'stage' and e.get('stage') == 'mfg'))]
    p = PA.params(R['params'])
    old = (OP.CU_G,); OP.CU_G = p['cu_g']
    t0 = time.time()
    op = R['opt']; GM.set_shape(op['shape']); Mf = MD.Model(0.5, swap=op['swap'])
    sc = [e for e in ev if e['kind'] == 'scene'][-1]; fin = next(e for e in ev if e.get('tag') == 'final')
    rho = np.frombuffer(base64.b64decode(fin['rho']), np.uint8)[:len(Mf.wcell)]/255.0 > 0.5
    P = np.stack([Mf.Xo[Mf.wcell], Mf.Yo[Mf.wcell], Mf.Zo[Mf.wcell]], 1)
    s0 = stats(P, rho, Mf.h)
    x = clean(P, rho, Mf.h)
    s1 = stats(P, x, Mf.h)
    v, S = OP.verify(Mf, op['lay'], x.astype(float))
    study._TC[0] = np.frombuffer(base64.b64decode(sc['tcells']), np.uint32)
    rec = dict(label=f'제작 형상 정리 (최소 폭 {2*R_MIN:g} mm · 조각 ≥ {A_MIN:g} mm²)', **{k: v[k] for k in ('skin', 'batt', 'cpu', 'tmax', 'outer', 'board', 'proj')}, t_um=v['t_um'])
    i = next(k for k, e in enumerate(ev) if e.get('tag') == 'final') + 1
    ev.insert(i, dict(kind='stage', stage='mfg', note=f'구리 시트 제작 형상 정리: 최소 폭 {2*R_MIN:g} mm · 작은 조각 · 구멍 정리 → 0.5 mm 정밀 계산'))
    ev.insert(i + 1, dict(kind='frame', tag='final_mfg', rec=rec, rho=study._b64((x*255).astype(np.uint8)), T=study._q(S['T']), parts=fin.get('parts')))
    # 화면용 시트 곡면: 0.5 mm 장면의 시트를 줄이지 않은 조밀한 곡면으로 (구리가 놓일 수 있는 곳 둘레만) — 잘린 경계가 삼각형 크기에 끌려 톱니처럼 보이지 않게
    import trimesh
    on_any = x.copy()
    for e in ev:
        if e.get('kind') == 'frame' and e.get('tag') in ('fine', 'final'):
            on_any |= np.frombuffer(base64.b64decode(e['rho']), np.uint8)[:len(P)] > 60
    dm = GM.cavity_mesh(0.4)
    tr = cKDTree(P[on_any]); dv, _ = tr.query(dm.vertices, distance_upper_bound=3.0)
    keep = np.isfinite(dv)[dm.faces].all(1)
    sm = trimesh.Trimesh(dm.vertices, dm.faces[keep], process=True); sm.remove_unreferenced_vertices()
    d, j = cKDTree(P).query(sm.vertices)
    vi = np.where(d < 1.2*Mf.h, j, -1).astype(np.int32)
    sm.vertices = sm.vertices - sm.vertex_normals*0.15
    sc['sheet'] = study._mesh_dict(sm); sc['sheet_vi'] = study._b64(vi); sc['sheet_dense'] = True
    R['mfg'] = dict(rule=dict(r_min=R_MIN, a_min=A_MIN, r_smooth=R_SM, note='얇은 구리 포일 레이저 · 프레스 절단 기준 (가정)'),
                    before=dict(**s0, **{k: R['fine']['opt'][k] for k in ('skin', 'tmax', 'batt', 't_um')}), after=dict(**s1), seconds=round(time.time() - t0, 1), **v)
    OP.CU_G = old[0]; GM.set_shape()
    with open(memo_path, 'w', encoding='utf-8') as f:
        json.dump(M, f, ensure_ascii=False)
    return R['mfg']

if __name__ == '__main__':
    import sys, json
    print(json.dumps(postprocess(sys.argv[1]), ensure_ascii=False, indent=1))

"""GUI 단계: 특허 입력 → 도면에서 3D 형상 → 부품표 → 물리 판정(시트 없음 · 특허 구조) → adjoint 최적화(프레임 전송) → 정밀 판정 → 결과.
모든 계산은 이 모듈에서 실제로 돈다. 같은 입력의 결과는 저장해 두고 다시 보기(재생)로 보여 줄 수 있다 (화면에 '저장된 계산 재생' 표시)."""
import os, json, time, base64, hashlib, numpy as np
from . import geom as GM, parts as PT, model as MD, opt as OP, head as HD

HERE = os.path.dirname(os.path.abspath(__file__))
ASSET = os.path.join(HERE, 'assets', 'scene_v1.json')
SYM = True    # 좌우 다리 같은 형상 — v6 비교: 대칭 37.25 °C · 비대칭 37.42 °C (비대칭은 탐색 공간만 넓고 더 나은 답을 못 찾음, 프로젝터 +1.9 °C)
VERSION = 'glasses-layout-v7' + ('-sym' if SYM else '')   # v7: 무게 ≤ 특허 · 착용 균형 ≤ 특허 제약 추가 (v6 기록 유지)
T_LO, T_HI = 25.0, 50.0
PATENT = dict(no='US 12,265,226 B2', title='Augmented reality display system (Vuzix)', date='2025-04-01',
              figs=['FIG. 3 평면도 (부품 배치)', 'FIG. 4 측면도', 'FIG. 5 정면도'],
              facts=['왼쪽 다리 32: 프로세서 54 · 회로 기판 62 · 배터리 60 · 방열판 310 (312 기판→벽, 314 기판→배터리, 316 단열재, 318 배터리→벽)',
                     '오른쪽 다리 30: 프로젝터 70 · 터치 패드 72 · 회로 기판 64',
                     '뒤쪽 34 · 36: 배터리 50 · 56, 진동 소자 52 · 58, 힌지 40 · 42 (다리 가운데)',
                     '앞 테: 도파로 모듈 80 · 82, 카메라 12'])
DIMS = [('앞 테 너비', '153 mm', '가정 (마네킹 머리에 맞춤)'), ('앞 하우징 길이', '69 mm', 'FIG. 3 비율'), ('하우징 너비', '8.5 mm', 'FIG. 3 비율'),
        ('하우징 높이', '20 mm', 'FIG. 4 비율'), ('힌지 위치 (앞에서)', '84 mm', 'FIG. 3 비율'), ('힌지 뒤 목 높이', '6.5 mm', 'FIG. 4 비율'),
        ('뒤 배터리 칸 높이', '19 mm', 'FIG. 4 비율'), ('앞 테 높이', '42 mm', 'FIG. 4 · 5 비율'), ('하우징 벽 두께', '1.0 mm', '가정')]

def _b64(a):
    return base64.b64encode(np.ascontiguousarray(a).tobytes()).decode()

def _mesh_dict(m, nd=2):
    return dict(v=_b64(np.asarray(m.vertices, np.float32)), f=_b64(np.asarray(m.faces, np.uint32)))

def _decimate(m, faces):
    try:
        import fast_simplification as fs
        v, f = fs.simplify(np.asarray(m.vertices, np.float32), np.asarray(m.faces, np.int64), target_reduction=max(0.0, 1 - faces/len(m.faces)))
        import trimesh
        d = trimesh.Trimesh(v, f, process=False)
        if d.volume < 0: d.invert()
        return d
    except ImportError:
        return m

def static_parts():
    """움직이지 않는 부품 + 겉모양 부속 (힌지 · 도파로 표시 영역 · 터치 패드 · 코 받침)."""
    import trimesh
    out = []
    for n, p in PT.PARTS.items():
        if n in OP.MOVE or n == 'cpu': continue
        out.append(dict(name=n, ko=p['ko'], color=p['color'], **_mesh_dict(PT.part_mesh(p))))
    c = PT.FRONT_PARTS['camera']
    cam = trimesh.creation.cylinder(radius=2.6, height=3.0, sections=24); cam.apply_transform(trimesh.transformations.rotation_matrix(np.pi/2, (1, 0, 0)))
    cam.apply_translation((c['c'][0], c['c'][1] - 2.2, c['c'][2]))
    out.append(dict(name='camera', ko=c['ko'], color='#0d0f12', **_mesh_dict(cam)))
    for s in (1, -1):                                          # 힌지 40 · 42
        yh = max(84.0, GM.y_end(s) + 12); xc, hw, zb = GM.path(yh, s)
        h = trimesh.creation.cylinder(radius=1.5, height=7.0, sections=20); h.apply_translation((s*(xc + hw + 0.3), yh, 10.8))
        out.append(dict(name=f'hinge{"40" if s > 0 else "42"}', ko='힌지 (40)' if s > 0 else '힌지 (42)', color='#9aa3ad', **_mesh_dict(h)))
        if s < 0:                                              # 영상은 오른쪽 눈만 (본문: 프로젝션 장치 70 은 오른쪽 다리에 하나)
            continue
        # 도파로 영상 영역 (80): 오른쪽 렌즈 위쪽 바깥
        from .sdf import mesh as sm, rbox
        def wg(P, s=s):
            x, y, z = P[..., 0], P[..., 1], P[..., 2]
            w = y - GM._sag(x)
            return np.maximum(rbox(np.stack([x, z], -1), (s*40.0, 3.5), (19.0, 7.0), 2.0), np.abs(w - 1.6) - 0.35)
        m = sm(wg, (s*40 - 22, -1, -6), (s*40 + 22, 10, 13), 0.35, smooth=2)
        out.append(dict(name='wg80', ko='도파로 영상 영역 (오른쪽 눈)', color='#3c5c86', **_mesh_dict(m)))
    tp = dict(side=1, y=(26, 70), lat='out', th=0.25, z=(1, 10), color='#5a6472')   # 터치 패드 72 (바깥 면)
    def tp_lat(p, y): _, hw, _ = GM.path(y, 1); return hw, hw + 0.25
    old = PT.lat_range; PT.lat_range = lambda p, y: tp_lat(p, y) if p is tp else old(p, y)
    try:
        out.append(dict(name='touch72', ko='터치 패드 (72)', color=tp['color'], **_mesh_dict(PT.part_mesh(tp))))
    finally:
        PT.lat_range = old
    return out

def moving_parts(lay, swap=False):
    P = PT.placed(lay, swap=swap)
    return [dict(name=n, ko=P[n]['ko'], color=P[n]['color'], **_mesh_dict(PT.part_mesh(P[n]))) for n in ('board', 'cpu', 'cell60', 'board64')]

def al_shape(rnd, pick):
    """① 물리 AI 라운드의 가장 좋은 후보 (실제 3D 열계산한 것) 를 화면에 그릴 자료: 그 형상의 하우징 메시 · 온도 · 부품.
    값(rec)은 그 후보의 실제 계산값 (표준 구리 시트, 1 mm) — 탐색 중에도 형상 · 성능이 라운드마다 바뀌는 것을 보여 줌."""
    from scipy.spatial import cKDTree
    from pypardiso import spsolve
    from . import ai as AI
    x = pick['x']; sh = {k_: x[k_] for k_ in AI.SHP if k_ in x}; sw = bool(round(x.get('swap', 0)))
    GM.set_shape(sh); lay = AI.place(x)
    M = MD.Model(1.0, swap=sw); k, q, own = M.materials(lay)
    r = AI.sheet_std(M); t = OP.CU_G/(r.sum()*M.h**2*MD.CU_DENS)
    T = MD.T_AMB + spsolve(M.assemble(k, M.sheet_g(r, t, OP.P_SIMP), own), M.rhs(q))
    frame = _decimate(GM.frame_mesh(0.5), 24000)
    shell = np.where(M.kind[M.occ] != 2)[0]
    _, j = cKDTree(np.stack([M.Xo[shell], M.Yo[shell], M.Zo[shell]], 1)).query(frame.vertices)
    tc = np.unique(shell[j]); Tq = np.clip((T[tc] - T_LO)/(T_HI - T_LO)*255, 0, 255).astype(np.uint8)
    rl = pick['real']
    rec = dict(skin=rl['skin'], tmax=rl['tmax'], cpu=rl['tmax'], batt=rl['batt'], side_out=rl.get('side'), mass=rl['mass'],
               outer=float(T[M.outer_cells].max()), proj=float(T[own == 'proj'].max()) if (own == 'proj').any() else None)
    return dict(kind='al_shape', round=rnd, frame=_mesh_dict(frame), frame_vi=_b64(np.searchsorted(tc, shell[j]).astype(np.uint32)), T=_b64(Tq),
                parts=[p_ for p_ in static_parts() if not p_['name'].startswith('wg')], mparts=moving_parts(lay, sw),   # 도파로(wg)는 화면이 안 그림 shape={k_: round(v_, 3) for k_, v_ in sh.items()}, swap=sw,
                lay={k_: round(v_, 1) for k_, v_ in lay.items()}, rec={k_: (round(float(v_), 2) if v_ is not None else None) for k_, v_ in rec.items()})

def best_pick(picks):
    ok = [p_ for p_ in picks if p_.get('ok')]
    return min(ok, key=lambda p_: p_['real']['skin'] + 0.5*p_['real']['tmax']) if ok else None

def build_assets(M):
    os.makedirs(os.path.dirname(ASSET), exist_ok=True)
    head = _decimate(HD.head_mesh(), 36000)
    frame = _decimate(GM.frame_mesh(0.5), 60000)
    lens = _decimate(GM.lens_mesh(0.5), 8000)
    # 화면 메시 꼭짓점 → 가장 가까운 껍데기 칸 (온도 색칠)
    from scipy.spatial import cKDTree
    shell = np.where(M.kind[M.occ] != 2)[0]
    tr = cKDTree(np.stack([M.Xo[shell], M.Yo[shell], M.Zo[shell]], 1))
    _, j = tr.query(frame.vertices)
    A = dict(version=VERSION, h=M.h, head=_mesh_dict(head), frame=_mesh_dict(frame), lens=_mesh_dict(lens),
             tcells=_b64(np.unique(shell[j]).astype(np.uint32)), frame_vi=_b64(np.searchsorted(np.unique(shell[j]), shell[j]).astype(np.uint32)),
             parts=static_parts(), **sheet_assets(M),
             wall=_b64(np.stack([M.Xo[M.wcell], M.Yo[M.wcell], M.Zo[M.wcell]], 1).astype(np.float32)), n_wall=int(len(M.wcell)),
             n_cell=int(M.n), patent=PATENT, dims=DIMS,
             part_table=[dict(name=n, ko=p['ko'], g=p['g'], W=p['W'], side='왼쪽' if p['side'] < 0 else '오른쪽', y=list(p['y']),
                              move=n in OP.MOVE) for n, p in PT.PARTS.items()] + [dict(name='camera', ko=PT.FRONT_PARTS['camera']['ko'], g=1.0, W=0.05, side='앞 테', y=[0, 6], move=False)],
             tlim=[T_LO, T_HI], product=__import__('formproof_input.glasses_layout.patent', fromlist=['PRODUCT']).PRODUCT)
    with open(ASSET, 'w', encoding='utf-8') as f:
        json.dump(A, f, ensure_ascii=False)
    return A

def assets(M=None):
    if os.path.exists(ASSET):
        with open(ASSET, encoding='utf-8') as f:
            A = json.load(f)
        if A.get('version') == VERSION:
            return A
    return build_assets(M or MD.Model(1.0))

_TC = [None]
def _q(T):
    if _TC[0] is None:
        _TC[0] = np.frombuffer(base64.b64decode(assets()['tcells']), np.uint32)
    return _b64(np.clip((T[_TC[0]] - T_LO)/(T_HI - T_LO)*255, 0, 255).astype(np.uint8))

def PA_key(p):
    from . import patent as PA
    return PA.key(p)

def sheet_assets(M):
    """시트 표시용 곡면: 하우징 안쪽 면 메시 + 꼭짓점마다 가장 가까운 시트 후보 칸 (멀면 -1)."""
    from scipy.spatial import cKDTree
    sm = _decimate(GM.cavity_mesh(0.4), 40000)
    d, j = cKDTree(np.stack([M.Xo[M.wcell], M.Yo[M.wcell], M.Zo[M.wcell]], 1)).query(sm.vertices)
    vi = np.where(d < 1.2*M.h, j, -1).astype(np.int32)
    # 시트는 안쪽 면에서 0.25 mm 안으로 (하우징 벽과 겹쳐 깜빡이지 않게)
    sm.vertices -= sm.vertex_normals*0.15
    return dict(sheet=_mesh_dict(sm), sheet_vi=_b64(vi))

def scene_assets(M):
    """현재 형상의 화면 자료 (하우징 메시 · 온도 칸 연결 · 고정 부품 · 시트 후보 칸) — 형상이 바뀌면 GUI 로 보냄."""
    from scipy.spatial import cKDTree
    frame = _decimate(GM.frame_mesh(0.5), 60000)
    shell = np.where(M.kind[M.occ] != 2)[0]
    _, j = cKDTree(np.stack([M.Xo[shell], M.Yo[shell], M.Zo[shell]], 1)).query(frame.vertices)
    tc = np.unique(shell[j]); _TC[0] = tc
    return dict(frame=_mesh_dict(frame), tcells=_b64(tc.astype(np.uint32)), frame_vi=_b64(np.searchsorted(tc, shell[j]).astype(np.uint32)),
                parts=static_parts(), wall=_b64(np.stack([M.Xo[M.wcell], M.Yo[M.wcell], M.Zo[M.wcell]], 1).astype(np.float32)), n_wall=int(len(M.wcell)), h=M.h,
                **sheet_assets(M))

def run(on_event, iters=72, fine=True, params=None, initial=False):
    """on_event(dict) 로 단계 · 프레임을 보낸다. 끝나면 요약 dict 를 돌려준다.
    params: 설계 사양에서 고친 값 (프로세서 · 프로젝터 발열, 구리 질량, 배터리 한도). initial=True 면 특허 구조 판정까지만 (초기 설계 단계)."""
    from . import ai as _AI; _AI.set_sym(SYM)
    from . import patent as PA
    p = PA.params(params)
    old = (PT.PARTS['cpu']['W'], PT.PARTS['proj']['W'], OP.CU_G, OP.T_BATT, OP.W_ALL, OP.T_SIDE)
    PT.PARTS['cpu']['W'], PT.PARTS['proj']['W'], OP.CU_G, OP.T_BATT, OP.W_ALL = p['cpu_W'], p['proj_W'], p['cu_g'], p['t_batt'], p['w_all']
    OP.T_SIDE = p.get('t_side')
    try:
        return _run(on_event, iters, fine, p, initial)
    finally:
        PT.PARTS['cpu']['W'], PT.PARTS['proj']['W'], OP.CU_G, OP.T_BATT, OP.W_ALL, OP.T_SIDE = old
        GM.set_shape()

def _balance(M, lay, rho, t):
    from . import balance as BL
    W, c = BL.com(M, lay, rho, t); return BL.loads(W, c)

def _run(on_event, iters, fine, params, initial):
    t0 = time.time()
    EV = []; _emit = on_event
    def on_event(e):                                         # 사건을 모아 둠 (② 제조 CAD 단계가 앞 사건을 읽음)
        EV.append(e); _emit(e)
    on_event(dict(kind='stage', stage='3d', note='특허 도면 비율로 만든 3D 형상을 격자로 나누는 중 (1 mm)'))
    M = MD.Model(1.0); pb = OP.Problem(M)
    on_event(dict(kind='stage', stage='3d', note=f'격자 {M.n:,} 칸 · 방열 시트 후보 면 {len(M.wcell):,} 칸 · 머리 쪽 면 {len(M.contact_cells):,} 칸'))
    lay0 = dict(pb.lay)
    _TC[0] = None
    def frame(tag, rec, rho, S, lay, swap=False):
        on_event(dict(kind='frame', tag=tag, rec=rec, rho=_b64(np.clip(rho*255, 0, 255).astype(np.uint8)), T=_q(S['T']),
                      parts=moving_parts(lay, swap) if lay is not None else None))
    # ④ 물리 판정: 시트 없음 → 특허 구조 (범위 · 면 조합 훑기, 같은 구리 질량)
    z = np.zeros(len(M.wcell)); S = pb.solve(lay0, z, 0.05, adj=False)
    KEYS = ('skin', 'batt', 'cpu', 'tmax', 'outer', 'side_out', 'board', 'proj', 'skin_temple', 'J')
    base = {k_: round(S[k_], 2) for k_ in KEYS}
    frame('none', dict(label='시트 없음 (특허 배치)', **base), z, S, lay0)
    best = None; k = 0
    for y0 in (12, 20, 28):
        for y1 in (56, 64, 72):
            for faces in (('in', 'out'), ('in',), ('out',)):
                r = OP.patent_sheet(pb, y0, y1, faces=faces); t = OP.t_for_mass(M, r)
                if not (OP.T_MIN <= t <= OP.T_MAX): continue
                S = pb.solve(lay0, r, t, adj=False); k += 1
                rec = dict(label=f'특허 310 직사각형 {y0}–{y1} mm · {"머리 쪽+바깥" if len(faces) == 2 else ("머리 쪽" if faces[0] == "in" else "바깥")} 벽',
                           t_um=round(t*1e3, 1), i=k, **{k_: round(S[k_], 2) for k_ in KEYS})
                if best is None or S['J'] < best[0]['J']:
                    best = (rec, r, t, faces, (y0, y1))
                frame('patent_sweep', rec, r, S, None)
    prec, prho, pt, pfaces, prng = best
    S = pb.solve(lay0, prho, pt, adj=False)
    frame('patent', dict(prec, label='특허 구조 (같은 구리 질량에서 가장 좋은 범위)'), prho, S, lay0)
    if initial:
        return dict(version=VERSION, params=params, initial=True, none=base,
                    patent=dict(range=list(prng), faces=list(pfaces), t_um=prec['t_um'], mass=round(M.mass(OP.CU_G), 1), **{k_: prec[k_] for k_ in KEYS}),
                    balance=_balance(M, pb.lay, None, 0.0),
                    elapsed_s=round(time.time() - t0, 1))
    patent_rec = dict(range=list(prng), faces=list(pfaces), t_um=prec['t_um'], **{k_: prec[k_] for k_ in KEYS})
    mass0 = M.mass(OP.CU_G); mass_max = mass0 + params['mass_add']
    from . import balance as BL, ai as AI_
    W0_, c0_ = BL.com(M, lay0); L0_ = BL.loads(W0_, c0_)
    bal_lim = dict(nose=float(100*L0_['nose']/W0_), eard=float(abs(L0_['ear_l'] - L0_['ear_r']))) if params.get('bal_keep', 1) else dict(nose=None, eard=None)
    AI_.BAL.update(bal_lim); OP.BAL.update(bal_lim)
    out = dict(version=VERSION, params=params, patent=dict(patent_rec, mass=round(mass0, 1)), none=base, cu_g=OP.CU_G, iters=iters, mass_max=round(mass_max, 1), w_all=OP.W_ALL,
               bal_lim={k_: (round(v_, 2) if v_ is not None else None) for k_, v_ in bal_lim.items()})
    # ⑤-1 형상 · 배치 탐색 (물리 AI)
    from . import ai as AI
    on_event(dict(kind='stage', stage='ai', note='물리 AI: 형상 · 부품 배치 후보를 학습 데이터로 익혀 탐색'))
    fn = os.path.join(os.path.dirname(ASSET), f'ai_data_{VERSION}_{PA_key(params)}.json')
    if os.path.exists(fn):
        with open(fn, encoding='utf-8') as f:
            data = json.load(f)
        src = f'저장된 학습 데이터 {len(data)} 개 (같은 사양 값으로 미리 계산한 3D 열계산)'
    else:
        n_new = 800
        def on_s(i, x, y):
            if i % 20 == 19: on_event(dict(kind='stage', stage='ai', note=f'학습 데이터 계산 {i + 1} / {n_new} (3D 열계산)'))
        data = AI.dataset(n_new, on_sample=on_s)
        with open(fn, 'w', encoding='utf-8') as f:
            json.dump(data, f, default=float)
        src = f'방금 계산한 학습 데이터 {len(data)} 개'
    pts = [[round(d['y']['skin'] + OP.W_ALL*d['y']['tmax'], 2), round(d['y']['mass'], 2), round(d['y']['batt'], 2), int(d['x']['swap'])] for d in data if 'error' not in d['y']]
    on_event(dict(kind='ai_data', n=len(pts), pts=pts, src=src, patent=[prec['J'], round(mass0, 2)], mass_max=round(mass_max, 2), w_all=OP.W_ALL))
    ts = time.time(); sur = AI.Surrogate(data); t_train = round(time.time() - ts, 1)
    on_event(dict(kind='ai_model', test=sur.test, seconds=t_train, models=len(sur.models),
                  parity=[[round(float(a_), 2), round(float(b_), 2)] for a_, b_ in zip(sur.Yte[:, 0], sur.Pte[:, 0])]))
    # 능동 학습: 물리 AI 제안 → 실제 계산 → 재학습 (라운드마다), 파레토 = 실제 계산으로 확인된 점만
    ref = np.array([prec['skin'] + 1.0, prec['tmax'] + 1.0])
    D0, P0 = AI.real_points(data, mass_max, OP.T_BATT, OP.T_SIDE)
    on_event(dict(kind='al_start', ref=ref.round(2).tolist(), pts=P0.round(2).tolist(), patent=[prec['skin'], prec['tmax']],
                  front=P0[AI.front(P0)].round(2).tolist() if len(P0) else []))
    data = list(data)
    def on_round(rec):
        on_event(dict(kind='al_round', **{k_: v_ for k_, v_ in rec.items() if k_ != 'test'}, mae=rec['test']['mae'], r2=rec['test']['r2']))
        bp = best_pick(rec['picks'])
        if bp is not None:                                   # 이번 라운드 가장 좋은 후보의 형상 · 온도를 화면으로
            on_event(al_shape(rec['round'], bp))
    Fd, al_hist = AI.active_learning(data, mass_max, OP.T_BATT, ref, rounds=16, q=4, on_round=on_round, t_side=OP.T_SIDE)
    Fp = np.array([[d['y']['skin'], d['y']['tmax']] for d in Fd])
    on_event(dict(kind='pareto', front=[dict(skin=round(d['y']['skin'], 2), tmax=round(d['y']['tmax'], 2), mass=round(d['y']['mass'], 2), batt=round(d['y']['batt'], 2),
                                             al=d.get('al'), x={k_: round(v_, 3) for k_, v_ in d['x'].items()}) for d in Fd]))
    # 출발점 3 개: 목표값(머리 쪽 + w × 기기 최고) 최소 · 머리 쪽 최소 · 기기 최고 최소
    Jv = Fp[:, 0] + OP.W_ALL*Fp[:, 1]
    order = [int(np.argmin(Jv)), int(np.argmin(Fp[:, 0])), int(np.argmin(Fp[:, 1]))]
    for i in np.argsort(Jv):
        if len(set(order)) >= 3: break
        order.append(int(i))
    starts = list(dict.fromkeys(order))[:3]
    out['ai'] = dict(n_data0=len(pts), src=src, test=sur.test, rounds=[{k_: v_ for k_, v_ in r_.items() if k_ != 'test'} for r_ in al_hist], n_real_al=sum(len(r_['picks']) for r_ in al_hist),
                     front=[dict(skin=round(d['y']['skin'], 2), tmax=round(d['y']['tmax'], 2), mass=round(d['y']['mass'], 2)) for d in Fd],
                     starts=[dict(skin=round(float(Fp[i, 0]), 2), tmax=round(float(Fp[i, 1]), 2), why=w_) for i, w_ in zip(starts, ['목표값 최소', '머리 쪽 최소', '기기 최고 최소'])])
    # ⑤-2 출발점마다 미분 최적화 (1 mm) → 가장 좋은 것
    runs = []
    for si, i in enumerate(starts):
        d = Fd[i]; shape = {k_: d['x'][k_] for k_ in AI.SHP}; swap = bool(d['x']['swap'])
        GM.set_shape(shape); Mk = MD.Model(1.0, swap=swap)
        on_event(dict(kind='stage', stage='opt', note=f'출발점 {si + 1} / {len(starts)}: adjoint 미분으로 시트 모양 · 부품 위치'))
        on_event(dict(kind='scene', **scene_assets(Mk), shape={k_: round(v_, 3) for k_, v_ in shape.items()}, swap=swap, start=si + 1))
        def onf(rec, rho, S2, si=si, swap=swap):
            if rec['it'] % 3 == 0 or rec['it'] == rec['iters']:
                frame('opt', dict(rec, start=si + 1), rho, S2, rec['lay'], swap)
        Rk = OP.run(Mk, iters=iters, on_frame=onf, log=None, lay0=d['y']['lay'])
        rb = (Rk['rho'] > 0.5).astype(float); tb = OP.t_for_mass(Mk, rb); Sb = Rk['pb'].solve(Rk['lay'], rb, tb, adj=False)
        runs.append(dict(start=si + 1, why=out['ai']['starts'][si]['why'], shape=shape, swap=swap, lay=Rk['lay'], rho=Rk['rho'], M=Mk, J=Sb['J'],
                         res={k_: round(Sb[k_], 2) for k_ in KEYS}, mass=round(Mk.mass(OP.CU_G), 1)))
        on_event(dict(kind='start_done', start=si + 1, **{k_: round(Sb[k_], 2) for k_ in ('skin', 'tmax', 'batt', 'J')}))
    win = min(runs, key=lambda r_: r_['J'])
    out['starts'] = [dict(start=r_['start'], why=r_['why'], shape={k_: round(v_, 3) for k_, v_ in r_['shape'].items()}, swap=r_['swap'], mass=r_['mass'], **r_['res']) for r_ in runs]
    shape, swap, opt_lay, M2 = win['shape'], win['swap'], win['lay'], win['M']
    rho_c = (win['rho'] > 0.5).astype(float)
    out['opt_coarse'] = dict(start=win['start'], **win['res'])
    # ② 제조 CAD → ③ 정밀 검증 (cad.stage): 0.5 mm 장면을 보내고, 1 mm 자유 형상은 출발점으로만 씀 (자유 형상 0.5 mm 다듬기 없음)
    GM.set_shape(shape); Mf2 = MD.Model(0.5, swap=swap)
    on_event(dict(kind='scene', **scene_assets(Mf2), shape={k_: round(v_, 3) for k_, v_ in shape.items()}, swap=swap, fine=True))
    vtr, _ = OP.verify(Mf2, opt_lay, OP.transfer(M2, rho_c, Mf2))           # 1 mm 자유 형상을 0.5 mm 로 옮겨 판정 (참고)
    vopt = vtr; rho_f = OP.transfer(M2, rho_c, Mf2)
    out['opt_binary'] = dict(**vopt); out['opt_transfer'] = vtr
    out['opt'] = dict(lay=opt_lay, shape=shape, swap=swap, mass=win['mass'], start=win['start'], **{k_: vopt[k_] for k_ in ('skin', 'batt', 'cpu', 'tmax', 't_um')})
    from . import cad as CD
    _TCsave = _TC[0]
    CD.stage(EV, out, emit=on_event)
    # 제조 가능성 최종 확인 (부품끼리 틈 ≥ 0.3 mm · 하우징 안) — 특허 배치와 최종 설계 둘 다
    GM.set_shape(); mp = PT.check(PT.placed({}))
    GM.set_shape(shape); mo = PT.check(PT.placed(opt_lay, swap=swap))
    out['mfg'] = dict(clr=PT.CLR, patent={k_: (float(v_) if isinstance(v_, (float, np.floating)) else v_) for k_, v_ in mp.items()},
                      opt={k_: (float(v_) if isinstance(v_, (float, np.floating)) else v_) for k_, v_ in mo.items()})
    on_event(dict(kind='stage', stage='mfg', note=f"제조 가능성: 부품 사이 최소 틈 {mo['gap']:.2f} mm (기준 ≥ {PT.CLR} mm) · 하우징 여유 {mo['wall']:+.2f} mm → {'통과' if mo['ok'] else '불통과'}"))
    _TC[0] = _TCsave
    GM.set_shape(shape)
    sd = np.sign(Mf2.Xo[Mf2.wcell]); dpw = Mf2.dp[Mf2.occ][Mf2.wcell]; on = rho_f > 0.5
    out['sheet_where'] = [dict(side='왼쪽' if s_ < 0 else '오른쪽', face=nm, cells=int((on & (sd == s_) & mm).sum()))
                          for s_ in (-1, 1) for nm, mm in (('머리 쪽 벽', dpw < -1.5), ('바깥 벽', dpw > 1.5), ('위 · 아래 벽', np.abs(dpw) <= 1.5))]
    # ⑥-2 비교 (형상은 특허 그대로) + 정밀 판정
    on_event(dict(kind='stage', stage='verify', note='비교용: 형상은 특허 그대로 두고 배치 · 시트만 미분 최적화 → 0.5 mm 정밀 판정'))
    GM.set_shape(); M1 = MD.Model(1.0)
    R1 = OP.run(M1, iters=iters, on_frame=None, log=None)
    r1 = (R1['rho'] > 0.5).astype(float); t1 = OP.t_for_mass(M1, r1); S1 = R1['pb'].solve(R1['lay'], r1, t1, adj=False)
    out['same_shape'] = dict(lay=R1['lay'], **{k_: round(S1[k_], 2) for k_ in KEYS})
    if fine:
        v = {}
        Mf = MD.Model(0.5)
        v['none'] = OP.verify(Mf, lay0, np.zeros(len(Mf.wcell)))[0]
        v['patent'] = OP.verify(Mf, lay0, OP.transfer(M, prho, Mf))[0]
        v['same_shape'] = OP.verify(Mf, R1['lay'], OP.transfer(M1, r1, Mf))[0]
        v['opt'] = vopt; v['opt_transfer'] = vtr
        out['fine'] = dict(h=0.5, cells=int(Mf.n), **v)
    GM.set_shape()
    out['elapsed_s'] = round(time.time() - t0, 1)
    return out

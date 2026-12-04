"""GUI 단계: 특허 입력 → 도면에서 3D 형상 → 부품표 → 물리 판정(시트 없음 · 특허 구조) → adjoint 최적화(프레임 전송) → 정밀 판정 → 결과.
모든 계산은 이 모듈에서 실제로 돈다. 같은 입력의 결과는 저장해 두고 다시 보기(재생)로 보여 줄 수 있다 (화면에 '저장된 계산 재생' 표시)."""
import os, json, time, base64, hashlib, numpy as np
from . import geom as GM, parts as PT, model as MD, opt as OP, head as HD

HERE = os.path.dirname(os.path.abspath(__file__))
ASSET = os.path.join(HERE, 'assets', 'scene_v1.json')
VERSION = 'glasses-layout-v1d'
T_LO, T_HI = 25.0, 46.0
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
        xc, hw, zb = GM.path(84.0)
        h = trimesh.creation.cylinder(radius=1.5, height=7.0, sections=20); h.apply_translation((s*(xc + hw + 0.3), 84.0, 10.8))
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
    def tp_lat(p, y): _, hw, _ = GM.path(y); return hw, hw + 0.25
    old = PT.lat_range; PT.lat_range = lambda p, y: tp_lat(p, y) if p is tp else old(p, y)
    try:
        out.append(dict(name='touch72', ko='터치 패드 (72)', color=tp['color'], **_mesh_dict(PT.part_mesh(tp))))
    finally:
        PT.lat_range = old
    return out

def moving_parts(lay):
    P = PT.placed(lay)
    return [dict(name=n, ko=P[n]['ko'], color=P[n]['color'], **_mesh_dict(PT.part_mesh(P[n]))) for n in ('board', 'cpu', 'cell60')]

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
             parts=static_parts(),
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

def run(on_event, iters=72, fine=True, params=None, initial=False):
    """on_event(dict) 로 단계 · 프레임을 보낸다. 끝나면 요약 dict 를 돌려준다.
    params: 설계 사양에서 고친 값 (프로세서 · 프로젝터 발열, 구리 질량, 배터리 한도). initial=True 면 특허 구조 판정까지만 (초기 설계 단계)."""
    from . import patent as PA
    p = PA.params(params)
    old = (PT.PARTS['cpu']['W'], PT.PARTS['proj']['W'], OP.CU_G, OP.T_BATT)
    PT.PARTS['cpu']['W'], PT.PARTS['proj']['W'], OP.CU_G, OP.T_BATT = p['cpu_W'], p['proj_W'], p['cu_g'], p['t_batt']
    try:
        return _run(on_event, iters, fine, p, initial)
    finally:
        PT.PARTS['cpu']['W'], PT.PARTS['proj']['W'], OP.CU_G, OP.T_BATT = old

def _run(on_event, iters, fine, params, initial):
    t0 = time.time()
    on_event(dict(kind='stage', stage='3d', note='특허 도면 비율로 만든 3D 형상을 격자로 나누는 중 (1 mm)'))
    M = MD.Model(1.0); pb = OP.Problem(M)
    on_event(dict(kind='stage', stage='3d', note=f'격자 {M.n:,} 칸 · 방열 시트 후보 면 {len(M.wcell):,} 칸 · 머리 쪽 면 {len(M.contact_cells):,} 칸'))
    lay0 = dict(pb.lay)
    def frame(tag, rec, rho, S, lay):
        on_event(dict(kind='frame', tag=tag, rec=rec, rho=_b64(np.clip(rho*255, 0, 255).astype(np.uint8)), T=_q(S['T']),
                      parts=moving_parts(lay) if lay is not None else None))
    # ④ 물리 판정: 시트 없음 → 특허 구조 (범위 · 면 조합 훑기, 같은 구리 질량)
    z = np.zeros(len(M.wcell)); S = pb.solve(lay0, z, 0.05, adj=False)
    base = dict(skin=round(S['skin'], 2), batt=round(S['batt'], 2), cpu=round(S['cpu'], 2))
    frame('none', dict(label='시트 없음 (특허 배치)', **base), z, S, lay0)
    best = None; k = 0
    for y0 in (12, 20, 28):
        for y1 in (62, 70, 78):
            for faces in (('in', 'out'), ('in',), ('out',)):
                r = OP.patent_sheet(pb, y0, y1, faces=faces); t = OP.t_for_mass(M, r)
                if not (OP.T_MIN <= t <= OP.T_MAX): continue
                S = pb.solve(lay0, r, t, adj=False); k += 1
                rec = dict(label=f'특허 310 직사각형 {y0}–{y1} mm · {"머리 쪽+바깥" if len(faces) == 2 else ("머리 쪽" if faces[0] == "in" else "바깥")} 벽', skin=round(S['skin'], 2),
                           batt=round(S['batt'], 2), cpu=round(S['cpu'], 2), t_um=round(t*1e3, 1), i=k)
                if best is None or S['skin'] < best[0]['skin']:
                    best = (rec, r, t, faces, (y0, y1))
                frame('patent_sweep', rec, r, S, None)
    prec, prho, pt, pfaces, prng = best
    S = pb.solve(lay0, prho, pt, adj=False)
    frame('patent', dict(prec, label='특허 구조 (같은 구리 질량에서 가장 좋은 범위)'), prho, S, lay0)
    if initial:
        return dict(version=VERSION, params=params, initial=True, none=base,
                    patent=dict(range=list(prng), faces=list(pfaces), **{k_: prec[k_] for k_ in ('skin', 'batt', 'cpu', 't_um')}),
                    elapsed_s=round(time.time() - t0, 1))
    # ⑤ 최적화
    on_event(dict(kind='stage', stage='opt', note='adjoint 미분으로 시트 모양 · 부품 위치를 함께 찾는 중'))
    def onf(rec, rho, S2):
        frame('opt', rec, rho, S2, R_lay[0])
    R_lay = [dict(lay0)]
    def onf2(rec, rho, S2):
        R_lay[0] = rec['lay']; frame('opt', rec, rho, S2, rec['lay'])
    R = OP.run(M, iters=iters, on_frame=onf2, log=None)
    opt_rho = (R['rho'] > 0.5).astype(float); opt_lay = R['lay']
    out = dict(version=VERSION, params=params, patent=dict(range=list(prng), faces=list(pfaces), **{k_: prec[k_] for k_ in ('skin', 'batt', 'cpu', 't_um')}), none=base,
               opt=dict(lay=opt_lay, **{k_: R['hist'][-1][k_] for k_ in ('skin', 'batt', 'cpu', 't_um', 'area')}), cu_g=OP.CU_G, iters=iters)
    # 기여 나누기: 배치만 / 시트만
    S = pb.solve(opt_lay, prho, pt, adj=False); out['only_layout'] = dict(skin=round(S['skin'], 2), batt=round(S['batt'], 2))
    tb = OP.t_for_mass(M, opt_rho); S = pb.solve(lay0, opt_rho, tb, adj=False); out['only_sheet'] = dict(skin=round(S['skin'], 2), batt=round(S['batt'], 2))
    S = pb.solve(opt_lay, opt_rho, tb, adj=False)
    out['opt_binary'] = dict(skin=round(S['skin'], 2), batt=round(S['batt'], 2), cpu=round(S['cpu'], 2), t_um=round(tb*1e3, 1))
    frame('final', dict(label='최적 (0/1 시트)', **out['opt_binary']), opt_rho, S, opt_lay)
    # 시트 위치 요약
    on = opt_rho > 0.5; sd = np.sign(pb.Xw)
    out['sheet_where'] = [dict(side='왼쪽' if s < 0 else '오른쪽', face=nm, cells=int((on & (sd == s) & mm).sum()),
                               y=[float(pb.Yw[on & (sd == s) & mm].min()), float(pb.Yw[on & (sd == s) & mm].max())] if (on & (sd == s) & mm).any() else None)
                          for s in (-1, 1) for nm, mm in (('머리 쪽 벽', pb.dpw < -1.5), ('바깥 벽', pb.dpw > 1.5), ('위 · 아래 벽', np.abs(pb.dpw) <= 1.5))]
    # ⑥ 정밀 판정 (0.5 mm 격자)
    if fine:
        on_event(dict(kind='stage', stage='verify', note='정밀 판정: 0.5 mm 격자 (약 50만 칸) 로 다시 계산'))
        Mf = MD.Model(0.5)
        v = {}
        v['none'] = OP.verify(Mf, lay0, np.zeros(len(Mf.wcell)))[0]
        v['patent'] = OP.verify(Mf, lay0, OP.transfer(M, prho, Mf))[0]
        v['opt'] = OP.verify(Mf, opt_lay, OP.transfer(M, opt_rho, Mf))[0]
        out['fine'] = dict(h=0.5, cells=int(Mf.n), **v)
    out['elapsed_s'] = round(time.time() - t0, 1)
    return out

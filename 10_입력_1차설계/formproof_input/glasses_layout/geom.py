"""특허 US 12,265,226 (Vuzix) 도면 FIG. 3(평면)·4(측면)·5(정면)에서 읽은 비율로 만든 안경 형상.
절대 크기는 가정: 앞 테 너비 ≈ 153 mm (마네킹 머리에 씌웠을 때 다리 안쪽 면이 관자놀이~귀 앞에 닿도록 맞춤).
도면 비율 (평면도 기준): 앞 다리 하우징 길이 69 mm · 너비 8.5 mm, 힌지(40·42) y ≈ 84 mm, 뒤 다리 ≈ 92 mm.
측면도 기준: 앞 하우징 높이 20 mm, 힌지 뒤 목 부분 6.5 mm, 뒤쪽 배터리 칸 19 mm, 앞 테 높이 ≈ 42 mm.
뒤 다리는 착용 상태로 머리 곡면을 따라가게 놓음 (도면은 벗어 놓은 상태라 더 안쪽으로 굽어 있음)."""
import numpy as np, trimesh
from .sdf import rbox, smin
from . import head as HD

WALL = 1.0                     # 하우징 벽 두께 (가정)
TOP = 14.0                     # 다리 윗면 z
FRONT_W = 76.5                 # 앞 테 반폭

# 다리 경로 (y: 중심 x, 반폭, 아랫면 z) — 착용 상태. 형상 값(set_shape)으로 바뀜, 기본 = 특허 도면 비율
SHAPE0 = dict(len=1.0, h=1.0, w=1.0, gap=0.0, pod=1.0)
SHAPE_RANGE = dict(len=(0.8, 1.2), h=(1.0, 1.2), w=(1.0, 1.2), gap=(-1.5, 4.0), pod=(1.0, 1.2))   # 부품 크기는 그대로 → 하우징 높이 · 너비 · 뒤 배터리 칸은 특허 이상 (줄이면 부품 · 배터리 용량이 줄어듦)
SHAPE_KO = dict(len='앞 하우징 길이', h='하우징 높이', w='하우징 너비', gap='앞쪽 머리 간격', pod='뒤 배터리 칸 높이')
def _head_x(y, z=8.0):
    xs = np.arange(30, 90, 0.1)
    d = HD.sdf(np.stack([xs, np.full_like(xs, y), np.full_like(xs, z)], -1))
    return xs[np.argmax(d > 0)]
_HX = {}
def _hx(y):
    k = round(float(y), 3)
    if k not in _HX:
        _HX[k] = max(_head_x(y, 10.0), _head_x(y, 0.0) if y > 128 else 0) + 0.4   # 머리 곡면에서 0.4 mm
    return _HX[k]
SIDE_KEYS = ('len', 'h', 'w', 'gap', 'pod')           # 왼쪽 다리 (프로세서 · 배터리 60). 오른쪽 다리 = 같은 이름 + '_r'
def _tables(p, g_hx=True):
    ye = 4.0 + 68.0*p['len']
    hw = 4.25*p['w']; zb = TOP - 20.0*p['h']; zp = TOP - 19.0*p['pod']
    Yt = np.array([4.0, ye, ye + 8, ye + 14, max(100.0, ye + 15), 118.0, 124.0, 132.0, 150.0, 165.0, 178.0])
    HW = np.array([hw, hw, min(3.6, hw), 3.1, 3.0, 3.0, 2.9, 2.85, 2.8, 2.8, 2.8])
    ZB = np.array([zb, zb, min(0.0, zb + 6), 7.5, 7.5, 7.5, 2.0, zp, zp, zp, zp + 1])
    xin = np.empty_like(Yt)
    for i, y in enumerate(Yt):
        if y <= max(84.0, ye):
            g = p['gap']
            xin[i] = 64.0 + g + (69.7 - 64.0 - g)*(y - 4)/80.0       # 앞 하우징 안쪽 면: 직선 (도면 평면도), 힌지 쪽 끝은 머리에 닿게 고정
        else:
            xin[i] = _hx(y)
    return Yt, HW, ZB, xin + HW, ye

def set_shape(sh=None):
    """sh: len · h · w (배율), gap (mm, 앞쪽 끝을 머리에서 더 띄움), pod (배율) — 왼쪽 다리.
    오른쪽 다리는 len_r · h_r · w_r · gap_r · pod_r (없으면 왼쪽과 같음 = 대칭)."""
    global _Y, _HW, _ZB, _XC, SHAPE, Y_E, Y_E_R, _TAB
    p = dict(SHAPE0); p.update({k: v for k, v in (sh or {}).items() if k in SHAPE0})
    pr = {k: (sh or {}).get(k + '_r', p[k]) for k in SIDE_KEYS}
    SHAPE = dict(p, **{k + '_r': pr[k] for k in SIDE_KEYS})
    L = _tables(p); Rt = _tables(pr)
    _TAB = {-1: L[:4], 1: Rt[:4]}
    _Y, _HW, _ZB, _XC = L[:4]; Y_E = L[4]; Y_E_R = Rt[4]
    return SHAPE
set_shape()
_BASE = (_Y.copy(), _HW.copy(), _ZB.copy())
def y_end(side=-1):
    return Y_E if side < 0 else Y_E_R
def zmap(y, side=-1):
    """부품 높이 배치를 형상에 맞춰 늘이고 줄임: (기준 중심, 기준 반높이, 지금 중심, 지금 반높이)."""
    Yt, _, ZB, _ = _TAB[1 if side > 0 else -1]
    zb0 = np.interp(y, _BASE[0], _BASE[2]); zb = np.interp(y, Yt, ZB)
    return (TOP + zb0)/2, (TOP - zb0)/2, (TOP + zb)/2, (TOP - zb)/2
Y0, Y1 = 4.0, 178.0
def path(y, side=-1):
    Yt, HW, ZB, XC = _TAB[1 if np.all(np.asarray(side) > 0) else -1] if np.isscalar(side) or np.ndim(side) == 0 else (None,)*4
    if Yt is None:                                   # 칸마다 옆이 다를 때 (배열)
        side = np.asarray(side); out = [np.empty(np.shape(y)) for _ in range(3)]
        for sd in (-1, 1):
            m = (side > 0) if sd > 0 else (side <= 0)
            if np.any(m):
                r = path(np.asarray(y)[m], sd)
                for o, v in zip(out, r): o[m] = v
        return tuple(out)
    xc = np.interp(y, Yt, XC); hw = np.interp(y, Yt, HW); zb = np.interp(y, Yt, ZB)
    return xc, hw, zb
def slope(y, side=-1):
    if not (np.isscalar(side) or np.ndim(side) == 0):
        side = np.asarray(side); out = np.empty(np.shape(y))
        for sd in (-1, 1):
            m = (side > 0) if sd > 0 else (side <= 0)
            if np.any(m): out[m] = slope(np.asarray(y)[m], sd)
        return out
    Yt, _, _, XC = _TAB[1 if side > 0 else -1]
    return (np.interp(y + 0.5, Yt, XC) - np.interp(y - 0.5, Yt, XC))
def temple_sdf(P, side, inset=0.0, r=2.2):
    x = P[..., 0]*side; y = P[..., 1]; z = P[..., 2]
    xc, hw, zb = path(y, side)
    c = 1/np.sqrt(1 + slope(y, side)**2)
    dp = (x - xc)*c                                   # 경로에 수직인 거리 (+ 바깥)
    zc = (TOP + zb)/2; hz = (TOP - zb)/2
    rr = max(r - inset, 0.3)
    q0 = np.abs(dp) - (hw - inset - rr); q1 = np.abs(z - zc) - (hz - inset - rr)
    d = np.hypot(np.maximum(q0, 0), np.maximum(q1, 0)) + np.minimum(np.maximum(q0, q1), 0) - rr
    end = np.maximum(Y0 + inset*4 - y, y - (Y1 - inset))
    return np.maximum(d, end)

def _sag(x):
    return 12.0*(np.clip(np.abs(x), 0, 76)/70.0)**2
def _lens2d(x, z):
    """렌즈 구멍 (정면도 FIG. 5): 두 개, 아래 바깥 모서리 둥글게."""
    d = 1e9
    for s in (1, -1):
        d = np.minimum(d, rbox(np.stack([x, z], -1), (s*38.5, -6.5), (26.5, 16.5), 6.5))
    return d
def _front2d(x, z):
    o = rbox(np.stack([x, z], -1), (0, -6.0), (FRONT_W, 21.0), 7.0)
    nose = rbox(np.stack([x, z], -1), (0, -27.0), (11.0, 19.0), 10.0)          # 코 받침 아래 홈 (90)
    return np.maximum(o, -nose)
def front_sdf(P):
    x, y, z = P[..., 0], P[..., 1], P[..., 2]
    w = y - _sag(x)
    d2 = np.maximum(_front2d(x, z), -_lens2d(x, z))
    d = np.maximum(d2, np.abs(w - 3.0) - 3.0)
    # 끝 부분(10): 다리 하우징과 이어지는 블록
    for s in (1, -1):
        d = smin(d, rbox(P, (s*72.0, 10.0, 4.0), (4.6, 7.0, 10.0), 2.0), 2.0)
    return d
def lens_sdf(P):
    x, y, z = P[..., 0], P[..., 1], P[..., 2]
    w = y - _sag(x)
    return np.maximum(_lens2d(x, z) + 0.3, np.abs(w - 3.0) - 1.1)
def nosepad_sdf(P):
    from .sdf import ellipsoid
    d = 1e9
    for s in (1, -1):
        d = np.minimum(d, ellipsoid(P, (s*11.8, 9.5, -8.0), (1.5, 3.5, 6.0)))
    return d
def glasses_sdf(P):
    d = np.minimum(front_sdf(P), nosepad_sdf(P))
    for s in (1, -1):
        d = smin(d, temple_sdf(P, s), 1.5)
    return d

BBOX = ((-82.0, -4.0, -30.0), (82.0, 182.0, 18.0))

def frame_mesh(h=0.5):
    from .sdf import mesh
    return mesh(glasses_sdf, BBOX[0], BBOX[1], h, smooth=4)
def lens_mesh(h=0.5):
    from .sdf import mesh
    return mesh(lens_sdf, (-70, -2, -26), (70, 14, 12), h, smooth=2)

def cavity_mesh(h=0.4):
    """하우징 안쪽 면 (시트가 붙는 면) — 매끈한 곡면, 화면 표시용. 양쪽 다리."""
    from .sdf import mesh
    import trimesh as _t
    ms = []
    for s in (1, -1):
        f = lambda P, s=s: np.maximum(temple_sdf(P, s, inset=WALL), np.maximum(9.0 - P[..., 1], P[..., 1] - 177.0))
        lo = (44.0, 4.0, -12.0) if s > 0 else (-86.0, 4.0, -12.0); hi = (86.0, 180.0, 16.0) if s > 0 else (-44.0, 180.0, 16.0)
        ms.append(mesh(f, lo, hi, h, smooth=3))
    return _t.util.concatenate(ms)

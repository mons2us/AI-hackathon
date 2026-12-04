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

# 다리 경로 (y: 중심 x, 반폭, 아랫면 z) — 착용 상태
_Y = np.array([4.0, 72.0, 80.0, 86.0, 100.0, 118.0, 124.0, 132.0, 150.0, 165.0, 178.0])
_HW = np.array([4.25, 4.25, 3.6, 3.1, 3.0, 3.0, 2.9, 2.85, 2.8, 2.8, 2.8])
_ZB = np.array([-6.0, -6.0, 0.0, 7.5, 7.5, 7.5, 2.0, -5.0, -5.0, -5.0, -4.0])
def _head_x(y, z=8.0):
    xs = np.arange(30, 90, 0.1)
    d = HD.sdf(np.stack([xs, np.full_like(xs, y), np.full_like(xs, z)], -1))
    return xs[np.argmax(d > 0)]
def _path():
    xin = np.empty_like(_Y)
    for i, y in enumerate(_Y):
        if y <= 84:
            xin[i] = 64.0 + (69.7 - 64.0)*(y - 4)/80.0           # 앞 하우징 안쪽 면: 직선 (도면 평면도)
        else:
            xin[i] = max(_head_x(y, 10.0), _head_x(y, 0.0) if y > 128 else 0) + 0.4   # 머리 곡면에서 0.4 mm
    return xin + _HW
_XC = _path()
Y0, Y1 = 4.0, 178.0
def path(y):
    xc = np.interp(y, _Y, _XC); hw = np.interp(y, _Y, _HW); zb = np.interp(y, _Y, _ZB)
    dx = np.gradient(np.interp(np.r_[y - 0.5, y + 0.5] if np.isscalar(y) else y, _Y, _XC)) if np.isscalar(y) else None
    return xc, hw, zb
def slope(y):
    return (np.interp(y + 0.5, _Y, _XC) - np.interp(y - 0.5, _Y, _XC))
def temple_sdf(P, side, inset=0.0, r=2.2):
    x = P[..., 0]*side; y = P[..., 1]; z = P[..., 2]
    xc, hw, zb = path(y)
    c = 1/np.sqrt(1 + slope(y)**2)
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

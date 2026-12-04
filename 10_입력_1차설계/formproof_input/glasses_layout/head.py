"""마네킹 머리 (성인 평균에 가까운 치수, 가정). 좌표: x 오른쪽(착용자 기준), y 뒤쪽, z 위. 원점 = 안경 앞 테 가운데 앞면.
머리 길이 ≈ 195 mm, 최대 너비 ≈ 152 mm, 눈 각막 ≈ 렌즈 뒤 13 mm, 귀 윗부분 z ≈ +7 mm (모두 가정)."""
import os, numpy as np
from .sdf import ellipsoid, capsule, smin, ssub, mesh

def sdf(P):
    P = P - np.array([0.0, 9.0, 0.0])                                 # 안경과의 앞뒤 위치 (렌즈 앞면-각막 ≈ 21 mm, 가정)
    d = ellipsoid(P, (0, 108, 22), (72, 99, 82))                      # 머리뼈
    d = smin(d, ellipsoid(P, (0, 56, -24), (62, 54, 72)), 24)         # 얼굴
    d = smin(d, ellipsoid(P, (0, 54, -70), (52, 46, 36)), 20)         # 아래턱
    d = smin(d, ellipsoid(P, (0, 22, -90), (19, 15, 14)), 14)         # 턱끝
    for s in (1, -1):
        d = smin(d, ellipsoid(P, (s * 42, 32, -18), (18, 16, 12)), 16)   # 광대
    d = smin(d, ellipsoid(P, (0, 13, 13), (40, 9, 6)), 14)           # 눈썹뼈
    for s in (1, -1):                                                  # 눈 자리 오목 + 감은 눈꺼풀
        d = ssub(d, ellipsoid(P, (s * 32, 6, 0), (16, 12, 10)), 8)
        d = smin(d, ellipsoid(P, (s * 32, 24, 0), (12, 11, 8)), 4)
    d = smin(d, capsule(P, (0, 13, 8), (0, -4, -30), 5.0, 8.0), 6)    # 콧등
    d = smin(d, ellipsoid(P, (0, -5, -33), (9, 9, 8)), 5)             # 코끝
    for s in (1, -1):
        d = smin(d, ellipsoid(P, (s * 8, 2, -35), (6, 7, 5)), 5)     # 콧방울
    d = smin(d, ellipsoid(P, (0, 12, -52), (21, 8, 5)), 5)            # 윗입술
    d = smin(d, ellipsoid(P, (0, 15, -62), (18, 8, 5)), 5)            # 아랫입술
    for s in (1, -1):                                                  # 귀 (바깥 테두리 + 오목)
        e = ellipsoid(P, (s * 72, 107, -22), (6, 15, 29))
        e = ssub(e, ellipsoid(P, (s * 77, 105, -24), (4, 10, 20)), 2)
        d = smin(d, e, 4)
    d = smin(d, capsule(P, (0, 112, -85), (0, 118, -175), 52.0), 28)  # 목
    return np.maximum(d, -(P[..., 2] + 165))                          # 아래를 평평하게 자름

_CACHE = os.path.join(os.path.dirname(__file__), 'head_mesh.npz')

def head_mesh(h=1.6):
    import trimesh
    if os.path.exists(_CACHE):
        z = np.load(_CACHE)
        return trimesh.Trimesh(z['v'], z['f'], process=False)
    m = mesh(sdf, (-95, -20, -170), (95, 210, 125), h, smooth=8)
    np.savez_compressed(_CACHE, v=m.vertices.astype(np.float32), f=m.faces.astype(np.int32))
    return m

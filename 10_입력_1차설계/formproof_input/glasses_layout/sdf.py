"""부호 거리 함수(SDF) 기본 도형 — 머리·안경 형상을 같은 식으로 만들어 화면(메시)과 열해석(복셀)에 함께 쓴다. 단위 mm."""
import numpy as np
from skimage.measure import marching_cubes
import trimesh


def ellipsoid(P, c, r):
    q = (P - np.asarray(c, float)) / np.asarray(r, float)
    k0 = np.linalg.norm(q, axis=-1)
    k1 = np.linalg.norm(q / np.asarray(r, float), axis=-1)
    return k0 * (k0 - 1.0) / np.maximum(k1, 1e-9)


def rbox(P, c, half, rad=0.0):
    q = np.abs(P - np.asarray(c, float)) - (np.asarray(half, float) - rad)
    return np.linalg.norm(np.maximum(q, 0), axis=-1) + np.minimum(q.max(-1), 0) - rad


def capsule(P, a, b, ra, rb=None):
    rb = ra if rb is None else rb
    a, b = np.asarray(a, float), np.asarray(b, float)
    ba = b - a
    h = np.clip(((P - a) @ ba) / (ba @ ba), 0, 1)
    return np.linalg.norm(P - a - h[..., None] * ba, axis=-1) - (ra + (rb - ra) * h)


def smin(a, b, k):
    h = np.clip(0.5 + 0.5 * (b - a) / k, 0, 1)
    return b * (1 - h) + a * h - k * h * (1 - h)


def ssub(a, b, k):
    """a 에서 b 를 부드럽게 뺌."""
    return -smin(-a, b, k)


def grid(lo, hi, h):
    xs = np.arange(lo[0], hi[0] + h, h); ys = np.arange(lo[1], hi[1] + h, h); zs = np.arange(lo[2], hi[2] + h, h)
    return xs, ys, zs


def mesh(f, lo, hi, h, smooth=6, chunk=40):
    """f(P[...,3]) → sdf. 격자 계산 후 marching cubes."""
    xs, ys, zs = grid(lo, hi, h)
    V = np.empty((len(xs), len(ys), len(zs)), np.float32)
    for i in range(0, len(xs), chunk):
        X, Y, Z = np.meshgrid(xs[i:i + chunk], ys, zs, indexing='ij')
        V[i:i + chunk] = f(np.stack([X, Y, Z], -1))
    V = np.pad(V, 1, constant_values=1.0)                       # 바깥을 닫아 구멍 없는 메시
    v, fa, _, _ = marching_cubes(V, 1.37e-3, spacing=(h, h, h))
    v += np.array([xs[0] - h, ys[0] - h, zs[0] - h])
    m = trimesh.Trimesh(v, fa[:, ::-1], process=True)
    if smooth:
        trimesh.smoothing.filter_taubin(m, iterations=smooth)
    if m.volume < 0:                                            # 면 방향을 바깥으로 (화면에서 안쪽이 보이지 않게)
        m.invert()
    return m

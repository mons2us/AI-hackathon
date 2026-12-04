"""단순화한 머리 모형 (시각화 · 접촉 구간 설명용). 치수는 가정: 머리 너비 136 mm (관자놀이 높이에서 다리 안쪽 면에 닿음), 길이 190 mm."""
import numpy as np, trimesh
def head_mesh():
    s = trimesh.creation.icosphere(subdivisions=4)
    v = s.vertices*np.array([68.0, 95.0, 105.0]) + np.array([0.0, 107.0, -15.0])
    # 얼굴 앞쪽을 조금 평평하게, 턱 쪽을 좁게
    z = v[:, 2]; v[:, 0] *= np.where(z < -40, 1 - 0.35*np.clip((-40 - z)/70, 0, 1), 1.0)
    head = trimesh.Trimesh(v, s.faces)
    parts = [head]
    for sx in (1, -1):
        e = trimesh.creation.icosphere(subdivisions=3); ve = e.vertices*np.array([5.0, 13.0, 27.0]) + np.array([sx*64.0, 122.0, -14.0])
        parts.append(trimesh.Trimesh(ve, e.faces))
    nose = trimesh.creation.icosphere(subdivisions=3); vn = nose.vertices*np.array([9.0, 14.0, 22.0]) + np.array([0.0, 8.0, -12.0])
    parts.append(trimesh.Trimesh(vn, nose.faces))
    return trimesh.util.concatenate(parts)
if __name__ == '__main__':
    m = head_mesh(); print(len(m.faces), m.bounds.round(0).tolist())

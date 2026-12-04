"""특허 US 12,265,226 내부 부품 — 위치(앞뒤 y · 다리 단면 안 자리)는 FIG. 3 평면도, 무게·발열·크기는 가정 (특허에 수치 없음).
부품 자리는 다리 경로 좌표 (dp: 다리 단면 가로, - = 머리 쪽 · y · z) 로 정의 → 열해석 복셀과 화면 메시가 같은 식을 쓴다."""
import numpy as np, trimesh
from . import geom as GM

# lat: in = 머리 쪽 벽에 붙음, out = 바깥 벽에 붙음, mid = 가운데. th = 단면 가로 두께
PARTS = {
    'board':   dict(ko='왼쪽 회로 기판 (62)', side=-1, y=(24, 72), lat='in', th=1.6, z=(-3, 11), g=3.0, W=0.0, k=10.0, color='#2f7d4f'),
    'cpu':     dict(ko='프로세서 (54)', side=-1, y=(40, 50), lat='in', off=1.6, th=1.2, z=(0, 10), g=0.3, W=0.40, k=30.0, color='#1d1f24', on='board'),
    'cell60':  dict(ko='배터리 (60)', side=-1, y=(20, 60), lat='out', th=3.4, z=(-4, 12), g=4.0, W=0.0, k=2.0, color='#b8c2cc'),
    'proj':    dict(ko='프로젝터 (70)', side=1, y=(12, 60), lat='mid', th=4.6, z=(-2, 12), g=2.0, W=0.15, k=15.0, color='#4a4f58'),
    'board64': dict(ko='오른쪽 회로 기판 (64)', side=1, y=(63, 79), lat='in', th=1.4, z=(0, 11), g=0.8, W=0.05, k=10.0, color='#2f7d4f'),
    'cell50':  dict(ko='뒤 배터리 (50)', side=1, y=(136, 170), lat='mid', th=3.2, z=(-3, 11), g=1.3, W=0.0, k=2.0, color='#b8c2cc'),
    'cell56':  dict(ko='뒤 배터리 (56)', side=-1, y=(136, 170), lat='mid', th=3.2, z=(-3, 11), g=1.3, W=0.0, k=2.0, color='#b8c2cc'),
    'vib52':   dict(ko='진동 소자 (52)', side=1, y=(127, 133), lat='mid', th=3.0, z=(1, 8), g=0.4, W=0.0, k=5.0, color='#8a6d3b'),
    'vib58':   dict(ko='진동 소자 (58)', side=-1, y=(127, 133), lat='mid', th=3.0, z=(1, 8), g=0.4, W=0.0, k=5.0, color='#8a6d3b'),
}
FRONT_PARTS = {   # 앞 테 부품 (열해석은 카메라 발열만)
    'camera':  dict(ko='카메라 (12, 도면 5 가운데)', c=(0.0, 3.0, 9.5), half=(3.2, 3.0, 3.2), g=1.0, W=0.05, color='#15171a'),
}
MOVABLE = ('board', 'cell60', 'board64')          # 최적화가 앞뒤로 옮길 수 있는 부품 (같은 하우징 안)
HOUSING = {-1: (10.0, 80.0), 1: (10.0, 80.0)}     # 앞 하우징 안쪽 y 범위 (가정: 벽·끝 블록 제외)

def lat_range(p, y):
    _, hw, _ = GM.path(y)
    w = hw - GM.WALL
    if p['lat'] == 'in':
        a = -w + p.get('off', 0.0); return a, a + p['th']
    if p['lat'] == 'out':
        b = w + min(0.0, p.get('off', 0.0)); return b - p['th'], b
    return -p['th']/2, p['th']/2

def placed(lay, swap=False):
    """lay: {name: y_center} — 옮긴 부품 위치 반영한 부품표. 높이(z)는 하우징 높이에 비례해 늘이고 줄임.
    swap=True: 왼쪽 하우징에서 기판(62)과 배터리(60)의 자리를 바꿈 (기판 = 바깥 벽, 배터리 = 머리 쪽 벽)."""
    out = {}
    for n, p in PARTS.items():
        q = dict(p)
        if n in lay:
            L = p['y'][1] - p['y'][0]; q['y'] = (lay[n] - L/2, lay[n] + L/2)
        zc0, hz0, zc, hz = GM.zmap(0.5*(q['y'][0] + q['y'][1]))
        q['z'] = tuple(zc + (z - zc0)*hz/hz0 for z in p['z'])
        out[n] = q
    if swap:
        out['board']['lat'] = 'out'; out['cpu']['lat'] = 'out'; out['cell60']['lat'] = 'in'
        out['cpu']['off'] = -PARTS['board']['th']
    b, c = out['board'], PARTS['cpu']        # 프로세서는 기판 위 (기판 앞쪽에서 같은 거리)
    d = c['y'][0] - PARTS['board']['y'][0]
    out['cpu']['y'] = (b['y'][0] + d, b['y'][0] + d + (c['y'][1] - c['y'][0]))
    return out

def to_xyz(side, dp, y, z):
    xc, _, _ = GM.path(y)
    c = 1/np.sqrt(1 + GM.slope(y)**2)
    return np.stack([side*(xc + dp/c), y, z], -1)

def part_mesh(p, ny=None):
    """다리 경로를 따라 휜 상자."""
    y0, y1 = p['y']; ny = ny or max(2, int((y1 - y0)/2) + 1)
    ys = np.linspace(y0, y1, ny)
    V, F = [], []
    for i, y in enumerate(ys):
        a, b = lat_range(p, y); z0, z1 = p['z']
        r = 0.35
        for dp, z in ((a + r*0, z0), (b, z0), (b, z1), (a, z1)):
            V.append(to_xyz(p['side'], dp, y, z))
    V = np.array(V)
    for i in range(ny - 1):
        for k in range(4):
            a, b = 4*i + k, 4*i + (k + 1) % 4
            F += [[a, b, b + 4], [a, b + 4, a + 4]]
    F += [[0, 2, 1], [0, 3, 2]]
    e = 4*(ny - 1); F += [[e, e + 1, e + 2], [e, e + 2, e + 3]]
    m = trimesh.Trimesh(V, np.array(F), process=True); m.fix_normals()
    return m

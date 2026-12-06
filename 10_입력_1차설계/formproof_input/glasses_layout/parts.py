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
    'board64': dict(ko='오른쪽 회로 기판 (64)', side=1, y=(61, 77),   # 그림 비율 위치(63–79)는 뒤 끝이 하우징 목 곡면을 0.7 mm 뚫어 2 mm 앞으로 (가정)
                     lat='in', th=1.4, z=(0, 11), g=0.8, W=0.05, k=10.0, color='#2f7d4f'),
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
    _, hw, _ = GM.path(y, p.get('side', -1))
    w = hw - GM.WALL
    if p['lat'] == 'in':
        a = -w + p.get('off', 0.0); return a, a + p['th']
    if p['lat'] == 'out':
        b = w + min(0.0, p.get('off', 0.0)); return b - p['th'], b
    return -p['th']/2, p['th']/2

def placed(lay, swap=False):
    """lay: {name: y_center} — 옮긴 부품 위치 반영한 부품표. 부품 크기 · 높이는 그대로 (하우징이 부품을 감쌈).
    swap=True: 왼쪽 하우징에서 기판(62)과 배터리(60)의 자리를 바꿈 (기판 = 바깥 벽, 배터리 = 머리 쪽 벽)."""
    out = {}
    for n, p in PARTS.items():
        q = dict(p)
        if n in lay:
            L = p['y'][1] - p['y'][0]; q['y'] = (lay[n] - L/2, lay[n] + L/2)
        out[n] = q
    if swap:
        out['board']['lat'] = 'out'; out['cpu']['lat'] = 'out'; out['cell60']['lat'] = 'in'
        out['cpu']['off'] = -PARTS['board']['th']
    b, c = out['board'], PARTS['cpu']        # 프로세서는 기판 위 (기판 앞쪽에서 같은 거리)
    d = c['y'][0] - PARTS['board']['y'][0]
    out['cpu']['y'] = (b['y'][0] + d, b['y'][0] + d + (c['y'][1] - c['y'][0]))
    return out

def to_xyz(side, dp, y, z):
    xc, _, _ = GM.path(y, side)
    c = 1/np.sqrt(1 + GM.slope(y, side)**2)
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

# ---- 제조 가능성: 부품끼리 틈 · 하우징 안에 들어가는지 (모든 단계에서 같은 식으로 판정)
CLR = 0.30          # 부품 사이 최소 틈 (mm) — 특허 배치의 가장 좁은 틈 (프로세서 ↔ 배터리 60) 과 같게
WALL_TOL = 0.05     # 하우징 안쪽 면에 붙는 부품의 수치 오차 허용

def _iv_gap(a, b):
    return max(b[0] - a[1], a[0] - b[1])           # 두 구간 사이 거리 (음수 = 겹침)

def pair_gap(A, B, n=9):
    """같은 다리 두 부품의 틈 (다리 경로 좌표: 앞뒤 y · 단면 가로 · 높이 z). 셋 중 하나라도 떨어져 있으면 그 거리."""
    gy = _iv_gap(A['y'], B['y']); gz = _iv_gap(A['z'], B['z'])
    if gy >= CLR or gz >= CLR: return max(gy, gz)
    y0, y1 = max(A['y'][0], B['y'][0]) - CLR, min(A['y'][1], B['y'][1]) + CLR
    gl = min(_iv_gap(lat_range(A, y), lat_range(B, y)) for y in np.linspace(y0, y1, n))
    return max(gy, gz, gl)

def wall_margin(p):
    """부품 상자 꼭짓점 · 모서리 점이 하우징 안쪽 면 안에 있는 여유 (mm, 음수 = 벽을 뚫음)."""
    m = part_mesh(p); V = m.vertices
    E = np.concatenate([V, (V[m.edges_unique[:, 0]] + V[m.edges_unique[:, 1]])/2])
    return float(-GM.temple_sdf(E, p['side'], inset=GM.WALL).max())

def check(P):
    """P: placed() 부품표 → dict(ok, gap, pair, wall, part). 프로세서는 기판 위에 붙는 부품이라 둘 사이는 제외."""
    names = list(P); g, pr = 1e9, None
    for i, a in enumerate(names):
        for b in names[i + 1:]:
            A, B = P[a], P[b]
            if A['side'] != B['side'] or A.get('on') == b or B.get('on') == a: continue
            d = pair_gap(A, B)
            if d < g: g, pr = d, (a, b)
    w, wp = 1e9, None
    for n, p in P.items():
        d = wall_margin(p)
        if d < w: w, wp = d, n
    return dict(ok=bool(g >= CLR - 1e-6 and w >= -WALL_TOL), gap=round(g, 3), pair=pr, wall=round(w, 3), part=wp)

def part_ok(P, n):
    """부품 n 하나만: 같은 다리 다른 부품과 틈 ≥ CLR, 하우징 안. (위치 탐색에서 빠르게 쓰려고)"""
    A = P[n]
    for m, B in P.items():
        if m == n or B['side'] != A['side'] or A.get('on') == m or B.get('on') == n: continue
        if pair_gap(A, B) < CLR - 1e-6: return False
    return wall_margin(A) >= -WALL_TOL

def feasible_centers(lay, n, lo, hi, swap=False, step=0.5):
    """다른 부품은 lay 그대로 두고, 부품 n 의 y 중심 중 제조 가능한 값들 (lo..hi, step 간격)."""
    out = []
    for c in np.arange(lo, hi + 1e-9, step):
        L = dict(lay); L[n] = float(c)
        if part_ok(placed(L, swap=swap), n): out.append(float(c))
    return np.array(out)

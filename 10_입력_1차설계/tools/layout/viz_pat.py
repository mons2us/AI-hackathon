import sys, json, numpy as np
sys.path.insert(0, '/home/claude/gui-demo/10_입력_1차설계'); sys.path.insert(0, '/home/claude/photofit')
import opt_pat as O, adj, adjopt as X, probe_paths as PP
from head import head_mesh
from shape import mesh_for
from formproof_input.mplkr import pyplot
plt = pyplot()
M = O.M; A = adj.Adj(M); mov = O.PATENT['mov']; q = X.build_q(M, mov, hard=True)
def T_of(kap): T, _ = A.solve(kap + 1e-9, q); return T
def rect(y1): b = ((A.lay_s == -1) & (A.lay_y >= 8) & (A.lay_y <= y1)).astype(float); return b*0.3/(b.sum()*A.cu_g_per)
fr = [r for r in json.load(open('adj_v2_0.3.json')) if r['name'] == 'pat_free'][0]
bfree = np.array(fr['rho_bin'], float)*fr['verify']['t_mm']/0.1
cases = [('시트 없음', np.zeros(A.nl)), ('특허 구조 · 시트 범위 최적 (8–72 mm)', rect(72)), ('자유 형상 방열판 (미분)', bfree)]
Ts = [T_of(b*A.kmax) for _, b in cases]
skin = M.tm & (M.depth == 0) & (np.sign(M.X) == -1)
# 그림 1: 왼쪽 다리 피부 쪽 면 온도 지도 + 판 모양
fig, ax = plt.subplots(len(cases), 1, figsize=(10, 7.6))
for a, (nm, b), T in zip(ax, cases, Ts):
    TT = np.zeros(M.occ.shape); TT[M.occ] = T + 25
    sc = a.scatter(M.Y[skin], M.Z[skin], c=TT[skin], s=7, marker='s', cmap='turbo', vmin=30, vmax=43)
    if b.any():
        k = b > 0; a.scatter(A.lay_y[k], A.lay_z[k] - 13, s=4, marker='s', c='#b87333')
    for n, s, yc in O.FIXED + mov:
        if s == -1 and n in O.INTERIOR:
            L = O.P[n]['L']; a.add_patch(plt.Rectangle((yc - L/2, -21), L, 3, fc={'board': '#e4572e', 'cellA': '#1d9e75', 'cell56': '#1d9e75'}.get(n, '#8a8f98'), ec='none'))
            a.text(yc, -24.5, {'board': '기판 · 프로세서', 'cellA': '배터리 60', 'cell56': '배터리 56', 'speaker': '스피커', 'vib': '진동'}.get(n, n), fontsize=7, ha='center')
    a.axvspan(15, 95, ymin=0.93, ymax=1.0, color='#f4c0d1', alpha=.6); a.text(55, 27.5, '머리 접촉 구간 (가정)', fontsize=7, ha='center', color='#993556')
    Tm = float(T[A.skin].max() + 25)
    a.set_title(f'{nm} — 피부 쪽 최고 {Tm:.1f} °C', loc='left', fontsize=10, pad=14)
    a.set_xlim(0, 150); a.set_ylim(-27, 30); a.set_aspect('equal'); a.set_yticks([]); a.tick_params(labelsize=7)
ax[-1].set_xlabel('왼쪽 다리 (앞 → 뒤, mm) · 위: 피부 쪽 면 온도 / 아래 구리색: 방열판 모양 / 막대: 부품 위치', fontsize=8)
fig.colorbar(sc, ax=ax, shrink=.6, label='°C'); fig.savefig('art3/temps.png', dpi=140, bbox_inches='tight'); plt.close(fig)
# 그림 2: 대안 비교 막대
alt = [('시트 없음', 42.67), ('바깥 벽 + 앞 테', 39.98), ('안쪽 벽 + 앞 테', 39.47), ('바깥 벽 시트', 39.35), ('자유 형상 (미분)', fr['verify']['Tmax']), ('특허 구조 (범위 최적)', 38.51)]
fig, a = plt.subplots(figsize=(7, 3.2))
cols = ['#b4b2a9'] + ['#85b7eb']*4 + ['#0057ff']
a.barh([x[0] for x in alt], [x[1] for x in alt], color=cols); a.set_xlim(36, 43.5)
for i, (_, v) in enumerate(alt): a.text(v + .05, i, f'{v:.2f}', va='center', fontsize=8)
a.axvline(40, color='#a32d2d', ls='--', lw=.8); a.text(40.05, 5.35, '착용감 기준 40 °C (가정)', fontsize=7, color='#a32d2d')
a.set_xlabel('피부 쪽 최고 온도 (°C) · 구리 0.3 g 동일', fontsize=8); a.tick_params(labelsize=8)
fig.savefig('art3/alts.png', dpi=140, bbox_inches='tight'); plt.close(fig)
# 그림 3: 외형 27개
r = json.load(open('ext_sweep_v1.json')); ok = [x for x in r if x['fit'] == 0]
fig, a = plt.subplots(figsize=(7, 3.8))
a.scatter([x['total_g'] for x in ok], [x['Tmax'] for x in ok], c=[x['h40'] for x in ok], cmap='viridis', s=40)
b = [x for x in ok if x['t'] == 5.5 and x['h40'] == 14.7 and x['h80'] == 13.7][0]
a.scatter([b['total_g']], [b['Tmax']], s=160, facecolors='none', edgecolors='#a32d2d', lw=1.5); a.annotate('특허 내부 + 사진 외형', (b['total_g'], b['Tmax']), (b['total_g'] + .6, b['Tmax'] + .35), fontsize=8, color='#a32d2d')
for x, lab in (([y for y in ok if y['t'] == 6.6 and y['h40'] == 17.6 and y['h80'] == 11.0][0], '−0.75 °C'), ([y for y in ok if y['t'] == 4.4 and y['h40'] == 17.6 and y['h80'] == 11.0][0], '−4.0 g')):
    a.annotate(lab, (x['total_g'], x['Tmax']), (x['total_g'] + .5, x['Tmax'] - .3), fontsize=8, color='#0f6e56', arrowprops=dict(arrowstyle='-', lw=.5, color='#0f6e56'))
a.set_xlabel('총무게 (g)', fontsize=8); a.set_ylabel('피부 쪽 최고 온도 (°C)', fontsize=8); a.tick_params(labelsize=8)
a.text(0.99, 0.97, '보라 = 다리 앞쪽 높이 14.7 mm (사진) · 노랑 = 17.6 mm (+20%)', transform=a.transAxes, ha='right', va='top', fontsize=7)
fig.savefig('art3/exterior.png', dpi=140, bbox_inches='tight'); plt.close(fig)
# 3D 데이터
fm, _ = mesh_for({}); hd = head_mesh()
COL = dict(board='#e4572e', cellA='#1d9e75', cell50='#1d9e75', cell56='#1d9e75', proj='#ef9f27', board64='#d85a30', vib='#8a8f98', speaker='#5f6b7a', camera='#378add', touch='#9fe1cb', waveguide='#b5d4f4')
parts = []
for n, s, yc in O.FIXED + mov:
    p = O.P[n]
    if n == 'camera': c = M.info['camera']; pos = [s*c['x'], 2.5, c['z']]
    elif n == 'waveguide': pos = [M.info['cx'], 3.0, -2]
    else:
        m = M.temple(s, yc - p['L']/2, yc + p['L']/2); pos = [s*float(np.abs(M.X[m]).mean()), yc, float(M.Z[m].mean())]
        if n == 'touch': pos[0] = s*(float(np.abs(M.X[m]).max()) + .5)
    parts.append(dict(ko=p['ko'], c=COL[n], p=[round(v, 1) for v in pos], s=[p['t'], p['L'], p['h']]))
sk = M.tm & (M.depth == 0)
data = dict(V=np.round(fm.vertices, 2).ravel().tolist(), F=fm.faces.ravel().tolist(), HV=np.round(hd.vertices, 1).ravel().tolist(), HF=hd.faces.ravel().tolist(), parts=parts,
            cases=[dict(name=nm, Tmax=round(float(T[A.skin].max() + 25), 2), skin=np.round(np.c_[M.X[sk], M.Y[sk], M.Z[sk], (lambda TT: TT[sk])(np.where(M.occ, 0, 0) + (lambda z: (z.__setitem__(M.occ, T + 25), z)[1])(np.zeros(M.occ.shape)))], 1).ravel().tolist(),
                        sheet=np.round(np.c_[np.where(A.lay_s > 0, 1, -1)*0 + M.X[M.tm & (M.depth == 1) & (M.Y > 7.5)], A.lay_y, A.lay_z][b > 0], 1).ravel().tolist()) for (nm, b), T in zip(cases, Ts)])
json.dump(data, open('art3/data.json', 'w'))
print([c['Tmax'] for c in data['cases']])

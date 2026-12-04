import sys; sys.path.insert(0, '/home/claude/gui-demo/10_입력_1차설계')
from lay import *
from formproof_input.mplkr import pyplot
plt = pyplot()
geo = G.template_geometry('gm', 50.0); M = Model(geo)
fixed = dict(camera=(1, 2.0), speakerR=(1, 104.0), speakerL=(-1, 104.0), mics=(0, 20.0), charge=(1, 112.0), hinge_wire=(0, 8.0))
A_ = dict(fixed, board=(1, 22.0), battery=(1, 58.0), antenna=(-1, 30.0))
D_ = dict(fixed, board=(1, 60.0), battery=(-1, 84.0), antenna=(-1, 30.0))
cases = [('① 현재 배치 · 시트 없음', A_, None), ('② 현재 배치 · 시트가 보드 뒤에서 시작', A_, dict(side=1, y0=37, y1=100, t=.085)),
         ('③ 현재 배치 · 시트가 보드까지 덮음', A_, dict(side=1, y0=7, y1=120, t=.1)), ('④ 보드 다리 중간 · 배터리 왼쪽 뒤 · 시트 덮음', D_, dict(side=1, y0=7, y1=120, t=.1))]
fig, ax = plt.subplots(len(cases), 1, figsize=(9, 11))
col = dict(board='#e4572e', battery='#1d9e75', antenna='#7f77dd', speakerR='#888', charge='#888')
for a, (nm, lay, sh) in zip(ax, cases):
    r, T = evaluate(M, lay, sh)
    m = M.tm & (M.depth == 0) & (M.X > 0)
    s = a.scatter(M.Y[m], M.Z[m], c=T[m], s=5, marker='s', cmap='turbo', vmin=25, vmax=60)
    for p, (side, y) in lay.items():
        L = PARTS[p]['L']
        if side == 1 and L and p in col:
            a.add_patch(plt.Rectangle((y-L/2, 3), L, 2.2, fc=col[p], ec='none')); a.text(y, 0.2, {'board':'보드','battery':'배터리','speakerR':'스피커','charge':'충전'}.get(p, p), ha='center', fontsize=8, color=col[p])
    if sh: a.plot([sh['y0'], sh['y1']], [26.5, 26.5], color='#333', lw=3); a.text(sh['y1']+1, 26.5, '흑연 시트', fontsize=8, va='center')
    ok = r['skin_T'] <= 40
    a.set_title(f"{nm}\n피부 쪽 최고 {r['skin_T']} °C ({'40 °C 이하' if ok else '40 °C 초과'}) · 코 하중 {r['nose_pct']} % · 좌우 귀 차 {r['ear_diff_g']} g", fontsize=10, color='#0f6e56' if ok else '#a32d2d', loc='left')
    a.set_aspect('equal'); a.set_xlim(0, 150); a.set_ylim(-2, 29); a.set_yticks([]); a.tick_params(labelsize=7)
ax[-1].set_xlabel('오른쪽 다리, 머리에 닿는 면 (앞 → 뒤, mm)', fontsize=9)
fig.colorbar(s, ax=ax, shrink=.5, label='°C')
fig.suptitle('AI 글래스 부품 배치 — 대략 계산 (3D 열 해석, 부품값은 가정)', fontsize=12)
fig.savefig('layout_rough_v1.png', dpi=130, bbox_inches='tight')

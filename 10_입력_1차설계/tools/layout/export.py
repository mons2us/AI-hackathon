import sys, json, numpy as np
sys.path.insert(0, '/home/claude/gui-demo/10_입력_1차설계'); sys.path.insert(0, '/home/claude/photofit')
import opt as O
from opt import P, model, layout, evaluate, fixed_parts, H
from shape import mesh_for
Mo = model(); d = json.load(open(sys.argv[1])); best = d['res'][0]
COL = dict(board='#e4572e', battery='#1d9e75', bat_half='#1d9e75', antenna='#7f77dd', display='#ef9f27', speaker='#5f6b7a', camera='#378add', hinge='#8a8f98',
           led='#e24b4a', als='#d4537e', mic='#3c3489', touch='#9fe1cb', waveguide='#b5d4f4')
def pos(n, s, yc):
    c = Mo.info['camera']; p = P[n]
    if n == 'camera': return [s*c['x'], 2.5, c['z']], [p['t'], p['L'], p['h']]
    if n == 'led': return [c['x'] - 7, 0.5, c['z'] + 1], [2, 2, 2]
    if n == 'als': return [0, 0.5, 17], [3, 2, 3]
    if n == 'waveguide': return [Mo.info['cx'], 3.0, -2], [30, 1, 24]
    m = Mo.temple(s, yc - p['L']/2, yc + p['L']/2)
    x = float(np.abs(Mo.X[m]).mean()); z = float(Mo.Z[m].mean())
    if n == 'touch': return [s*(float(np.abs(Mo.X[m]).max()) + 0.5), yc, z], [p['t'], p['L'], p['h']]
    if n == 'mic': return [s*x, yc, float(Mo.Z[m].min()) + 2], [p['t'], p['L'], p['h']]
    return [s*x, yc, z], [p['t'], p['L'], p['h']]
def pack(mov, sheets):
    r, T = evaluate(mov, sheets, full=True)
    parts = [dict(n=n, ko=P[n]['ko'], side=s, p=[round(v, 1) for v in pos(n, s, yc)[0]], s=pos(n, s, yc)[1], c=COL[n], W=P[n]['W'], g=P[n]['g'], mov=(n, s, yc) in mov) for n, s, yc in fixed_parts() + mov]
    sh = []
    for q in sheets:
        if q['t'] > 0.005:
            m = Mo.temple(q['side'], q['y0'], q['y1']) & (Mo.depth == 1)
            sh.append(dict(side=q['side'], y0=round(q['y0'], 1), y1=round(q['y1'], 1), t=q['t'], x=round(q['side']*float(np.abs(Mo.X[m]).mean()), 1), z=round(float(Mo.Z[m].mean()), 1), h=10))
    m = Mo.tm & (Mo.depth == 0)
    skin = np.c_[Mo.X[m], Mo.Y[m], Mo.Z[m], T[m]]
    return dict(r=r, parts=parts, sheets=sh, skin=np.round(skin, 1).ravel().tolist())
mesh, _ = mesh_for({})
mov, sheets = layout(tuple(best['combo']), np.array(best['u']))
out = dict(V=np.round(mesh.vertices, 2).ravel().tolist(), F=mesh.faces.ravel().tolist(), init=pack([tuple(x) for x in d['init']['mov']], []), opt=pack(mov, sheets),
           combo=best['combo'], evals=sum(x['evals'] for x in d['res']), seconds=d['seconds'], lim=dict(T=O.T_LIM, ear=O.EAR_LIM))
json.dump(out, open(sys.argv[2], 'w'), ensure_ascii=False)
print(out['init']['r']); print(out['opt']['r']); print([(p['ko'], p['side'], p['p'][1]) for p in out['opt']['parts'] if p['mov']], out['opt']['sheets'])

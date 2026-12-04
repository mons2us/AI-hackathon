import sys, copy, time, numpy as np, trimesh
sys.path.insert(0, '/home/claude/gui-demo/10_입력_1차설계')
from formproof_input.products import glasses as G
S0 = copy.deepcopy(G.STYLES['gm'])
def mesh_for(over, lw=50.0):
    S = copy.deepcopy(S0)
    for k, v in over.items():
        if k.startswith('T.'): S['temple'][k[2:]] = v
        else: S[k] = v
    G.STYLES['gm'] = S
    try:
        geo = G.template_geometry('gm', lw)
        body, lenses, info = G.build(geo)
        vs, fs = body.val().tessellate(0.3, 0.5)
        return trimesh.Trimesh(np.array([[v.x, v.y, v.z] for v in vs]), np.array(fs)), info
    finally:
        G.STYLES['gm'] = S0
if __name__ == '__main__':
    t = time.time(); m, info = mesh_for({}); print(time.time()-t, len(m.faces), m.bounds.round(1).tolist(), info['camera'])

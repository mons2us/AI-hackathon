import numpy as np, cv2, json, sys, time, trimesh
from scipy.optimize import minimize
from multiprocessing import Pool
from cam2 import render, proj
from fit3_deform import deform
from warp2 import frame_mask
P = '/home/claude/gui-demo/10_입력_1차설계/examples/glasses/젠틀몬스터_구글_삼성_AI글래스.jpg'
im = cv2.imread(P); M, _ = frame_mask(im)
H, W = M.shape; S = 0.25
Ms = (cv2.resize(M, (int(W*S), int(H*S)), interpolation=cv2.INTER_AREA) > 0).astype(np.uint8)
def edges(m): return (m - cv2.erode(m, np.ones((3,3),np.uint8))).astype(bool)
DTp = cv2.distanceTransform((~edges(Ms)).astype(np.uint8), cv2.DIST_L2, 3)
Mb = {s: cv2.GaussianBlur(Ms.astype(np.float32), (0,0), s) for s in (4, 2)}
KP2 = np.array([[830,1088],[165,972]], float)
def score(mesh, info, x, sig=2):
    V = deform(mesh.vertices, x[7], x[8])
    r = render(trimesh.Trimesh(V, mesh.faces, process=False), x[:7], Ms.shape, S)
    rb = cv2.GaussianBlur(r.astype(np.float32), (0,0), sig); m = Mb[sig]
    siou = (rb*m).sum()/max((rb+m-rb*m).sum(), 1)
    er = edges(r)
    if er.sum() == 0: return -1, 0, 99
    DTr = cv2.distanceTransform((~er).astype(np.uint8), cv2.DIST_L2, 3)
    ch = 0.5*(np.minimum(DTp[er], 25).mean() + np.minimum(DTr[edges(Ms)], 25).mean())
    c = info['camera']; kp3 = np.array([[c['x'],0,c['z']],[-c['x'],0,c['z']]])
    e = np.sqrt(((proj(kp3, x[:7])-KP2)**2).sum(1)).mean()
    iou = (r.astype(bool) & Ms.astype(bool)).sum()/(r.astype(bool) | Ms.astype(bool)).sum()
    return siou - 0.01*ch - 0.0005*e, iou, ch
SC = np.array([.02,.02,.02,8,8,60,400.,1.5,1.5])
def refine(mesh, info, x, it):
    for sig in (4, 2):
        r = minimize(lambda z: -score(mesh, info, x+z*SC, sig)[0], np.zeros(9), method='Powell', options=dict(maxiter=it, xtol=1e-2, ftol=1e-5))
        x = x + r.x*SC
    return x, score(mesh, info, x)
def job(args):
    shape, x, it = args
    from shape import mesh_for
    try:
        m, info = mesh_for(shape)
    except Exception as e:
        return None
    x2, s = refine(m, info, np.array(x), it)
    return shape, x2.tolist(), [float(v) for v in s]
PR = {'h': (32,46), 'r_bo': (5,20), 'r_bi': (5,18), 'r_to': (1,8), 'r_ti': (4,14), 'taper': (0,.16), 'rim_t': (4,10), 'rim_o': (4,9),
      'rim_b': (3,8), 'rim_n': (2.5,6), 'bridge_dip': (0,10), 'bridge_h': (4,10), 'r_out_ti': (3,14),
      'T.h0': (10,20), 'T.h40': (9,18), 'T.h80': (7,14), 'T.bend_y': (105,125), 'T.bend_deg': (15,45), 'T.tip_len': (18,32)}
if __name__ == '__main__':
    from shape import S0
    def g(k): return S0['temple'][k[2:]] if k.startswith('T.') else S0[k]
    cur = {k: float(g(k)) for k in PR}
    st = json.load(open('fit3.json')); x = np.array(st['x'])
    log = open('fit4.log', 'w')
    def L(*a): print(time.strftime('%H:%M:%S'), *a, file=log, flush=True)
    with Pool(2) as pool:
        res = pool.map(job, [(cur, x.tolist(), 1500)])[0]
        _, x, s = res; best = (s[0], cur, np.array(x)); L('start', s)
        for rnd, frac in enumerate((0.2, 0.1, 0.05)):
            for k, (lo, hi) in PR.items():
                cands = [c for c in (cur[k]-(hi-lo)*frac, cur[k]+(hi-lo)*frac) if lo <= c <= hi]
                outs = pool.map(job, [(dict(cur, **{k: c}), best[2].tolist(), 200) for c in cands])
                for o in outs:
                    if o is None: continue
                    sh, x2, s2 = o
                    L(rnd, k, round(sh[k], 3), 'iou', round(s2[1], 4), 'ch', round(s2[2], 2), '*' if s2[0] > best[0] else '')
                    if s2[0] > best[0]:
                        best = (s2[0], sh, np.array(x2)); cur = sh
                json.dump(dict(shape=best[1], x=best[2].tolist(), score=best[0]), open('fit4.json', 'w'))
            o = pool.map(job, [(cur, best[2].tolist(), 1500)])[0]
            if o and o[2][0] > best[0]: best = (o[2][0], o[0], np.array(o[1]))
            L('round', rnd, 'best', best[0], json.dumps(cur))
            json.dump(dict(shape=best[1], x=best[2].tolist(), score=best[0]), open('fit4.json', 'w'))
    L('done')

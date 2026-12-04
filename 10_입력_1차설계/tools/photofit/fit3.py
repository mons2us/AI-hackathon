import numpy as np, cv2, json, sys
from scipy.optimize import minimize
from cam2 import render, proj
from shape import mesh_for
import trimesh
M = cv2.imread('mask.png', 0) > 0
H, W = M.shape; S = 0.25
Ms = cv2.resize(M.astype(np.uint8), (int(W*S), int(H*S)), interpolation=cv2.INTER_AREA).astype(np.float32)
d = json.load(open(sys.argv[1])); shape = d['shape']
mesh0, info = mesh_for(shape)
HY = 8.0
def deform(V, splay, tilt):
    V = V.copy()
    for sx in (1, -1):
        sel = (V[:, 1] > HY) & (np.sign(V[:, 0]) == sx)
        x0 = sx*66.0
        a = np.radians(splay)*sx
        dx, dy = V[sel, 0]-x0, V[sel, 1]-HY
        V[sel, 0] = x0 + dx*np.cos(a) + dy*np.sin(a)
        V[sel, 1] = HY - dx*np.sin(a) + dy*np.cos(a)
        t = np.radians(tilt)
        dy, dz = V[sel, 1]-HY, V[sel, 2]-20
        V[sel, 1] = HY + dy*np.cos(t) - dz*np.sin(t)
        V[sel, 2] = 20 + dy*np.sin(t) + dz*np.cos(t)
    return V
KP2 = np.array([[830,1088],[165,972]], float)
c = info['camera']; KP3 = np.array([[c['x'],0,c['z']],[-c['x'],0,c['z']]])
def score(x, sig=3, soft=True):
    q, sp, tl = x[:7], x[7], x[8]
    m = trimesh.Trimesh(deform(mesh0.vertices, sp, tl), mesh0.faces, process=False)
    r = render(m, q, Ms.shape, S).astype(np.float32); mm = Ms
    if soft: r = cv2.GaussianBlur(r, (0,0), sig); mm = cv2.GaussianBlur(Ms, (0,0), sig)
    iou = (r*mm).sum()/max((r+mm-r*mm).sum(), 1)
    e = np.sqrt(((proj(KP3, q)-KP2)**2).sum(1)).mean()
    return iou - 0.001*e, iou, e
P3 = np.array([[62.4,0,21.3],[-62.4,0,21.3],[0,1,23],[62.4,139.2,10.9],[-62.4,139.2,10.9],[35,1,-26],[-35,1,-26]], float)
P2 = np.array([[830,1088],[165,972],[550,1048],[1490,1075],[895,990],[800,1325],[360,1265]], float)
SC = np.array([.03,.03,.03,10,10,80,500.,2,2])
res = []
for f in (2500, 4000, 6000, 9000, 14000):
    K = np.array([[f,0,W/2],[0,f,H/2],[0,0,1]])
    ok, rv, tv = cv2.solvePnP(P3, P2, K, None, flags=cv2.SOLVEPNP_SQPNP)
    x = np.r_[rv.ravel(), tv.ravel(), f, 0, 0]
    for sig in (5, 2.5):
        r = minimize(lambda z: -score(x+z*SC, sig)[0], np.zeros(9), method='Powell', options=dict(maxiter=1500, xtol=1e-2, ftol=1e-6))
        x = x + r.x*SC
    s = score(x, soft=False)
    print('f0', f, '->', round(x[6]), 'iou', round(float(s[1]),4), 'kp', round(s[2],1), 'splay', round(x[7],1), 'tilt', round(x[8],1), flush=True)
    res.append((s[1]-0.001*s[2], x))
x = max(res, key=lambda t: t[0])[1]
json.dump(dict(shape=shape, x=x.tolist()), open('fit3.json','w'))

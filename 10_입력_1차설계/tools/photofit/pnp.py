import numpy as np, cv2, json
W, H = 1638, 2048
P3 = np.array([[62,0,21],[-62,0,21],[0,1,23],[62.4,139.2,10.9],[-62.4,139.2,10.9],[66.7,8.3,26.5],[35,1,-26],[-35,1,-26]], float)
P2 = np.array([[830,1088],[165,972],[545,1045],[1490,1075],[895,990],[1000,1040],[800,1325],[360,1265]], float)
best=None
for f in np.geomspace(1200, 30000, 60):
    K = np.array([[f,0,W/2],[0,f,H/2],[0,0,1]])
    ok, rv, tv = cv2.solvePnP(P3, P2, K, None, flags=cv2.SOLVEPNP_SQPNP)
    if not ok: continue
    ok, rv, tv = cv2.solvePnP(P3, P2, K, None, rv, tv, True, cv2.SOLVEPNP_ITERATIVE)
    pr, _ = cv2.projectPoints(P3, rv, tv, K, None)
    e = np.sqrt(((pr[:,0]-P2)**2).sum(1)).mean()
    if best is None or e < best[0]: best=(e,f,rv,tv,pr[:,0])
e,f,rv,tv,pr = best
print('mean err px', round(e,1), 'f', round(f), 'dist', np.linalg.norm(tv).round(0))
print(np.c_[P2, pr.round()].astype(int))
json.dump(dict(f=f, rv=rv.ravel().tolist(), tv=tv.ravel().tolist()), open('pnp.json','w'))

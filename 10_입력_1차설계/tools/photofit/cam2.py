import numpy as np, cv2
W, H = 1638, 2048
def proj(V, q):
    rv, tv, f = q[:3], q[3:6], q[6]
    K = np.array([[f,0,W/2],[0,f,H/2],[0,0,1]])
    p, _ = cv2.projectPoints(np.asarray(V, float), rv, tv, K, None)
    return p[:,0]
def render(mesh, q, shape, scale=1.0):
    uv = proj(mesh.vertices, q)*scale
    img = np.zeros(shape, np.uint8)
    tri = (uv[mesh.faces]*16).astype(np.int32)
    for t in tri: cv2.fillConvexPoly(img, t, 1, shift=4)
    return img

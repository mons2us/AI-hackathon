import numpy as np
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

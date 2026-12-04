"""사진 변형 v2: 테 바깥 경계만 안쪽으로 (렌즈 쪽 경계 고정), 다리는 위·아래 경계가 함께 안쪽으로 — 경계 변위를 부드럽게 보간해 전체를 매끄럽게 변형."""
import numpy as np, cv2, sys, json
from scipy import ndimage as ndi
def frame_mask(im):
    H, W = im.shape[:2]
    g = cv2.cvtColor(im, cv2.COLOR_BGR2GRAY)
    m = (g < 70).astype(np.uint8); m[int(.85*H):] = 0
    m = cv2.morphologyEx(m, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (15, 15)))
    n, lab, st, _ = cv2.connectedComponentsWithStats(m); m = (lab == 1 + np.argmax(st[1:, 4])).astype(np.uint8)
    bg = 1 - m; n2, lb = cv2.connectedComponents(bg); sizes = np.bincount(lb.ravel()); outer = lb[0, 0]
    for i in range(1, n2):
        if i != outer and sizes[i] < 4000: m[lb == i] = 1
    bg = 1 - m; n2, lb = cv2.connectedComponents(bg)
    return m, (lb != lb[0, 0]) & (lb > 0)
def warp(im, K, sig=10):
    H, W = im.shape[:2]
    m, holes = frame_mask(im); M = m.astype(bool)
    dist = cv2.distanceTransform(m, cv2.DIST_L2, 5)
    wfull = 2*ndi.maximum_filter(dist, size=81)
    ds = cv2.GaussianBlur(dist, (0, 0), 3)
    gy, gx = np.gradient(ds); nn = np.hypot(gx, gy) + 1e-6; gx, gy = gx/nn, gy/nn       # 안쪽(두께 중심) 방향
    er = cv2.erode(m, np.ones((3, 3), np.uint8)).astype(bool)
    edge = M & ~er
    near_hole = cv2.dilate(holes.astype(np.uint8), np.ones((5, 5), np.uint8)).astype(bool)
    e_in = edge & near_hole
    e_out = edge & ~near_hole
    rim = cv2.dilate(holes.astype(np.uint8), cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (121, 121))).astype(bool)
    X = np.arange(W)[None, :].repeat(H, 0).astype(np.float32)
    k = np.where(X < K['x_split'], K['front'], np.where(X < K['x_rear'], K['t_front'], K['t_rear'])).astype(np.float32)
    k = cv2.GaussianBlur(k, (0, 0), 25)
    mag = np.where(rim, (1 - k)*wfull, (1 - k)*wfull/2)
    Ux = np.where(e_out, gx*mag, 0).astype(np.float32); Uy = np.where(e_out, gy*mag, 0).astype(np.float32)
    Wt = (e_out | e_in).astype(np.float32)
    b = lambda a: cv2.GaussianBlur(a, (0, 0), sig)
    den = b(Wt) + 1e-6
    Ux, Uy = b(Ux)/den, b(Uy)/den
    conf = np.clip(b(Wt)/b(np.ones_like(Wt))*8, 0, 1)            # 경계에서 먼 곳은 0 으로
    Ux *= conf; Uy *= conf
    Yg, Xg = np.mgrid[0:H, 0:W].astype(np.float32)
    mapx, mapy = Xg - Ux, Yg - Uy
    plate = cv2.inpaint(im, cv2.dilate(m, np.ones((9, 9), np.uint8)), 7, cv2.INPAINT_TELEA)
    wim = cv2.remap(im, mapx, mapy, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
    a = cv2.remap(cv2.GaussianBlur(M.astype(np.float32), (0, 0), .8), mapx, mapy, cv2.INTER_LINEAR)[..., None]
    out = (wim*a + plate*(1 - a)).astype(np.uint8)
    return out, M, a[..., 0] > .5
if __name__ == '__main__':
    im = cv2.imread(sys.argv[1]); K = json.loads(sys.argv[3])
    out, M, M2 = warp(im, K)
    cv2.imwrite(sys.argv[2], out); print('frame px', M.sum(), '->', M2.sum())

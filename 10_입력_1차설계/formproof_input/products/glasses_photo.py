"""AI 글래스 최적화 후 '예상 사진' — 공식 사진을 최적 치수 비율대로 변형 (실제 촬영 아님).
테: 렌즈 쪽 경계 고정 · 바깥 경계만 안쪽으로 (림 두께 비율). 다리: 위 · 아래 경계 함께 (다리 높이 비율, 앞 · 뒤 구간).
경계 변위를 부드럽게 보간해 전체를 변형하고, 테가 줄어든 자리는 주변 배경으로 채움 (cv2.inpaint).
x_split / x_rear 는 공식 사진(1638 × 2048)에서 앞 테 · 다리 앞 · 다리 뒤 구간을 나누는 화면 x (px)."""
import numpy as np
import cv2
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


def after_photo(src, out, rim_ratio, h40_ratio, h80_ratio, x_split=990, x_rear=1250, crop=(760, 1560, 80, 1680)):
    im = cv2.imread(src)
    res, _, _ = warp(im, dict(front=rim_ratio, t_front=h40_ratio, t_rear=h80_ratio, x_split=x_split, x_rear=x_rear))
    y0, y1, x0, x1 = crop
    cv2.imwrite(out, res[y0:y1, x0:x1], [cv2.IMWRITE_JPEG_QUALITY, 88])
    cv2.imwrite(out.replace("_after", "_before"), im[y0:y1, x0:x1], [cv2.IMWRITE_JPEG_QUALITY, 88])
    return out

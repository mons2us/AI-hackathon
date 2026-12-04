import numpy as np, cv2, json, trimesh
from cam2 import render
from shape import mesh_for
import fit3_deform as F
im = cv2.imread('/home/claude/gui-demo/10_입력_1차설계/examples/glasses/젠틀몬스터_구글_삼성_AI글래스.jpg')
d = json.load(open('fit3.json')); x = np.array(d['x'])
m0, info = mesh_for({})          # 현재 1차 설계(사진 템플릿 원래 값)
best = None
for nm, msh in (('cur', m0),):
    V = F.deform(msh.vertices, x[7], x[8])
    r = render(trimesh.Trimesh(V, msh.faces, process=False), x[:7], im.shape[:2])
from warp2 import frame_mask
M, _ = frame_mask(im)
iou = (r.astype(bool) & M.astype(bool)).sum() / (r.astype(bool) | M.astype(bool)).sum()
o = im.copy()
ov = o.copy(); ov[r > 0] = (0.55*ov[r > 0] + 0.45*np.array([255, 140, 40])).astype(np.uint8)
cnt, _ = cv2.findContours(r, cv2.RETR_LIST, cv2.CHAIN_APPROX_NONE)
cv2.drawContours(ov, cnt, -1, (255, 110, 0), 3)
cv2.imwrite('overlay_A.jpg', ov[760:1560, 80:1680])
print('IoU', round(float(iou), 3))

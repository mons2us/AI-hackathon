import numpy as np, cv2, json, trimesh, sys
from cam2 import render
from shape import mesh_for
from fit3_deform import deform
from warp2 import frame_mask
im = cv2.imread('/home/claude/gui-demo/10_입력_1차설계/examples/glasses/젠틀몬스터_구글_삼성_AI글래스.jpg')
d = json.load(open(sys.argv[1])); x = np.array(d['x'])
m, info = mesh_for(d['shape'])
r = render(trimesh.Trimesh(deform(m.vertices, x[7], x[8]), m.faces, process=False), x[:7], im.shape[:2])
M, _ = frame_mask(im)
print('IoU full', round(float((r.astype(bool)&M.astype(bool)).sum()/(r.astype(bool)|M.astype(bool)).sum()),3))
ov = im.copy(); ov[r > 0] = (0.55*ov[r > 0] + 0.45*np.array([255,140,40])).astype(np.uint8)
cnt, _ = cv2.findContours(r, cv2.RETR_LIST, cv2.CHAIN_APPROX_NONE); cv2.drawContours(ov, cnt, -1, (255,110,0), 3)
cv2.imwrite(sys.argv[2], cv2.resize(ov[760:1560, 80:1680], None, fx=.5, fy=.5))

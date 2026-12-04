from lay import *
geo = G.template_geometry('gm', 50.0); M = Model(geo)
fixed = dict(camera=(1, 2.0), speakerR=(1, 104.0), speakerL=(-1, 104.0), mics=(0, 20.0), charge=(1, 112.0), hinge_wire=(0, 8.0))
A_ = dict(fixed, board=(1, 22.0), battery=(1, 58.0), antenna=(-1, 30.0))
D_ = dict(fixed, board=(1, 60.0), battery=(-1, 84.0), antenna=(-1, 30.0))
for nm, lay, sh in (('A 시트 없음', A_, None), ('A 시트 37-100 (보드 뒤부터)', A_, dict(side=1, y0=37, y1=100, t=.085)), ('A 시트 7-100 (보드 덮음)', A_, dict(side=1, y0=7, y1=100, t=.085)),
                    ('A 시트 7-120 0.1', A_, dict(side=1, y0=7, y1=120, t=.1)), ('보드 중간(y60) 시트 7-120 0.1', D_, dict(side=1, y0=7, y1=120, t=.1)), ('보드 중간 시트 없음', D_, None)):
    r, T = evaluate(M, lay, sh); print(nm, r['skin_T'], 'hot_y', r['hot_y'], 'nose', r['nose_pct'], 'ear diff', r['ear_diff_g'])

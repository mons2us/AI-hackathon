"""AI 글래스 결과 파일: 특허 ↔ 최적 비교 도면 (PNG · PDF) + 3D 파일 (STL).
입력은 저장된 계산 기록(run_*.json)의 장면 · 프레임 그대로 — 화면에 보인 형상 · 부품 · 구리 시트와 같은 자료."""
import base64, io, json, os
import numpy as np

def _u8(s): return np.frombuffer(base64.b64decode(s), np.uint8)
def _f32(s): return np.frombuffer(base64.b64decode(s), np.float32)
def _mesh(d):
    return _f32(d['v']).reshape(-1, 3), np.frombuffer(base64.b64decode(d['f']), np.uint32).reshape(-1, 3)

def _pick(memo, assets):
    """특허 상태 (장면 0 = assets, 'patent' 프레임) · 최적 상태 (마지막 장면, 'final' 프레임)."""
    ev = memo['events']; res = memo['result']
    pat = next(e for e in ev if e['kind'] == 'frame' and e['tag'] == 'patent')
    fin = next((e for e in ev if e['kind'] == 'frame' and e['tag'] == 'final_cad'), None) or next(e for e in ev if e['kind'] == 'frame' and e['tag'] == 'final')
    sc = [e for e in ev if e['kind'] == 'scene'][-1]
    none = next(e for e in ev if e['kind'] == 'frame' and e['tag'] == 'none')
    P = dict(frame=assets['frame'], wall=assets['wall'], parts=assets['parts'], moving=pat.get('parts') or none['parts'], rho=pat['rho'],
             shape=dict(len=1.0, h=1.0, w=1.0, gap=0.0, pod=1.0), swap=False, rec=res['fine']['patent'], mass=res['patent']['mass'])
    O = dict(frame=sc['frame'], wall=sc['wall'], parts=sc['parts'], moving=fin.get('parts'), rho=fin['rho'],
             shape=res['opt']['shape'], swap=res['opt']['swap'], lay=res['opt'].get('lay'), rec=dict(res['fine']['opt'], **{k: v for k, v in res.get('cad', {}).items() if k not in ('faces', 'starts', 'pick', 'free', 'free1', 'coarse', 'fine', 'seconds', 'evals', 'r_c', 'min_len')}), mass=res['opt']['mass'], cad=res.get('cad'))
    return P, O, res

def _raster(V, F, a, b, lo, hi, px=0.25):
    """삼각형을 평면 (a, b 축)에 투영해 채운 그림 → 외곽선 (mm)."""
    from PIL import Image, ImageDraw
    from skimage import measure
    W = int((hi[0] - lo[0])/px) + 3; H = int((hi[1] - lo[1])/px) + 3
    im = Image.new('L', (W, H), 0); dr = ImageDraw.Draw(im)
    P = np.stack([(V[:, a] - lo[0])/px + 1, (V[:, b] - lo[1])/px + 1], 1)
    for t in F:
        dr.polygon([tuple(P[t[0]]), tuple(P[t[1]]), tuple(P[t[2]])], fill=255)
    cs = measure.find_contours(np.asarray(im, np.float32)/255, 0.5)
    return [np.stack([c[:, 1]*px + lo[0] - px, c[:, 0]*px + lo[1] - px], 1) for c in cs if len(c) > 20]

def _wall_cu(S):
    w = _f32(S['wall']).reshape(-1, 3); r = _u8(S['rho'])[:len(w)]/255.0
    return w[r > 0.5]

def _box(d):
    V, _ = _mesh(d); return V.min(0), V.max(0)

def make(memo, assets, out):
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    from matplotlib.patches import Rectangle
    from matplotlib import font_manager as fm
    for f in ('NanumGothic', 'Noto Sans CJK KR', 'Noto Sans KR', 'Malgun Gothic', 'UnDotum'):
        if any(f in x.name for x in fm.fontManager.ttflist):
            plt.rcParams['font.family'] = f; break
    plt.rcParams['axes.unicode_minus'] = False
    os.makedirs(out, exist_ok=True)
    P, O, res = _pick(memo, assets)
    VP, FP = _mesh(P['frame']); VO, FO = _mesh(O['frame'])
    sh = O['shape']
    from . import parts as PT_
    def R_(k): return sh.get(k + '_r', sh[k])                                 # 오른쪽 다리 (없으면 왼쪽과 같음)
    RED, BLU, GRY = '#d62828', '#1f5fbf', '#8a94a3'
    fig = plt.figure(figsize=(16.54, 11.69), dpi=110)                       # A3 가로
    fig.text(0.03, 0.965, 'AI 글래스 — 특허 US 12,265,226 구조 ↔ 물리 최적 설계 비교 도면', fontsize=17, weight='bold')
    fig.text(0.03, 0.942, '회색 점선 = 특허 구조 (도면 비율), 파란 실선 = 최적 설계. 빨간 치수 = 바뀐 치수. 단위 mm. 앞 테 너비 153 mm 는 가정 (특허에 수치 없음).', fontsize=10.5, color='#333')
    # ---- 위: 3면도 (정면 x-z · 평면 x-y · 측면 y-z), 왼쪽 다리 (프로세서 · 배터리 쪽)
    views = [('정면도 (앞에서)', 0, 2, [0.03, 0.64, 0.36, 0.26]), ('측면도 (왼쪽 다리, 바깥에서 — 오른쪽 치수는 표)', 1, 2, [0.43, 0.64, 0.55, 0.26]), ('평면도 (위에서)', 0, 1, [0.02, 0.05, 0.22, 0.52])]
    for title, a, b, rect in views:
        ax = fig.add_axes(rect); ax.set_title(title, fontsize=12, loc='left')
        V = np.vstack([VP, VO]); lo = V[:, [a, b]].min(0) - 2; hi = V[:, [a, b]].max(0) + 2
        for c in _raster(VP, FP, a, b, lo, hi): ax.plot(c[:, 0], c[:, 1], '--', color=GRY, lw=1.0)
        for c in _raster(VO, FO, a, b, lo, hi): ax.plot(c[:, 0], c[:, 1], '-', color=BLU, lw=1.3)
        ax.set_aspect('equal'); ax.grid(alpha=0.15); ax.tick_params(labelsize=8)
        if a == 1:   # 측면도: 하우징 길이 · 높이 · 뒤 배터리 칸 높이
            y0, ye0, yeO = 4.0, 72.0, 4.0 + 68.0*sh['len']; top = 14.0
            ax.annotate('', (y0, top + 5), (yeO, top + 5), arrowprops=dict(arrowstyle='<->', color=RED, lw=1.2))
            ax.text((y0 + yeO)/2, top + 6.5, f'앞 하우징 길이 68 → {68*sh["len"]:.0f}', color=RED, ha='center', fontsize=10, weight='bold')
            zb = top - 20*sh['h']
            ax.annotate('', (yeO + 3, top), (yeO + 3, zb), arrowprops=dict(arrowstyle='<->', color=RED, lw=1.2))
            ax.text(yeO + 4.5, (top + zb)/2, f'높이 20 → {20*sh["h"]:.1f}', color=RED, fontsize=10, weight='bold', va='center')
            zp = top - 19*sh['pod']
            ax.annotate('', (172, top), (172, zp), arrowprops=dict(arrowstyle='<->', color=RED, lw=1.2))
            ax.text(170, zp - 3, f'뒤 배터리 칸 19 → {19*sh["pod"]:.1f}', color=RED, fontsize=10, weight='bold', ha='right')
            ax.set_xlim(-2, 182); ax.set_ylim(min(lo[1], zp - 7), top + 10)
        if a == 0 and b == 1:   # 평면도: 너비 · 앞쪽 머리 간격
            ax.text(0, 60, f'하우징 너비 8.5 → {8.5*sh["w"]:.1f}\n앞쪽 머리 간격 0 → {sh["gap"]:+.1f}'
                    + (' (머리 쪽으로)' if sh['gap'] < 0 else ''), color=RED, fontsize=10, weight='bold', va='center', ha='center')
    # ---- 아래: 왼쪽 다리 앞 하우징 단면 (위에서) — 부품 위치 · 구리 시트
    def section(ax, S, title):
        """진짜 단면: 하우징 높이 가운데(z = zc) 수평면으로 하우징 · 부품 메시를 자른 선 (축에 맞춘 상자가 아님 — 다리가 비스듬해서)."""
        import trimesh
        ax.set_title(title, fontsize=12, loc='left')
        zc = 14.0 - 10.0*S['shape']['h']                                         # 하우징 윗면 14, 높이 20·h 의 가운데
        def cut(d):
            V, F = _mesh(d); m = trimesh.Trimesh(V.astype(np.float64), F.astype(np.int64), process=False)
            sec = m.section(plane_origin=[0, 0, zc], plane_normal=[0, 0, 1])
            return [] if sec is None else [q for q in sec.discrete if len(q) > 2]
        H = [q for q in cut(S['frame']) if q[:, 0].mean() < -50 and q[:, 1].min() < 96]
        # 안쪽 벽선: 같은 형상의 부품 칸(빈 공간) 곡면을 같은 높이에서 자름 → 바깥 선과 사이가 하우징 벽
        from . import geom as GM
        GM.set_shape(S['shape']); cm = GM.cavity_mesh(0.4); GM.set_shape()
        sec = cm.section(plane_origin=[0, 0, zc], plane_normal=[0, 0, 1])
        C = [] if sec is None else [q for q in sec.discrete if len(q) > 2 and q[:, 0].mean() < -50 and q[:, 1].min() < 96]
        from matplotlib.path import Path as MPath
        for q in H:
            pth = np.vstack([q[:, :2]] + [c[::-1, :2] for c in C]); codes = []
            for k in [q] + C: codes += [MPath.MOVETO] + [MPath.LINETO]*(len(k) - 2) + [MPath.CLOSEPOLY]
            from matplotlib.patches import PathPatch
            ax.add_patch(PathPatch(MPath(pth, codes), fc='#d9dde3', ec='none', zorder=1))
            ax.plot(q[:, 0], q[:, 1], '-', color='#2b2f36', lw=1.0, zorder=2)
        for c in C: ax.plot(c[:, 0], c[:, 1], '-', color='#2b2f36', lw=0.8, zorder=2)
        w = _f32(S['wall']).reshape(-1, 3); r = _u8(S['rho'])[:len(w)] > 127
        cu = w[r & (np.abs(w[:, 2] - zc) <= 0.6) & (w[:, 0] < -50) & (w[:, 1] < 95)]
        ax.scatter(cu[:, 0], cu[:, 1], s=7, color='#e08a3c', label='구리 시트 (단면 위치)', zorder=4, marker='s', lw=0)
        ax.fill([], [], fc='#d9dde3', label='하우징 벽 (단면)')
        lab = []
        for p in S['moving'] or []:
            qs = cut(p)
            for q in qs: ax.fill(q[:, 0], q[:, 1], fc=p['color'], ec='k', lw=0.6, alpha=0.9, zorder=3)
            if qs:
                Q = np.vstack(qs); lab.append([Q[:, 1].mean(), Q[:, 1].mean(), Q[:, 0].max(), p['ko']])
        lab.sort()
        for i in range(1, len(lab)): lab[i][1] = max(lab[i][1], lab[i - 1][1] + 8)
        for yc, yt, xr, ko in lab:
            ax.annotate(ko, (xr, yc), (-54, yt), fontsize=8.5, va='center', arrowprops=dict(arrowstyle='-', color='#555', lw=0.6), zorder=4)
        ax.text(0.98, 0.105, f'z = {zc:.1f} mm 수평 단면\n(윗벽 · 아랫벽 시트는 펼친 그림)', transform=ax.transAxes, fontsize=7.5, va='bottom', ha='right', color='#555')
        lo = np.array([-82.0, 0.0]); hi = np.array([-56.0, 96.0])
        ax.annotate('머리 쪽', (-52, 90), (-62, 90), fontsize=8.5, color='#a55', va='center', arrowprops=dict(arrowstyle='->', color='#a55', lw=0.8))
        ax.set_xlim(lo[0], -34); ax.set_ylim(lo[1], hi[1]); ax.set_aspect('equal'); ax.grid(alpha=0.15); ax.tick_params(labelsize=8)
        r = S['rec']
        ax.text(0.02, 0.01, f'머리 쪽 면 {r["skin"]:.1f} °C · 기기 최고 {r["tmax"]:.1f} °C · 배터리 {r["batt"]:.1f} °C\n무게 {S["mass"]} g · 구리 두께 {r.get("t_um", 0):.0f} µm (0.5 mm 정밀 계산)',
                transform=ax.transAxes, fontsize=9, va='bottom', bbox=dict(fc='white', ec='#ccc'))
    ax1 = fig.add_axes([0.25, 0.05, 0.21, 0.52]); section(ax1, P, '단면 (위에서 자름) — 특허 구조')
    ax2 = fig.add_axes([0.47, 0.05, 0.21, 0.52]); section(ax2, O, '단면 (위에서 자름) — 최적 설계')
    ax2.legend(loc='upper right', bbox_to_anchor=(1.0, 0.90), fontsize=8.5, title='CAD 형상' if O.get('cad') else None, title_fontsize=8)
    # ---- 오른쪽 아래: 표 (치수 · 성능) + 표제란
    ax = fig.add_axes([0.70, 0.325, 0.28, 0.25]); ax.axis('off')
    pr, orr = P['rec'], O['rec']
    rows = [('항목', '특허 구조', '최적 설계'),
            ('(왼쪽 / 오른쪽 다리)', '', ''),
            ('앞 하우징 길이', '68 mm', f'{68*sh["len"]:.0f} / {68*R_("len"):.0f} mm'), ('하우징 높이', '20 mm', f'{20*sh["h"]:.1f} / {20*R_("h"):.1f} mm'),
            ('하우징 너비', '8.5 mm', f'{8.5*sh["w"]:.1f} / {8.5*R_("w"):.1f} mm'), ('앞쪽 머리 간격', '0 mm', f'{sh["gap"]:+.1f} / {R_("gap"):+.1f} mm'),
            ('뒤 배터리 칸 높이', '19 mm', f'{19*sh["pod"]:.1f} / {19*R_("pod"):.1f} mm'),
            *([('오른쪽 기판 64 위치 (y)', f'{sum(PT_.PARTS["board64"]["y"])/2:.0f} mm', f'{O["lay"]["board64"]:.0f} mm')] if O.get('lay') and 'board64' in O['lay'] else []),
            ('기판 62 · 배터리 60', '기판 머리 쪽 · 배터리 바깥', '배터리 머리 쪽 · 기판 바깥' if O['swap'] else '그대로'),
            ('시트 두께 (0.4 g)', f'{pr.get("t_um", 0):.0f} µm', f'{orr.get("t_um", 0):.0f} µm'),
            *([('구리 시트 CAD', '직사각형 2장', f'둥근 직사각형 {len(O["cad"]["faces"])}장 · R {O["cad"]["r_c"]:g} mm')] if O.get('cad') else []),
            ('머리 쪽 면 최고', f'{pr["skin"]:.1f} °C', f'{orr["skin"]:.1f} °C'), ('기기 최고 (프로세서)', f'{pr["tmax"]:.1f} °C', f'{orr["tmax"]:.1f} °C'),
            *([('바깥 옆면 최고', f'{pr["side_out"]:.1f} °C', f'{orr["side_out"]:.1f} °C')] if 'side_out' in pr and 'side_out' in orr else [('바깥 면 최고', f'{pr["outer"]:.1f} °C', f'{orr["outer"]:.1f} °C')]),
            ('배터리 60', f'{pr["batt"]:.1f} °C', f'{orr["batt"]:.1f} °C'),
            ('무게', f'{P["mass"]} g', f'{O["mass"]} g'),
            *([('부품 사이 최소 틈 (≥ 0.3)', f'{mf["patent"]["gap"]:.2f} mm', f'{mf["opt"]["gap"]:.2f} mm · 간섭 없음' if mf['opt']['ok'] else f'{mf["opt"]["gap"]:.2f} mm · 간섭')] if (mf := res.get('mfg')) else []),
            *([('무게 배분: 코받침 (좌 · 우 귀)', f'{bl["patent"]["nose"]} g ({bl["patent"]["ear_l"]} · {bl["patent"]["ear_r"]})', f'{bl["opt"]["nose"]} g ({bl["opt"]["ear_l"]} · {bl["opt"]["ear_r"]})')] if (bl := res.get('balance')) else [])]
    tb = ax.table(cellText=[r for r in rows], bbox=[0, 0, 1, 1], cellLoc='left', colWidths=[0.28, 0.36, 0.36])   # 행 수와 상관없이 칸 안에 (아래 펼친 그림과 겹치지 않게)
    tb.auto_set_font_size(False); tb.set_fontsize(7.6)
    for (i, j), c in tb.get_celld().items():
        if i == 0: c.set_facecolor('#1e2761'); c.get_text().set_color('white'); c.get_text().set_weight('bold')
        elif j == 2 and rows[i][1] != rows[i][2]: c.get_text().set_color(RED)
    if O.get('cad'):
        axp = fig.add_axes([0.70, 0.135, 0.28, 0.17]); axp.set_title('구리 시트 CAD — 벽면별 펼친 모양 (가로 = 앞뒤 y, 세로 = 위아래 z, mm)', fontsize=9.5, loc='left')
        from matplotlib.patches import FancyBboxPatch
        yo = 0.0; ticks = []
        for f in O['cad']['faces']:
            h = f['height'] or 8.0; r = f['r'] or 0.0
            axp.add_patch(FancyBboxPatch((f['y0'] + r, yo + r), f['length'] - 2*r, h - 2*r, boxstyle=f'round,pad={r}', fc='#e9a65a', ec='#8a4b10', lw=0.8))
            axp.text(f['y1'] + 2, yo + h/2, f"{f['side']} {f['face']}  {f['length']:.0f}×{h:.0f}" + (f'  R{r:g}' if r else '  (폭 전체)'), fontsize=7.2, va='center')
            yo += h + 3
        axp.set_xlim(0, 200); axp.set_ylim(-2, yo); axp.set_aspect('equal'); axp.tick_params(labelsize=7); axp.grid(alpha=0.15)
    ax = fig.add_axes([0.70, 0.0, 0.28, 0.085]); ax.axis('off')
    ax.text(0, 0.42, '조건 (가정): 프로세서 0.4 W · 프로젝터 0.15 W · 실온 25 °C · 바깥 대류 10 W/m²K · 피부 34 °C. \n0.5 mm 격자 약 50만 칸 3D 열전도 정밀 계산. '
            '절대 온도는 실측 · 상용 툴로 확인 필요.\n부품 크기 · 배터리 용량은 특허와 같음.', fontsize=8.2, color='#444', transform=ax.transAxes)
    ax.add_patch(Rectangle((0.0, -0.05), 1.0, 0.30, transform=ax.transAxes, fc='none', ec='#1e2761', lw=1.2, clip_on=False))
    ax.text(0.01, 0.05, 'FormProof · 물리 기반 자동 설계 | AI 글래스 왼쪽 다리 방열 배치 | 자동 생성',
            fontsize=8.6, transform=ax.transAxes, color='#1e2761', weight='bold')
    png = os.path.join(out, 'glasses_drawing.png'); pdf = os.path.join(out, 'glasses_drawing.pdf')
    fig.savefig(png, dpi=110); fig.savefig(pdf); plt.close(fig)
    # ---- 3D 파일: 최적 하우징 (3D 프린트용), 최적 조립 (하우징 + 부품 + 구리), 특허 하우징
    import trimesh
    def tm(d): v, f = _mesh(d); return trimesh.Trimesh(v.astype(np.float64), f.astype(np.int64), process=False)
    tm(O['frame']).export(os.path.join(out, 'glasses_opt_housing.stl'))
    tm(P['frame']).export(os.path.join(out, 'glasses_patent_housing.stl'))
    asm = [tm(O['frame'])] + [tm(p) for p in (O['parts'] or []) + (O['moving'] or [])]
    trimesh.util.concatenate(asm).export(os.path.join(out, 'glasses_opt_assembly.stl'))
    if O.get('cad'):
        from . import cad as CD
        fx = {('왼쪽', CD.FACE_KO[f]): i for i, (s_, f) in enumerate(CD.FACES) if s_ < 0}; fx.update({('오른쪽', CD.FACE_KO[f]): i for i, (s_, f) in enumerate(CD.FACES) if s_ > 0})
        pp = {fx[(f['side'], f['face'])]: [f['y0'], f['y1'], f['z0'] or 0.0, f['z1'] or 8.0] for f in O['cad']['faces']}
        CD.dxf(pp, os.path.join(out, 'glasses_copper_sheet.dxf'), O['rec'].get('t_um', 0))
    return dict(dxf='glasses_copper_sheet.dxf', png='glasses_drawing.png', pdf='glasses_drawing.pdf', stl='glasses_opt_housing.stl', asm='glasses_opt_assembly.stl', patent_stl='glasses_patent_housing.stl')

if __name__ == '__main__':
    import sys, time
    from . import study
    t = time.time()
    memo = json.load(open(sys.argv[1], encoding='utf-8'))
    A = json.load(open(study.ASSET, encoding='utf-8'))
    print(make(memo, A, sys.argv[2]), round(time.time() - t, 1), 's')

"""AI 글래스 비교 도면 — 초기(회색 점선) · 최적(검정 실선) 외곽선 겹침, 바뀐 치수 빨간색 'a → b', 다리 단면 A-A.

외곽선 = CAD 메시를 각 평면에 투영해 채운 뒤 경계선만 그림 (공학 도면처럼 선으로).
치수 위치는 메시 단면에서 직접 잼 (그림과 숫자가 같은 형상에서 나오도록)."""
import numpy as np


def _mesh(body, tol=0.1):
    import trimesh
    vs, fs = body.val().tessellate(tol, 0.3)
    return trimesh.Trimesh(np.array([[v.x, v.y, v.z] for v in vs]), np.array(fs), process=False)


def outline(mesh, i, j, ppm=10.0):
    """(i, j) 평면 투영 외곽선 (mm) 목록 — 바깥 + 구멍(렌즈 자리)."""
    import cv2
    P = mesh.vertices[:, [i, j]]
    lo = P.min(0) - 2
    hi = P.max(0) + 2
    n = np.ceil((hi - lo) * ppm).astype(int) + 1
    img = np.zeros((n[1], n[0]), np.uint8)
    T = ((P[mesh.faces] - lo) * ppm * 16).astype(np.int32)
    for t in T:
        cv2.fillConvexPoly(img, t, 1, shift=4)
    img = cv2.morphologyEx(img, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))
    cnts, _ = cv2.findContours(img, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE)
    out = []
    for c in cnts:
        if len(c) < 4:
            continue
        p = c[:, 0, :].astype(float) / ppm + lo
        out.append(np.vstack([p, p[:1]]))
    return out


def section(mesh, y):
    """y = 일정 평면 단면 (x, z) 다각형 목록."""
    s = mesh.section(plane_origin=[0, y, 0], plane_normal=[0, 1, 0])
    if s is None:
        return []
    return [np.asarray(d)[:, [0, 2]] for d in s.discrete]


def _span(mesh, y, side=1):
    """y 단면에서 한쪽 다리의 x · z 범위."""
    pts = [p for p in section(mesh, y) if np.sign(p[:, 0].mean()) == side]
    if not pts:
        return None
    a = np.vstack(pts)
    return a[:, 0].min(), a[:, 0].max(), a[:, 1].min(), a[:, 1].max()


def _dim(ax, p, q, off, text, color, horiz, fs=8):
    """치수선: p, q (mm) 사이, off 만큼 띄워서. horiz = 가로 치수."""
    p, q = np.asarray(p, float), np.asarray(q, float)
    if horiz:
        y = off
        ax.plot([p[0], p[0]], [p[1], y], color=color, lw=.5)
        ax.plot([q[0], q[0]], [q[1], y], color=color, lw=.5)
        ax.annotate("", (p[0], y), (q[0], y), arrowprops=dict(arrowstyle="<->", color=color, lw=.7, shrinkA=0, shrinkB=0))
        ax.text((p[0] + q[0]) / 2, y + .8, text, color=color, fontsize=fs, ha="center", va="bottom")
    else:
        x = off
        ax.plot([p[0], x], [p[1], p[1]], color=color, lw=.5)
        ax.plot([q[0], x], [q[1], q[1]], color=color, lw=.5)
        ax.annotate("", (x, p[1]), (x, q[1]), arrowprops=dict(arrowstyle="<->", color=color, lw=.7, shrinkA=0, shrinkB=0))
        ax.text(x + .8, (p[1] + q[1]) / 2, text, color=color, fontsize=fs, ha="left", va="center")


RED, GRAY, INK = "#d62828", "#9aa0a6", "#1f2328"


def _lab(a, b, unit="mm", nd=1):
    if b is None or abs(a - b) < 10 ** -nd / 2:
        return f"{a:.{nd}f}", INK
    return f"{a:.{nd}f} → {b:.{nd}f}", RED


def compare(init, opt, png, pdf=None, title="", changes=None):
    """init / opt = dict(body, info, geo, vars={id: 값}). opt 가 None 이면 초기 도면만."""
    from ..mplkr import pyplot
    plt = pyplot()
    mi = _mesh(init["body"])
    mo = _mesh(opt["body"]) if opt else None
    vi, vo = init["vars"], (opt["vars"] if opt else {})
    fig = plt.figure(figsize=(18, 10.5))
    gs = fig.add_gridspec(2, 3, width_ratios=[1.45, 1.0, 1.6], height_ratios=[1, 1], wspace=.18, hspace=.28)
    axF, axT, axS, axA = fig.add_subplot(gs[0, 0]), fig.add_subplot(gs[:, 1]), fig.add_subplot(gs[0, 2]), fig.add_subplot(gs[1, 2])
    axL = fig.add_subplot(gs[1, 0])
    views = ((axF, 0, 2, "정면"), (axT, 0, 1, "위 (앞 = 아래)"), (axS, 1, 2, "옆 (앞 = 왼쪽)"))
    for ax, i, j, ttl in views:
        for c in outline(mi, i, j):
            ax.plot(c[:, 0], c[:, 1], color=GRAY if mo is not None else INK, lw=1.0 if mo is not None else 1.1,
                    ls=(0, (4, 2)) if mo is not None else "-")
        if mo is not None:
            for c in outline(mo, i, j):
                ax.plot(c[:, 0], c[:, 1], color=INK, lw=1.1)
        ax.set_aspect("equal")
        ax.set_title(ttl, fontsize=11)
        ax.tick_params(labelsize=7)
        ax.grid(alpha=.15)
    m_last = mo if mo is not None else mi
    info = (opt or init)["info"]
    # ---- 정면: 림(위) 두께 at 렌즈 가운데, 카메라
    cx = info["cx"]
    L = (opt or init)["geo"]["lens"]
    lens_top = float(L[:, 1].max())
    cx = -cx
    sx = m_last.section(plane_origin=[cx, 0, 0], plane_normal=[1, 0, 0])
    a = np.vstack([np.asarray(d) for d in sx.discrete])
    a = a[a[:, 1] < 12]
    ztop = float(a[:, 2].max())
    dy = a[a[:, 2] > lens_top][:, 1]
    t, c_ = _lab(vi["rim"], vo.get("rim"))
    _dim(axF, (cx, lens_top), (cx, ztop), cx, "", c_, False)
    axF.annotate(f"림 두께 {t}", (cx, (lens_top + ztop) / 2), (cx + 4, ztop + 9), fontsize=9, color=c_, arrowprops=dict(arrowstyle="-", lw=.5, color=c_))
    W_ = float(np.ptp(m_last.vertices[:, 0]))
    _dim(axF, (m_last.vertices[:, 0].min(), -30), (m_last.vertices[:, 0].max(), -30), -36, f"전체 폭 {W_:.1f}", INK, True)
    cam = info["camera"]
    axF.add_patch(plt.Circle((cam["x"], cam["z"]), 2.0, fc="#7fb69a", ec=INK, lw=.5))
    axF.annotate("카메라", (cam["x"], cam["z"]), (cam["x"] - 8, cam["z"] + 12), fontsize=8, arrowprops=dict(arrowstyle="-", lw=.5))
    axF.set_ylim(-45, 45)
    # ---- 위: 다리 두께 (y = 60), 테 깊이 (x = 0 브리지 옆 렌즈 가운데)
    sp = _span(m_last, 60.0)
    if sp:
        t, c_ = _lab(vi["t"], vo.get("t"))
        _dim(axT, (sp[0], 60), (sp[1], 60), 60, "", c_, True)
        axT.annotate(f"다리 두께\n{t}", (sp[0], 60), (sp[0] - 34, 75), fontsize=9, color=c_, ha="center", arrowprops=dict(arrowstyle="-", lw=.5, color=c_))
    t, c_ = _lab(vi["depth"], vo.get("depth"))
    _dim(axT, (-cx, dy.min()), (-cx, dy.max()), -cx, "", c_, False)
    axT.annotate(f"테 깊이 {t}", (-cx, dy.max()), (-cx - 6, 30), fontsize=9, color=c_, ha="center", arrowprops=dict(arrowstyle="-", lw=.5, color=c_))
    # ---- 옆: 다리 높이 y = 40 / 80, 부품실
    for y, k, nm in ((40.0, "h40", "앞쪽 높이"), (80.0, "h80", "뒤쪽 높이")):
        sp = _span(m_last, y)
        if sp:
            t, c_ = _lab(vi[k], vo.get(k))
            _dim(axS, (y, sp[2]), (y, sp[3]), sp[3] + 6 if y < 60 else sp[2] - 9, f"{nm} {t}", c_, True)
            if y == 40.0:
                axS.plot([y, y], [-22, sp[3] + 2], color="#5b8def", lw=.8, ls="-.")
    for p in info["pods"]:
        if p["side"] > 0:
            axS.add_patch(plt.Rectangle((p["y0"], p["z"] - p["h"] / 2), p["y1"] - p["y0"], p["h"], fill=False, ec="#e4572e", ls="--", lw=.8))
            axS.text(p["y0"] + 2, p["z"] - p["h"] / 2 - 4.5, "부품실 (SoC · 배터리)", fontsize=8, color="#e4572e")
    # 단면 표시선 A-A (y = 40)
    YA = 40.0
    axS.text(YA + 1, -20, "A", fontsize=10, color="#5b8def")
    axS.set_ylim(-35, 40)
    # ---- 단면 A-A: 오른쪽 다리 (y = 40)
    for msh, col, ls in ((mi, GRAY if mo is not None else INK, (0, (4, 2)) if mo is not None else "-"), (mo, INK, "-")):
        if msh is None:
            continue
        for pgn in section(msh, YA):
            if pgn[:, 0].mean() > 0:
                axA.plot(pgn[:, 0], pgn[:, 1], color=col, ls=ls, lw=1.2)
    sp = _span(m_last, YA)
    if sp:
        x0, x1, z0, z1 = sp
        axA.add_patch(plt.Rectangle((x0 + 1, z0 + 1), (x1 - x0) - 2, (z1 - z0) - 2, fc="#fde2d6", ec="#e4572e", lw=.6))
        axA.annotate("부품실 (벽 1 mm)", ((x0 + x1) / 2 + .5, z0 + 3), (x1 + 8, z0 - 2), fontsize=8, color="#b23a0e", ha="center", arrowprops=dict(arrowstyle="-", lw=.5, color="#b23a0e"))
        spr = (opt or init)["geo"].get("spreader")
        t0 = vi.get("sp_t", 0.0)
        t1 = vo.get("sp_t", t0) if opt else t0
        if spr or t1 > 0:
            axA.add_patch(plt.Rectangle((x0 + 1.05, z0 + 1), .35, (z1 - z0) - 2, fc="#3c3c3c", ec="none"))
            ttxt, tc = _lab(t0, t1, nd=2)
            Ltxt, _ = _lab(vi.get("sp_L", 0), vo.get("sp_L") if opt else None, nd=0)
            axA.annotate(f"흑연 방열 시트\n두께 {ttxt}\n길이 {Ltxt}", (x0 + 1.2, (z0 + z1) / 2), (x0 - 9, z1 + 2), fontsize=8, color=tc,
                         arrowprops=dict(arrowstyle="-", lw=.5, color=tc), ha="center")
        t, c_ = _lab(vi["t"], vo.get("t"))
        _dim(axA, (x0, z0), (x1, z0), z0 - 3, f"{t}", c_, True)
        t, c_ = _lab(vi["h40"], vo.get("h40"))
        _dim(axA, (x1, z0), (x1, z1), x1 + 2.5, f"{t}", c_, False)
        axA.text(x1 + 2.5, z1 + 1.5, "", fontsize=1)
        axA.set_xlim(x0 - 16, x1 + 14)
        axA.set_ylim(z0 - 7, z1 + 12)
    axA.set_aspect("equal")
    axA.set_title(f"단면 A-A (y = {YA:.0f}, 오른쪽 다리 · 부품실)", fontsize=11)
    axA.tick_params(labelsize=7)
    # ---- 범례 · 변경 표
    axL.axis("off")
    rows = changes or []
    if mo is not None:
        axL.plot([.02, .1], [.95, .95], color=GRAY, ls=(0, (4, 2)), lw=1.2, transform=axL.transAxes)
        axL.text(.12, .95, "초기 (사진 기반 1차 설계)", fontsize=10, va="center", transform=axL.transAxes)
        axL.plot([.52, .6], [.95, .95], color=INK, lw=1.2, transform=axL.transAxes)
        axL.text(.62, .95, "최적 설계", fontsize=10, va="center", transform=axL.transAxes)
    y = .83
    for nm, a, b, unit in rows:
        ch = b is not None and abs(a - b) > 1e-6
        axL.text(.02, y, nm.split(" (")[0], fontsize=10, transform=axL.transAxes)
        axL.text(.55, y, f"{a:g} → {b:g} {unit}" if ch else f"{a:g} {unit}", fontsize=10, color=RED if ch else INK, transform=axL.transAxes)
        y -= .085
    fig.suptitle(title, fontsize=13)
    fig.savefig(png, dpi=150, bbox_inches="tight")
    if pdf:
        fig.savefig(pdf, bbox_inches="tight")
    plt.close(fig)

"""치수 최적화 (TV 스탠드 · AI 글래스 · 템플릿 거치대) — 초기 설계와 같은 물리 계산(정역학 · 복셀 FEM · 열 · 진동 전달)을
치수를 바꿔 가며 반복 호출해, 고른 기준을 모두 만족하면서 가장 가벼운 치수를 찾는다.

방법 (대리 모델 · 학습 없음, 매 단계가 정밀 계산):
  1. 민감도: 치수를 하나씩 조금 바꿔 정밀 계산 → 무게 · 기준마다 기울기 (유한 차분)
  2. 개선 단계: 기울기로 세운 선형 근사에서 '기준 위반 최소 → 무게 최소' 선형계획(LP) 을 신뢰 구간 안에서 풀고,
     그 치수를 정밀 계산. 좋아지면 받아들이고 구간을 넓힘, 아니면 좁힘. 기울기는 매 계산 결과로 고침 (Broyden).
  3. 끝: 계산한 후보 중 기준을 모두 만족한 가장 가벼운 것 (없으면 위반이 가장 작은 것) = 최적 설계.
     그 후보의 CAD · 도면 · 판정은 정밀 계산 결과 그대로 (opt_final.*).

같은 문제(제품 · 템플릿 · 초기 치수 · 고른 기준 · 기준값)는 결과 DB(memo)에 저장해 다음부터 계산 기록을 재생 (cached=True).
미리 채우기: python -m formproof_input.dimopt --fill   (AI 글래스 기본 예시 — 한 번 약 4 분)
"""
import contextlib
import copy
import json
import os
import re
import shutil
import time

import numpy as np

from . import memo
from . import progress
from . import stage

VERSION = "dimopt-v4"   # v4: 프레임마다 분포(heat) — v3 기록에는 분포가 없어 다시 계산
W_PEN = 10.0          # 기준 위반 1 (= 기준값의 100 %) 의 벌점, 무게 1 (= 처음 무게) 기준
MARGIN = 0.02         # 선형 근사에서 기준값보다 2 % 안쪽을 목표 (비선형 오차 여유)
HIDDEN_HARD = ("interlayer",)   # 화면에서 고를 수 없지만 늘 지키는 기준 (3D 프린팅 층 사이 강도)
APPEAR = 0.20         # AI 글래스 외관 한계: 사진 디자인 치수 ±20 %
BUDGET = dict(glasses=22)   # 정밀 계산 횟수 (치수 7개라 민감도 8회 + 개선 14회)


# ------------------------------------------------------------------ 결과 읽기
BIKE_LABEL = dict(transmissibility=("흔들림", "배"), f1=("떨림 주파수", "Hz"), stress=("충격 때 걸리는 힘", "MPa"),
                  interlayer=("층 사이 강도", "MPa"))


def rows_of(rep):
    """판정 행: key, label, value, unit, op, limit, ok, ref (제품 judge · 템플릿 checks 를 같은 형식으로)."""
    J = rep.get("judge")
    if J and J.get("rows"):
        return [dict(key=r["key"], label=r["name"], value=r["value"], unit=r.get("unit", ""), op=r["op"], limit=r["limit"],
                     ok=bool(r["ok"]), ref=bool(r.get("ref") or r.get("reference"))) for r in J["rows"]]
    out = []
    for k, c in ((rep.get("first_design_check") or {}).get("checks") or {}).items():
        op, L = c["limit"].split()[:2]
        lab, unit = BIKE_LABEL.get(k, (k, ""))
        out.append(dict(key=k, label=lab, value=c["value"], unit=unit, op=op, limit=float(L), ok=bool(c["pass"]),
                        ref=bool(c.get("reference"))))
    return out


def violation(r):
    """기준 위반 (기준값 대비 비율). ≤ 0 이면 충족."""
    L = float(r["limit"]) or 1.0
    v = float(r["value"])
    return (v - L) / abs(L) if r["op"] == "<=" else (L - v) / abs(L)


# ------------------------------------------------------------------ 제품별 연결 (치수 → 정밀 계산)
class Adapter:
    product = ""
    vars = []           # dict(id, label, unit, lo, hi, x0, d)

    def evaluate(self, x, out):
        raise NotImplementedError

    def mass(self, rep):
        return float(rep["cad"]["mass_g"])

    def show(self, x):
        return [dict(id=v["id"], label=v["label"], value=round(float(xi), v.get("d", 1)), unit=v["unit"]) for v, xi in zip(self.vars, x)]


class TVAdapter(Adapter):
    product = "tv"

    def __init__(self, conf, rep):
        from .products import tv_stand as T
        self.T = T
        self.tv = rep["extra"]["tv"]
        self.tid = rep["template"]["id"]
        self.zc = float(rep["extra"]["zc"])
        F = T.FIRST
        k = T.stand_dims(self.tv)["base_d"] / F["base_d"]        # 화면 크기 배율 (27형 = 1)
        self.k = k
        self.vars = [dict(id="base_d", label="받침 지름", unit="mm", lo=260 * k, hi=560 * k, x0=F["base_d"] * k, d=0),
                     dict(id="caster_frac", label="바퀴 원 / 받침 지름", unit="", lo=0.30, hi=0.47, x0=F["caster_frac"], d=2),
                     dict(id="pole_d", label="기둥 지름", unit="mm", lo=22 * k, hi=48 * k, x0=F["pole_d"] * k, d=1)]
        self.sig = dict(tid=self.tid, tv={a: self.tv.get(a) for a in ("size_in", "W", "H", "D", "mass_kg")}, zc=self.zc, first=F)

    def evaluate(self, x, out):
        T = self.T
        F0 = dict(T.FIRST)
        T.FIRST.update(base_d=float(x[0]) / self.k, caster_frac=float(x[1]), pole_d=float(x[2]) / self.k)
        try:
            return T._design(self.tv, self.tid, self.zc, out, True)
        finally:
            T.FIRST.clear()
            T.FIRST.update(F0)


GM_FRONT = ("h0", "h40")
GM_REAR = ("h80", "h_b", "tip_h")
GM_RIM = ("rim", "rim_t", "rim_o", "rim_b", "rim_n")


class GlassesAdapter(Adapter):
    product = "glasses"

    def __init__(self, conf, rep):
        from .products import glasses as G
        self.G = G
        tid = rep["template"]["id"]
        self.style = tid.split("-", 1)[1] if "-" in tid else "gm"
        if self.style != "gm":
            raise ValueError(f"이 글래스 형상({self.style})은 치수 최적화가 아직 없습니다 (스퀘어 뿔테 gm 만)")
        m = re.search(r"렌즈 (\d+)", rep["template"].get("name", ""))
        self.lw = float(m.group(1)) if m else 50.0
        S = G.STYLES["gm"]
        tp = S["temple"]
        # 외관 한계: 사진(공식) 디자인 치수의 ±20 % 안에서만 (디자인 유지) + 방열 시트(흑연, SoC 쪽 다리 안) 두께 · 길이
        A = APPEAR
        self.vars = [dict(id="t", label="다리 두께", unit="mm", lo=tp["t"] * (1 - A), hi=tp["t"] * (1 + A), x0=tp["t"], d=1),
                     dict(id="h40", label="다리 앞쪽 높이 (부품실)", unit="mm", lo=tp["h40"] * (1 - A), hi=tp["h40"] * (1 + A), x0=tp["h40"], d=1),
                     dict(id="h80", label="다리 뒤쪽 높이", unit="mm", lo=tp["h80"] * (1 - A), hi=tp["h80"] * (1 + A), x0=tp["h80"], d=1),
                     dict(id="rim", label="림(테) 두께", unit="mm", lo=S["rim"] * (1 - A), hi=S["rim"] * (1 + A), x0=S["rim"], d=1),
                     dict(id="depth", label="테 깊이", unit="mm", lo=S["depth"] * (1 - A), hi=S["depth"] * (1 + A), x0=S["depth"], d=1),
                     dict(id="sp_t", label="방열 시트 두께 (흑연)", unit="mm", lo=0.0, hi=0.10, x0=0.0, d=3),
                     dict(id="sp_L", label="방열 시트 길이 (SoC 뒤, 두께 0 이면 의미 없음)", unit="mm", lo=10.0, hi=100.0, x0=60.0, d=0)]
        self.sig = dict(style=self.style, lw=self.lw, S={k: v for k, v in S.items() if k != "note"},
                        temple_t=G.TEMPLE_T, rim_extra=G.RIM_EXTRA)

    def evaluate(self, x, out):
        with self.patched(x) as geo:
            return self.G._design(geo, out, True)

    def finalize(self, run_dir, x0, x1):
        """초기(사진 치수) · 최적 형상 겹침 비교 도면 (opt_final_drawing.*) + 공식 사진 기반 최적화 후 예상 사진."""
        from .products import glasses_draw, glasses_photo
        G = self.G
        ids = [v["id"] for v in self.vars]

        def pack(x):
            with self.patched(x) as geo:
                body, lenses, info = G.build(geo)
                return dict(body=body, info=info, geo=geo, vars=dict(zip(ids, map(float, x))))
        A, B = pack(x0), pack(x1)
        ch = [(v["label"], round(float(a), v.get("d", 1)), round(float(b), v.get("d", 1)), v["unit"]) for v, a, b in zip(self.vars, x0, x1)]
        glasses_draw.compare(A, B, os.path.join(run_dir, "opt_final_drawing.png"), os.path.join(run_dir, "opt_final_drawing.pdf"),
                             title="AI 글래스 — 초기(사진 기반, 회색 점선) 대비 최적 설계(검정 실선) · 단위 mm", changes=ch)
        out = ["opt_final_drawing.png", "opt_final_drawing.pdf"]
        ref = G.REF_PHOTOS.get(self.style)
        if ref and os.path.exists(ref):
            r = dict(zip(ids, map(float, x1)))
            r0 = dict(zip(ids, map(float, x0)))
            glasses_photo.after_photo(ref, os.path.join(run_dir, "opt_photo_after.jpg"), r["rim"] / r0["rim"], r["h40"] / r0["h40"], r["h80"] / r0["h80"])
            out += ["opt_photo_after.jpg", "opt_photo_before.jpg"]
        return out

    @contextlib.contextmanager
    def patched(self, x):
        """치수 x 의 형상 (STYLES 를 잠시 바꾼 상태에서 geo · build 를 써야 함 — build_gm 도 STYLES 를 읽음)."""
        G = self.G
        S0 = G.STYLES["gm"]
        S = copy.deepcopy(S0)
        t, h40, h80, rim, depth, sp_t, sp_L = map(float, x)
        tp = S["temple"]
        tp["t"] = t
        for k in GM_FRONT:
            tp[k] = S0["temple"][k] * h40 / S0["temple"]["h40"]
        for k in GM_REAR:
            tp[k] = S0["temple"][k] * h80 / S0["temple"]["h80"]
        for k in GM_RIM:
            S[k] = S0[k] * rim / S0["rim"]
        S["depth"] = depth
        G.STYLES["gm"] = S
        try:
            geo = G.template_geometry("gm", self.lw)
            geo["spreader"] = dict(t=sp_t, L=sp_L) if sp_t > 1e-4 and sp_L > 0.5 else None
            yield geo
        finally:
            G.STYLES["gm"] = S0


class BikeAdapter(Adapter):
    product = "bike"

    def __init__(self, conf, rep, only=None):
        from . import pipeline, spec_table
        self.P = pipeline
        self.text = (rep.get("input") or {}).get("text") or ""
        self.tid = rep["template"]["id"]
        self.sp = spec_table.spec_params("bike", conf.get("rows") or [])
        pk = pipeline.bike_pick(self.text, None, None, self.tid, params_override=(self.sp or {}).get("bike"))
        p = pk["spec"]["template"]["params"]
        from . import look as LK
        if p.get("look"):
            self.vars = [dict(id="look_arm_w", label="팔 폭", unit="mm", lo=8.0, hi=28.0, x0=p.get("look_arm_w") or LK.ARM_W, d=1),
                         dict(id="look_arm_t", label="팔 두께", unit="mm", lo=4.0, hi=18.0, x0=p.get("look_arm_t") or LK.ARM_T, d=1)]
        else:
            self.vars = [dict(id="arm_t", label="팔 두께", unit="mm", lo=3.0, hi=14.0, x0=p["arm_t"], d=1),
                         dict(id="clamp_w", label="클램프 · 팔 폭", unit="mm", lo=12.0, hi=32.0, x0=p["clamp_w"], d=1),
                         dict(id="ring_t", label="클램프 링 두께", unit="mm", lo=3.0, hi=8.0, x0=p["ring_t"], d=1)]
        if only:                                        # 비교용: 일부 치수만 (예: 클램프는 그대로 두고 팔만)
            self.vars = [v for v in self.vars if v["id"] in only]
        self.sig = dict(tid=self.tid, params={k: v for k, v in p.items()})

    def evaluate(self, x, out):
        sp = copy.deepcopy(self.sp or {})
        bk = dict(sp.get("bike") or {})
        bk.update({v["id"]: round(float(xi), 2) for v, xi in zip(self.vars, x)})
        sp["bike"] = bk
        return self.P._design(self.text, None, None, self.tid, out, True, "bike", spec_params=sp)


def adapter_for(run_dir, only=None):
    with open(os.path.join(run_dir, "design_spec_confirmed.json"), encoding="utf-8") as f:
        conf = json.load(f)
    with open(os.path.join(run_dir, "report.json"), encoding="utf-8") as f:
        rep = json.load(f)
    prod = conf.get("product")
    tid = (conf.get("template") or {}).get("id")
    if prod == "tv":
        return TVAdapter(conf, rep), conf
    if prod == "glasses":
        return GlassesAdapter(conf, rep), conf
    if prod == "bike" and tid != "P01":
        return BikeAdapter(conf, rep, only), conf
    raise ValueError(f"치수 최적화 대상이 아닙니다: {prod} {tid}")


# ------------------------------------------------------------------ 최적화
def _lp(c, A_ub, b_ub, bounds):
    from scipy.optimize import linprog
    r = linprog(c, A_ub=A_ub, b_ub=b_ub, bounds=bounds, method="highs")
    return r.x if r.status == 0 else None


def optimize(ad, keys, lim, work, on_frame=None, budget=12):
    """ad: Adapter, keys: 지킬 기준 키, lim: {key: (op, limit)} 사용자 기준값, work: 후보 계산 폴더.
    반환: dict(history, best, x0, ...)."""
    from . import spec_table
    V = ad.vars
    n = len(V)
    lo = np.array([v["lo"] for v in V], float)
    hi = np.array([v["hi"] for v in V], float)
    x0 = np.clip(np.array([v["x0"] for v in V], float), lo, hi)
    span = hi - lo
    hist = []
    phase_name = {"init": "초기 설계 다시 계산", "sens": "민감도 (치수 하나씩 바꿔 정밀 계산)", "step": "개선 단계 (선형계획 → 정밀 계산)"}

    def ev(z, phase):
        x = lo + np.clip(z, 0, 1) * span
        d = os.path.join(work, f"e{len(hist):02d}")
        os.makedirs(d, exist_ok=True)
        t0 = time.time()
        progress.step(f"{phase_name[phase]} · {len(hist) + 1}회", ", ".join(f"{s['label']} {s['value']:g}{s['unit']}" for s in ad.show(x)))
        try:
            rep = ad.evaluate(x, d)
            if lim:
                spec_table.apply_limits(rep, lim)
            rows = rows_of(rep)
            mass = ad.mass(rep)
            err = None
        except Exception as e:                       # noqa: BLE001  형상이 안 만들어지는 치수 → 그 후보는 버림
            rep, rows, mass, err = None, [], None, str(e)
        con = [r for r in rows if r["key"] in keys]
        g = np.array([violation(r) for r in con]) if con else np.zeros(0)
        H = dict(i=len(hist), phase=phase, z=np.clip(z, 0, 1).tolist(), x=x.tolist(), mass=mass, rows=rows, g=g.tolist(),
                 viol=float(np.clip(g, 0, None).sum()) if err is None else None, feasible=(err is None and bool((g <= 1e-9).all())),
                 error=err, dir=d, rep=rep, seconds=round(time.time() - t0, 1))
        hist.append(H)
        return H

    def merit(H, m0):
        if H["error"]:
            return float("inf")
        return H["mass"] / m0 + W_PEN * H["viol"]

    def frame(H, accepted, note):
        if on_frame is None:
            return
        best = pick_best(hist)
        on_frame(dict(it=H["i"] + 1, iters=budget, phase=H["phase"], accepted=accepted, note=note, x=ad.show(H["x"]),
                      mass_g=H["mass"], rows=[dict(key=r["key"], value=r["value"], ok=r["ok"]) for r in H["rows"]],
                      feasible=H["feasible"], error=H["error"], best_mass=best["mass"] if best else None,
                      mesh=(H["rep"] or {}).get("mesh"), heat=(H["rep"] or {}).get("heat"), seconds=H["seconds"]))
        # heat: 그 후보의 정밀 계산 분포(응력 · 변위 · 흔들림 …) → 화면 오른쪽 분포 창이 후보마다 히트맵으로 바뀜 (2026-12-07, 예전엔 회색)

    z = (x0 - lo) / np.where(span > 0, span, 1)
    cur = ev(z, "init")
    if cur["error"]:
        raise RuntimeError(f"초기 치수 계산 실패: {cur['error']}")
    m0 = cur["mass"]
    frame(cur, True, "초기 설계 (출발점)")
    m = len(cur["g"])
    # 1. 민감도 (유한 차분)
    A = np.zeros((1 + m, n))
    f0 = np.r_[cur["mass"] / m0, cur["g"]]
    h = 0.12
    for j in range(n):
        if len(hist) >= budget - 1:
            break
        s = h if z[j] + h <= 1 else -h
        zz = z.copy()
        zz[j] += s
        H = ev(zz, "sens")
        if H["error"]:
            frame(H, False, f"{V[j]['label']} 바꾸기 — 형상 생성 실패")
            continue
        A[:, j] = (np.r_[H["mass"] / m0, H["g"]] - f0) / s
        frame(H, False, f"민감도: {V[j]['label']} {'+' if s > 0 else '−'}{abs(s) * span[j]:.{V[j].get('d', 1)}f} {V[j]['unit']}")
    # 시작점보다 나은 민감도 후보가 있으면 거기서 출발
    for H in hist[1:]:
        if merit(H, m0) < merit(cur, m0) - 1e-6:
            cur = H
    z = np.array(cur["z"])
    f = np.r_[cur["mass"] / m0, cur["g"]]
    # 2. 개선 단계 (신뢰 구간 선형계획 + Broyden)
    D = 0.35
    while len(hist) < budget and D >= 0.03:
        c = np.r_[A[0], W_PEN * np.ones(m)]
        A_ub = np.c_[A[1:], -np.eye(m)] if m else np.zeros((0, n))
        b_ub = -f[1:] - MARGIN if m else np.zeros(0)
        bounds = [(max(-D, -z[j]), min(D, 1 - z[j])) for j in range(n)] + [(0, None)] * m
        sol = _lp(c, A_ub, b_ub, bounds)
        if sol is None:
            D *= 0.5
            continue
        dz = sol[:n]
        if np.abs(dz).max() < 1e-3:
            break
        H = ev(z + dz, "step")
        acc = merit(H, m0) < merit(cur, m0) - 1e-4
        if not H["error"]:
            fn = np.r_[H["mass"] / m0, H["g"]]
            sdz = np.clip(z + dz, 0, 1) - z
            if sdz @ sdz > 1e-12:
                A += np.outer(fn - f - A @ sdz, sdz) / (sdz @ sdz)
        if acc:
            cur, z, f = H, np.array(H["z"]), np.r_[H["mass"] / m0, H["g"]]
            D = min(0.5, D * 1.5)
        else:
            D *= 0.5
        nv = sum(1 for g in H["g"] if g > 1e-9)
        note = ("형상 생성 실패 → 범위 좁힘" if H["error"] else
                f"{'받아들임' if acc else '되돌림 (범위 좁힘)'} · 무게 {_mtxt(H['mass'])} · " + ("기준 모두 충족" if nv == 0 else f"미충족 {nv}개"))
        frame(H, acc, note)
    best = pick_best(hist)
    return dict(history=hist, best=best, m0=m0, x0=x0.tolist(), keys=list(keys), budget=budget, evals=len(hist))


def _mtxt(g):
    return f"{g / 1000:.2f} kg" if g >= 1000 else f"{g:.1f} g"


def pick_best(hist):
    ok = [H for H in hist if not H["error"]]
    if not ok:
        return None
    fe = [H for H in ok if H["feasible"]]
    if fe:
        return min(fe, key=lambda H: H["mass"])
    return min(ok, key=lambda H: (H["viol"], H["mass"]))


# ------------------------------------------------------------------ 실행 (서버에서 호출)
FINAL_FILES = {"design_1st.stl": "opt_final.stl", "design_1st.step": "opt_final.step",
               "design_1st_drawing.pdf": "opt_final_drawing.pdf", "design_1st_drawing.png": "opt_final_drawing.png"}


def default_keys(rows):
    return [r["key"] for r in rows if not r["ref"]]


def run(run_dir, sel, on_frame=None, lim=None, budget=None, use_cache=True, only=None):
    """run_dir: 초기 설계 결과 폴더 (design_spec_confirmed.json · report.json). sel: 고른 기준 키.
    결과: 최적 설계 파일(opt_final.*) · optimize_result.json 을 run_dir 에 쓰고 dict 를 돌려줌."""
    t0 = time.time()
    ad, conf = adapter_for(run_dir, only)
    budget = budget or BUDGET.get(ad.product, 12)
    with open(os.path.join(run_dir, "report.json"), encoding="utf-8") as f:
        hard = {r["key"] for r in rows_of(json.load(f)) if not r["ref"]}
    sel = [k for k in sel if k in hard]                  # 참고 항목(판정에 안 쓰는 값)은 기준에서 뺌
    if not sel:
        raise ValueError("고른 항목이 모두 참고 항목입니다 — 판정 기준 항목을 하나 이상 고르세요")
    keys = sorted(set(sel) | (set(HIDDEN_HARD) & hard))
    lim = {k: tuple(v) for k, v in (lim or {}).items()}
    mk = key_for(ad, keys, lim, budget)
    H = memo.get(mk, run_dir) if use_cache else None
    if H is not None:                                    # 같은 문제 → 저장한 계산 기록 재생
        progress.step("같은 문제의 계산 기록 불러오기 (결과 DB)", ad.product)
        for fr in H["frames"]:
            if on_frame:
                on_frame(dict(fr, replay=True))
        res = H["result"]
        res.update(cached=True, seconds=round(time.time() - t0, 1))
        _write_result(run_dir, res)
        return res
    work = os.path.join(run_dir, "_dimopt")
    shutil.rmtree(work, ignore_errors=True)
    os.makedirs(work)
    frames = []

    def keep(fr):
        frames.append(fr)
        if on_frame:
            on_frame(fr)

    stage.OPTIMIZED = True
    try:
        O = optimize(ad, keys, lim, work, keep, budget=budget)
    finally:
        stage.OPTIMIZED = False
    B = O["best"]
    if B is None:
        raise RuntimeError("계산한 후보가 모두 형상 생성에 실패했습니다")
    for a, b in FINAL_FILES.items():
        if os.path.exists(os.path.join(B["dir"], a)):
            shutil.copy2(os.path.join(B["dir"], a), os.path.join(run_dir, b))
    rep = B["rep"]
    first = O["history"][0]
    extra = []
    if hasattr(ad, "finalize"):                          # 초기 · 최적 겹침 비교 도면 · 예상 사진 (제품별)
        try:
            extra = ad.finalize(run_dir, first["x"], B["x"])
        except Exception as e:                           # 부가 결과물 — 실패해도 최적화 결과는 그대로
            print("finalize 실패:", e)
    unmet = [r["label"] for r in B["rows"] if r["key"] in keys and not r["ok"]]
    res = dict(
        method="민감도(유한 차분) + 신뢰 구간 선형계획 · 매 후보 정밀 계산 (대리 모델 없음)",
        product=ad.product, keys=keys, limits={k: list(v) for k, v in lim.items()},
        vars=[dict(v, x=round(float(xi), v.get("d", 1)), x_first=round(float(x0), v.get("d", 1)))
              for v, xi, x0 in zip(ad.vars, B["x"], first["x"])],
        mass0=first["mass"], mass=B["mass"], pass_=not unmet, unmet=unmet, evals=O["evals"], best_eval=B["i"] + 1,
        rows=B["rows"], rows_first=first["rows"],
        history=[dict(i=H["i"] + 1, phase=H["phase"], x=[round(v, 3) for v in H["x"]], mass=H["mass"], viol=H["viol"],
                      feasible=H["feasible"], error=H["error"], seconds=H["seconds"]) for H in O["history"]],
        final=dict(mesh=rep.get("mesh"), heat=rep.get("heat"), aux=rep.get("aux"), scene=rep.get("scene"), phone=rep.get("phone"),
                   geometry=rep.get("geometry"), cad=rep.get("cad"), design_vars=rep.get("design_vars")),
        cached=False, seconds=round(time.time() - t0, 1))
    _write_result(run_dir, res)
    memo.put(mk, run_dir, [f for f in list(FINAL_FILES.values()) + extra if os.path.exists(os.path.join(run_dir, f))],
             dict(frames=frames, result={k: v for k, v in res.items() if k not in ("cached", "seconds")}))
    shutil.rmtree(work, ignore_errors=True)
    return res


def key_for(ad, keys, lim, budget):
    return memo.key("dimopt", VERSION, ad.product, ad.sig, [dict(x) for x in ad.vars], sorted(keys),
                    {k: list(v) for k, v in sorted((lim or {}).items())}, budget)


GL_KEYS = ("mass", "clamp_lo", "clamp_hi", "clamp_vm", "bridge_vm", "skin")    # AI 글래스 판정 항목 전부 (화면에서 모두 고른 경우)


def default_glasses_cached():
    """AI 글래스 기본 예시(스퀘어 뿔테 · 렌즈 50 · 판정 항목 전부 · 기준값 그대로)의 ① 계산 기록 (+ 학습 모델이 있으면 ② 기록) 이 결과 DB 에 있는지."""
    ad = GlassesAdapter({}, dict(template=dict(id="AG-gm", name="AI 글래스 — 렌즈 50")))
    if not os.path.exists(os.path.join(memo.DB, key_for(ad, GL_KEYS, {}, BUDGET["glasses"]), "_data.json")):
        return False
    from .products import glasses_ai
    return glasses_ai.default_cached()


def _write_result(run_dir, res):
    with open(os.path.join(run_dir, "optimize_result.json"), "w", encoding="utf-8") as f:
        json.dump({k: v for k, v in res.items() if k != "final"}, f, ensure_ascii=False, indent=1, default=memo._np)


# ------------------------------------------------------------------ 미리 채우기 (AI 글래스 기본 예시: 정밀 계산 1회 약 20 초)
def fill(log=print):
    """AI 글래스(스퀘어 뿔테 · 렌즈 50) 기본 기준 전부로 한 번 최적화해 결과 DB 에 저장 (시연 안정성)."""
    import tempfile
    from . import pipeline
    d = tempfile.mkdtemp(prefix="dimopt_fill_")
    try:
        rep = pipeline.design("", None, None, None, d, with_mesh=True, product="glasses")
        if rep["template"]["id"] != "AG-gm":
            raise RuntimeError(f"기본 글래스 템플릿이 아님: {rep['template']['id']}")
        keys = default_keys(rows_of(rep))
        if tuple(keys) != GL_KEYS:
            raise RuntimeError(f"AI 글래스 판정 항목이 바뀜: {keys} (dimopt.GL_KEYS 고칠 것)")
        t0 = time.time()
        r = run(d, keys, on_frame=lambda fr: log(f"  {fr['it']:2d}/{fr['iters']} {fr['note']}"))
        log(f"AI 글래스 ① 외형 · 방열: {r['mass0']} → {r['mass']} g · {'기준 모두 충족' if r['pass_'] else '미충족 ' + ', '.join(r['unmet'])}"
            f" · {'이미 저장됨' if r['cached'] else f'{time.time() - t0:.0f} 초'}")
        from .products import glasses_ai
        if r["pass_"] and glasses_ai.available(d):          # ② 내부 구조 (형상 AI × 물리 AI) 도 미리 계산
            t1 = time.time()
            r2 = glasses_ai.run(d, list(GL_KEYS))
            g = r2["gate"]
            log(f"AI 글래스 ② 내부 구조: {r['mass']} → {g['mass_g']} g · {'기준 모두 충족' if g['pass_'] else '미충족'}"
                f" · {'이미 저장됨' if r2['cached'] else f'{time.time() - t1:.0f} 초'}")
            r["internal"] = dict(mass=g["mass_g"], pass_=g["pass_"], cached=r2["cached"])
        return r
    finally:
        shutil.rmtree(d, ignore_errors=True)


if __name__ == "__main__":
    import sys
    if "--fill" in sys.argv:
        fill()

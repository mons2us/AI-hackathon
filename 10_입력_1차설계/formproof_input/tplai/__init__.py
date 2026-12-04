"""템플릿 거치대 (DXF 짧은 팔 T02 · STEP/STL 외형 템플릿 등) 형상 AI × 물리 AI 역설계 — P01 (13_AI학습_일체형) 과 같은 방법론.

  학습 데이터 (build.py):
    형상   = 그 템플릿 문제(같은 격자 · 고정 부품 · 하중)에서 위상 최적화(SIMP, formproof_input.optimize)를 조건(목표 부피 ·
             하중 비중 · 필터 반경)을 바꿔 여러 번 돌리며 반복 중간 형상을 저장 + 1 칸 깎기/덧붙이기 변형
    정답   = 형상마다 정밀 계산 (formproof_input.fem.evaluate — 초기 설계 판정과 같은 FEM)
    형상 AI = DeepSDF 방식 auto-decoder (잠재 16), 물리 AI = FNO (진동수 · 흔들림 · 충격 응력 · 층간)
  역설계 (run):
    ① AI 탐색   잠재 벡터 z 를 바꿔 가며 [무게(정확식) + 고른 기준 위반 벌점] 최소 — 형상 AI 가 그리고 물리 AI 가 예측
    ② 후보 선택 탐색 중 형상을 정밀 계산(FEM) → 고른 기준을 모두 통과한 것 중 가장 가벼운 형상
    ③ 최종 검증 고른 형상을 정밀 계산(분포 포함)으로 다시 판정 → 최적 설계 STL · 도면
  학습 모델: models/tplai/<템플릿>.pt (문제 지문이 같은 run 에서만 씀 — 다르면 None → 치수 최적화로)."""
import base64
import copy
import glob
import hashlib
import json
import os
import time

import numpy as np

from .. import progress

HERE = os.path.dirname(os.path.abspath(__file__))
MODELS = os.path.join(HERE, "..", "..", "models", "tplai")
KEYS = ("f1", "transmissibility", "stress", "interlayer")
LABEL = dict(f1="떨림 주파수", transmissibility="흔들림", stress="충격 때 걸리는 힘", interlayer="층 사이 강도")
VERSION = "tplai-v5"
MARGINS = (0.05, 0.10, 0.16)    # 기준보다 안쪽 목표 (1회차 · 통과 후보가 없을 때 2 · 3회차)
EXTRA = 60                      # 2 · 3회차 탐색 반복 수
REF_BUDGET = 120                # 정밀 최적화 출발점마다 최대 반복 (정밀 계산 1회씩)


# ------------------------------------------------------------------ 문제 (격자 · 설계 변수)
class Ctx:
    """템플릿 문제: 격자 · 고정 부품 · 설계 변수 칸(var) · 질량 · 좌표."""

    def __init__(self, spec, x0=None):
        from scipy.ndimage import binary_dilation
        from ..compile import Problem
        self.spec = spec
        P = self.P = Problem(copy.deepcopy(spec))
        nx, ny, nz = P.shape
        self.shape = (nz, ny, nx)
        self.x0 = (np.asarray(x0, float) if x0 is not None else P.initial_density()) > 0.5
        # 설계 변수 칸: 설계 영역 − 금지 영역(폰 쓸림 공간). 단 초기 설계가 지나는 길(± 2 칸)은 허용 — 팔이 클램프에 닿아야 하므로
        cor = binary_dilation((self.x0 & P.design).reshape(self.shape), iterations=2).ravel()
        ko = P.keepout if P.keepout is not None else np.zeros(len(P.label), bool)
        self.var = P.design & ~(ko & ~cor)
        P.keepout = ko & ~cor
        self.vidx = np.where(self.var)[0]
        self.fixed = P.solid | P.rigid
        mat = spec["material"]
        cell = 2 * mat["rho"] * P.h ** 3 * 1e6                                    # g, 양쪽
        self.cell_g = cell * P.m_scale[self.vidx]
        self.base_g = float((cell * P.m_scale * (self.fixed & ~P.rigid)).sum())
        xyz = P.ijk.astype(np.float32)
        lo, hi = xyz.min(0), xyz.max(0)
        self.xyz_norm = (2 * (xyz - lo) / np.maximum(hi - lo, 1) - 1).astype(np.float32)
        self.pts = self.xyz_norm[self.vidx]
        sup = np.zeros(P.nn, bool)
        for s in P.supports.values():
            sup[s] = True
        self.touch = sup[P.enodes].any(1)
        self.key = fingerprint(spec, self)

    def full(self, occ_v):
        on = self.fixed.copy()
        on[self.vidx] |= np.asarray(occ_v, bool)
        return on

    def attached(self, occ_v):
        """지지(클램프)와 이어진 조각만 남김 (떠 있는 조각 제거)."""
        from scipy import ndimage
        on = self.full(occ_v)
        lab, _ = ndimage.label(on.reshape(self.shape))
        lab = lab.ravel()
        keep = np.unique(lab[self.touch & on])
        keep = keep[keep > 0]
        ok = np.isin(lab, keep)
        return np.asarray(occ_v, bool) & ok[self.vidx]

    def mass(self, occ_v):
        return self.base_g + float((np.asarray(occ_v, float) * self.cell_g).sum())

    def density(self, occ_v):
        d = np.zeros(len(self.P.label))
        d[self.vidx] = np.asarray(occ_v, float)
        return d


def fingerprint(spec, ctx):
    t = spec["template"]
    core = dict(id=t.get("id"), params={k: v for k, v in (t.get("params") or {}).items() if k != "chosen_by"},
                material=spec.get("material"), loads=spec.get("load_cases"), masses=spec.get("point_masses"),
                shape=list(ctx.shape))
    h = hashlib.sha1(json.dumps(core, sort_keys=True, ensure_ascii=False, default=str).encode())
    h.update(np.packbits(ctx.var).tobytes())
    h.update(np.packbits(ctx.fixed).tobytes())
    return h.hexdigest()[:16]


def labels(ctx, occ_v, fields=False):
    """정밀 계산 (초기 설계 판정과 같은 FEM). 반환: dict(mass, connected, f1, transmissibility, stress, interlayer, checks)."""
    from .. import fem
    r = fem.evaluate(ctx.P, ctx.density(occ_v), fields=fields)
    ck = r.get("checks") or {}
    out = dict(mass=ctx.mass(occ_v), connected=bool(r["connected"]), checks=ck)
    for k in KEYS:
        out[k] = float(ck[k]["value"]) if k in ck and ck[k].get("value") is not None else None
    if fields:
        out["fields"] = r.get("fields")
    return out


# ------------------------------------------------------------------ 학습 모델 묶음
def pack_for(ctx):
    for f in sorted(glob.glob(os.path.join(MODELS, "*.pt"))):
        try:
            import torch
            st = torch.load(f, map_location="cpu", weights_only=False)
        except Exception:                                # noqa: BLE001
            continue
        if st.get("key") == ctx.key:
            st["file"] = f
            return st
    return None


def available(run_dir):
    """이 초기 설계 결과 폴더에 맞는 학습 모델이 있으면 (ctx, pack), 없으면 None."""
    try:
        import torch  # noqa: F401
    except ImportError:
        return None
    try:
        spec = json.load(open(os.path.join(run_dir, "spec.json"), encoding="utf-8"))
        x0 = np.load(os.path.join(run_dir, "initial_design.npy"))
        ctx = Ctx(spec, x0)
    except Exception:                                    # noqa: BLE001
        return None
    pk = pack_for(ctx)
    return (ctx, pk) if pk else None


class Models:
    def __init__(self, ctx, pk):
        import torch
        from .nets import Decoder, FNO3D
        self.ctx = ctx
        self.dec = Decoder(**pk["dec_cfg"])
        self.dec.load_state_dict(pk["dec"])
        self.dec.eval()
        self.fno = FNO3D(**pk["fno_cfg"])
        self.fno.load_state_dict(pk["fno"])
        self.fno.eval()
        self.Z = torch.as_tensor(pk["z"])
        self.names = pk["names"]
        self.mu, self.sd = torch.as_tensor(pk["norm"]["mu"]), torch.as_tensor(pk["norm"]["sd"])
        self.pts = torch.as_tensor(ctx.pts)
        nz, ny, nx = ctx.shape
        self.coords = torch.as_tensor(ctx.xyz_norm.T.reshape(1, 3, nz, ny, nx).copy())
        self.fixed = torch.as_tensor(ctx.fixed, dtype=torch.float32)
        self.vidx = torch.as_tensor(ctx.vidx)
        self.cell = torch.as_tensor(ctx.cell_g, dtype=torch.float32)

    def decode(self, z, sharp=1.0):
        import torch
        return torch.sigmoid(sharp * self.dec(z[None] if z.dim() == 1 else z, self.pts))

    def grid(self, occ):                 # (B, nv) → (B, 1, nz, ny, nx)
        B = occ.shape[0]
        full = self.fixed.repeat(B, 1).index_copy(1, self.vidx, occ)
        return full.view(B, 1, *self.ctx.shape)

    def predict(self, occ):              # (B, nv) → (B, 4) 원래 단위
        import torch
        y = self.fno(self.grid(occ), self.coords)
        return torch.exp(y * self.sd + self.mu)


# ------------------------------------------------------------------ 화면용 형상 (P01 프레임과 같은 형식: int16 양자화 표면)
def mesh_q16(ctx, dens_v, soft=True):
    from ..optimize import surface
    d = np.where(ctx.fixed, 1.0, 0.0)
    d[ctx.vidx] = np.asarray(dens_v, float)
    V, F = surface(ctx.P, d, smooth=0.6 if soft else 0.0)
    if not len(F):
        return None
    pos = V[F].reshape(-1, 3).astype(np.float64)
    lo, hi = pos.min(0), pos.max(0)
    sc = np.maximum(hi - lo, 1e-6) / 65535.0
    q = np.round((pos - lo) / sc - 32768).astype(np.int16)
    return dict(q16=base64.b64encode(q.tobytes()).decode(), lo=lo.round(4).tolist(), sc=sc.tolist(), triangles=int(len(F)))


def limits_of(run_dir, conf=None):
    """고른 기준값: 초기 설계 판정(report.json) + 설계 사양 표에서 고친 값."""
    from .. import spec_table
    rep = json.load(open(os.path.join(run_dir, "report.json"), encoding="utf-8"))
    lim, ref = {}, set()
    for k, c in ((rep.get("first_design_check") or {}).get("checks") or {}).items():
        op, L = c["limit"].split()[:2]
        lim[k] = (op, float(L))
        if c.get("reference"):
            ref.add(k)
    if conf:
        lim.update({k: tuple(v) for k, v in spec_table.limits([x for x in conf.get("rows") or [] if x.get("edited")]).items()})
    return lim, ref, rep


def _ok(op, v, L):
    return v is not None and (v <= L if op == "<=" else v >= L)


# ------------------------------------------------------------------ 역설계
def run(run_dir, sel, on_frame=None, iters=200, every=4, cand_every=8, use_cache=True):
    import torch
    from .. import memo
    t0 = time.time()
    av = available(run_dir)
    if av is None:
        raise RuntimeError("이 템플릿 문제에 맞는 학습 모델이 없습니다")
    ctx, pk = av
    conf = {}
    p = os.path.join(run_dir, "design_spec_confirmed.json")
    if os.path.exists(p):
        conf = json.load(open(p, encoding="utf-8"))
    lim, ref, rep0 = limits_of(run_dir, conf)
    keys = [k for k in KEYS if k in sel and k not in ref and k in lim]
    if "interlayer" in lim and "interlayer" not in ref and "interlayer" not in keys:
        keys.append("interlayer")                       # 화면에서 고를 수 없지만 늘 지키는 기준 (3D 프린팅 층 사이)
    if not keys:
        raise ValueError("고른 항목이 모두 참고 항목입니다 — 판정 기준 항목을 하나 이상 고르세요")
    m0_cad = float(rep0["cad"]["mass_g"])
    offset = m0_cad - ctx.mass(ctx.x0[ctx.vidx])           # 화면 무게 = 격자 무게 + (CAD 초기 무게 − 격자 초기 무게: 폰 집게 등)
    mk = memo.key("tplai", VERSION, pk["key"], pk.get("sha"), sorted(keys), {k: list(v) for k, v in sorted(lim.items())}, iters, every, REF_BUDGET)
    H = memo.get(mk, run_dir) if use_cache else None
    if H is not None:
        progress.step("같은 문제의 계산 기록 불러오기 (결과 DB)", ctx.key)
        for fr in H["frames"]:
            if on_frame:
                on_frame(dict(fr, stage=fr.get("stage") or "ai"))
        res = H["result"]
        res.update(cached=True, seconds=round(time.time() - t0, 1))
        res["gate"].setdefault("hybrid", {})["replay"] = True
        return res
    torch.manual_seed(0)
    M = Models(ctx, pk)
    frames = []

    def emit(fr):
        frames.append(fr)
        if on_frame:
            on_frame(fr)

    # 시작: 초기 설계의 잠재 벡터 (학습 때 함께 맞춘 z, 이름 'x0')
    i0 = M.names.index("x0")
    z = M.Z[i0].clone().requires_grad_(True)
    with torch.no_grad():
        occ0 = (M.decode(z)[0] > 0.5).numpy()
    x0v = ctx.x0[ctx.vidx]
    fit_iou = float((occ0 & x0v).sum() / max((occ0 | x0v).sum(), 1))
    m_norm = ctx.mass(x0v)
    kidx = [KEYS.index(k) for k in keys]
    cands, C, done = {}, [], set()
    # 물리 AI 오차(시험 상대오차 수 %)만큼 기준보다 안쪽을 목표로 — 정밀 계산에서 통과 후보가 없으면 여유를 늘려 이어서 탐색
    rounds = [(MARGINS[0], 0, iters)] + [(m, None, EXTRA) for m in MARGINS[1:]]
    it0, total = 0, iters
    for rnd, (mg, _, n_it) in enumerate(rounds):
        if rnd:
            okc = [c for c in C if c["ok"]]
            if okc:
                break
            b = min(C, key=lambda c: (c["vio"], c["mass"]))
            z = b["z"].clone().requires_grad_(True)              # 위반이 가장 작은 후보에서 이어서
            total += n_it
            progress.step("① AI 탐색 이어서 (기준 여유 늘림)", f"여유 {mg * 100:.0f} %")
        else:
            progress.step("① AI 탐색 (형상 AI × 물리 AI)", f"{iters}회")
        opt = torch.optim.Adam([z], lr=0.02)
        tgt = {k: (lim[k][0], lim[k][1] * (1 - mg) if lim[k][0] == "<=" else lim[k][1] * (1 + mg)) for k in keys}
        for j in range(n_it + 1):
            it = it0 + j
            occ = M.decode(z, sharp=1.0)
            pred = M.predict(occ)[0]
            mass = float(ctx.base_g) + (occ[0] * M.cell).sum()
            viol = []
            for jj, k in zip(kidx, keys):
                op, L = tgt[k]
                viol.append(torch.relu(pred[jj] / L - 1) if op == "<=" else torch.relu(1 - pred[jj] / L))
            pen = (10 * torch.stack(viol).sum()) ** 2
            loss = mass / m_norm + pen + 1e-3 * (z ** 2).sum()
            if j % every == 0 or j == n_it:
                with torch.no_grad():
                    soft = M.decode(z, sharp=2.0)[0].numpy()
                    hard = ctx.attached(soft > 0.5)
                pv = {k: round(float(pred[KEYS.index(k)].detach()), 3) for k in KEYS}
                emit(dict(it=it, iters=total, mass_g=round(ctx.mass(hard) + offset, 2), pen=round(float(pen.detach()), 4), pred=pv,
                          mesh=mesh_q16(ctx, np.where(hard, np.clip(soft, 0.5, 1), np.minimum(soft, 0.49)))))
                if j % cand_every == 0 or j == n_it:
                    hk = hashlib.sha1(np.packbits(hard).tobytes()).hexdigest()[:16]
                    cands.setdefault(hk, dict(it=it, occ=hard, pred=pv, z=z.detach().clone()))
            if j == n_it:
                break
            opt.zero_grad()
            loss.backward()
            opt.step()
        it0 += n_it
        # ② 후보 정밀 계산 (새 후보만)
        progress.step("② AI 후보 정밀 계산", f"{len(cands) - len(done)}개")
        for hk, c in cands.items():
            if hk in done:
                continue
            done.add(hk)
            r = labels(ctx, c["occ"])
            ok = r["connected"] and all(_ok(lim[k][0], r[k], lim[k][1]) for k in keys)
            vio = sum(max(0.0, (r[k] - lim[k][1]) / lim[k][1] if lim[k][0] == "<=" else (lim[k][1] - r[k]) / lim[k][1]) if r[k] is not None else 9
                      for k in keys) + (0 if r["connected"] else 9)
            C.append(dict(c, fem=r, ok=ok, vio=vio, mass=r["mass"] + offset))
    iters = total
    okc = [c for c in C if c["ok"]]

    def margin(c):                                       # 기준 여유: 가장 빠듯한 기준의 남은 비율
        return min(((lim[k][1] - c["fem"][k]) / lim[k][1] if lim[k][0] == "<=" else (c["fem"][k] - lim[k][1]) / lim[k][1])
                   if c["fem"][k] is not None else -9 for k in keys)
    if okc:      # 정밀 최적화 출발점: 가장 가벼운 후보 + 기준 여유가 가장 큰 후보 (P01 은 여유가 가장 큰 후보에서 출발)
        starts = [min(okc, key=lambda c: c["mass"]), max(okc, key=margin)]
        starts = [c for i, c in enumerate(starts) if c is not starts[0] or i == 0]
        rule = "가장 가벼운 · 기준 여유가 가장 큰" if len(starts) > 1 else "가장 가벼운"
    else:
        starts = [min(C, key=lambda c: (c["vio"], c["mass"]))]
        rule = "기준 위반이 가장 작은"
    total_ref = iters + REF_BUDGET * len(starts)
    lim_txt = " · ".join(f"{LABEL[k]} {'≥' if lim[k][0] == '>=' else '≤'} {lim[k][1]:g}" for k in keys)
    s0 = starts[0]
    emit(dict(it=iters, iters=total_ref, stage="pick", mass_g=round(s0["mass"], 2), pen=0.0, pred=s0["pred"],
              mesh=mesh_q16(ctx, s0["occ"].astype(float), soft=True),
              cands=[dict(it=c["it"], mass=round(c["mass"], 1), f1=round(c["fem"]["f1"] or 0, 1), f1p=round(c["pred"]["f1"], 1),
                          ok=c["ok"], pick=any(c is x for x in starts)) for c in sorted(C, key=lambda c: c["it"])],
              cand_lim=dict(text=lim_txt), cand_rule=rule, fem={k: s0["fem"][k] for k in KEYS if s0["fem"][k] is not None},
              note=f"AI 후보 {len(C)}개 정밀 계산 → 기준 통과 {len(okc)}개 중 {rule} 형상 {len(starts)}개에서 정밀 최적화"))
    # ③ 정밀 최적화 (BESO, 정밀 계산만)
    from .refine import Refiner
    R = Refiner(ctx, keys, lim)
    rit = [iters]
    results = []
    for si, c in enumerate(starts):
        progress.step(f"③ 정밀 최적화 {si + 1}/{len(starts)} (BESO · 정밀 계산)", f"탐색 {c['it']}회째 후보에서")
        base = iters + REF_BUDGET * si

        def step(k, s2, acc, cur, base=base, si=si):
            rit[0] = base + k
            if k % 4 == 0:                               # 화면 프레임: 4회마다 (형상은 8회마다) — 브라우저 재생 부담
                emit(dict(it=base + k, iters=total_ref, stage="refine", rit=k, mass_g=round(cur["mass"] + offset, 2), pen=0.0, pred={},
                          fem={kk: v for kk, v in cur["val"].items() if v is not None},
                          mesh=mesh_q16(ctx, cur["occ"].astype(float), soft=True) if k % 8 == 0 else None,
                          note=f"정밀 최적화 {si + 1}/{len(starts)} · {k}회 · 무게 {cur['mass'] + offset:.1f} g"
                               f"{'' if cur['ok'] else ' · 기준 맞추는 중'} (재료 덜기 · 옮기기 → 정밀 계산)"))
        bst, hist = R.run(c["occ"], budget=REF_BUDGET, on_step=step)
        results.append(dict(start=c, best=bst, steps=len(hist)))
    okr = [r for r in results if r["best"]["ok"]]
    fin = min(okr, key=lambda r: r["best"]["mass"]) if okr else min(results, key=lambda r: (r["best"]["vio"], r["best"]["mass"]))
    best = fin["start"]
    # ④ 최종 검증 (분포 포함) + 파일
    progress.step("④ 최종 형상 정밀 계산 (분포 포함)")
    g = gate(ctx, fin["best"]["occ"], keys, lim, ref, offset, run_dir, rep0)
    cmpi = (pk.get("info") or {}).get("compare")
    if cmpi and sorted(keys) == cmpi.get("keys") and not any(x.get("edited") for x in conf.get("rows") or []):
        g["compare"] = cmpi                              # 같은 문제 · 같은 기준을 치수 최적화로 푼 결과 (학습 때 계산)
    g["hybrid"] = dict(candidates=dict(checked=len(C), passed=len(okc)), ai_iters=iters, pick_it=best["it"], tpl=True,
                       refine=[dict(start_it=r["start"]["it"], start_mass=round(r["start"]["mass"], 2), steps=r["steps"],
                                    mass=round(r["best"]["mass"] + offset, 2), ok=r["best"]["ok"]) for r in results])
    res = dict(gate=g, fit=dict(fit_iou=round(fit_iou, 3), note="초기 설계를 형상 AI 로 다시 그린 겹침 비율"),
               selection=keys, model=os.path.basename(pk["file"]), model_info=pk.get("info"), cached=False,
               seconds=round(time.time() - t0, 1))
    with open(os.path.join(run_dir, "optimize_result.json"), "w", encoding="utf-8") as f:
        json.dump(dict(method="형상 AI (DeepSDF) × 물리 AI (FNO) 잠재 탐색 → 후보 정밀 계산 → 최종 검증", model=res["model"],
                       model_info=pk.get("info"), selection=keys, limits={k: list(lim[k]) for k in keys}, fit=res["fit"],
                       path=[dict(it=f["it"], stage=f.get("stage", "ai"), mass_g=f["mass_g"], pen=f["pen"], pred=f["pred"]) for f in frames],
                       candidates=[dict(it=c["it"], mass_g=round(c["mass"], 2), ok=c["ok"], fem={k: c["fem"][k] for k in KEYS}) for c in C],
                       final=dict(rows=g["rows"], pass_=g["pass_"], mass_g=g["mass_g"])), f, ensure_ascii=False, indent=1, default=float)
    files = [f for f in ("opt_final.stl", "opt_final_body.stl", "opt_final_drawing.png", "opt_final_drawing.pdf") if os.path.exists(os.path.join(run_dir, f))]
    memo.put(mk, run_dir, files, dict(frames=frames, result={k: v for k, v in res.items() if k not in ("cached", "seconds")}))
    return res


def gate(ctx, occ, keys, lim, ref, offset, out, rep0):
    """최종 형상 정밀 계산 (초기 설계 판정과 같은 FEM, 분포 포함) → 판정 행 · 분포 · STL · 도면."""
    from ..pipeline import bike_heat
    r = labels(ctx, occ, fields=True)
    rows = []
    for k in KEYS:
        if k not in lim or r[k] is None:
            continue
        op, L = lim[k]
        rows.append(dict(key=k, name=LABEL[k], value=round(r[k], 3), op=op, limit=L, ok=bool(_ok(op, r[k], L)), ref=k in ref))
    pass_ = r["connected"] and all(x["ok"] for x in rows if not x["ref"])
    heat = bike_heat(ctx.P, ctx.spec, r["fields"]) if r.get("fields") else None
    mass = round(r["mass"] + offset, 2)
    g = dict(rows=rows, pass_=bool(pass_), mass_g=mass, heat=heat, connected=r["connected"])
    if out:
        import trimesh
        from ..optimize import surface
        d = np.where(ctx.fixed, 1.0, 0.0)
        d[ctx.vidx] = occ.astype(float)
        V, F = surface(ctx.P, d, smooth=0.0)
        trimesh.Trimesh(V, F, process=True).export(os.path.join(out, "opt_final.stl"))
        trimesh.Trimesh(V, F, process=True).export(os.path.join(out, "opt_final_body.stl"))
        np.save(os.path.join(out, "opt_final_rho.npy"), d)
        t = time.time()
        try:
            drawing(ctx, d, out, mass, r, rep0)
            g["drawing"] = dict(kind="간이 3면도 (격자)", seconds=round(time.time() - t, 1))
        except Exception as e:                           # noqa: BLE001
            g["drawing"] = dict(error=str(e)[:200])
    return g


def drawing(ctx, d, out, mass, r, rep0):
    """최적 설계 3면도 (격자 형상, mm) — 정면 · 평면 · 측면 투영 + 판정값. PNG · PDF."""
    from ..mplkr import pyplot
    plt = pyplot()
    P = ctx.P
    nx, ny, nz = P.shape
    g = d.reshape(nz, ny, nx) > 0.5
    full = np.concatenate([g[:, ::-1, :], g], 1)                 # 대칭 → 전체
    o, h = P.origin, P.h
    ext_x = (o[0], o[0] + nx * h)
    ext_y = (o[1] - ny * h, o[1] + ny * h)
    ext_z = (o[2], o[2] + nz * h)
    fig, ax = plt.subplots(1, 3, figsize=(16.5, 6.2))
    ax[0].imshow(full.any(1), origin="lower", extent=(*ext_x, *ext_z), cmap="Greys", vmin=0, vmax=1.4)
    ax[0].set_title("정면 (x–z)")
    ax[1].imshow(full.any(0), origin="lower", extent=(*ext_x, *ext_y), cmap="Greys", vmin=0, vmax=1.4)
    ax[1].set_title("평면 (x–y)")
    ax[2].imshow(full.any(2), origin="lower", extent=(*ext_y, *ext_z), cmap="Greys", vmin=0, vmax=1.4)
    ax[2].set_title("측면 (y–z)")
    for a in ax:
        a.grid(alpha=0.3)
        a.set_xlabel("mm")
    t = rep0.get("template") or {}
    vals = " · ".join(f"{LABEL[k]} {r[k]:.2f}" for k in KEYS if r.get(k) is not None)
    fig.suptitle(f"자전거 폰 거치대 — 최적 설계 간이 3면도 (2 mm 격자 형상 · 형상 AI × 물리 AI · 정밀 계산 검증) · 템플릿 {t.get('id', '')} {t.get('name', '')}\n"
                 f"{P.spec['material']['name']} · 예상 {mass:.1f} g (거치대 몸체 격자 {r['mass']:.1f} g + 폰 집게) · {vals} · 격자 {h:g} mm", fontsize=11)
    fig.tight_layout()
    fig.savefig(os.path.join(out, "opt_final_drawing.png"), dpi=110)
    fig.savefig(os.path.join(out, "opt_final_drawing.pdf"))
    plt.close(fig)

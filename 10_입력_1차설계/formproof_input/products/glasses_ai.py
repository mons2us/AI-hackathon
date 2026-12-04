"""AI 글래스 ② 내부 구조 — 형상 AI × 물리 AI 역설계 (폰 거치대 P01 · 템플릿 거치대와 같은 방법론).

문제 (겉모습은 그대로, 다리 뒤쪽 안쪽만 설계):
  - 바깥 형상 = ① 외형 · 방열 치수 최적화(dimopt)가 정한 형상. 다리 바깥면 · 위아래 모서리 1칸(0.9 mm) 껍질은 고정 → 겉에서 보이는 모습 유지
  - 설계 영역 = 양쪽 다리 뒤쪽 (부품실 뒤 ~ 귀 걸이 앞) 의 안쪽 칸 — 머리 쪽(안쪽 면)으로 열린 주머니 · 리브 구조 (사출 부품의 안쪽 리브처럼)
  - 좌우 대칭 (오른쪽 다리 칸 = 설계 변수, 왼쪽은 거울)
  - 판정 = ① 과 같은 복셀 FEM 두 경우 (착용 벌림 → 조이는 힘 · 응력, 브리지 누름 → 응력) + 무게. 열(관자놀이 온도)은 부품실 · 방열 시트
    구간이 그대로라 ① 값 유지 (다리 뒤쪽 아세테이트 단면 변화는 흑연 시트 대비 무시, 가정)
학습 · 역설계 흐름은 formproof_input/tplai 와 같음: 형상 데이터(정밀 최적화 BESO 궤적 + 변형) → FEM 정답 → DeepSDF · FNO → 능동 학습 2회
→ AI 탐색 → 후보 정밀 계산 → 정밀 최적화 → 최종 검증."""
import copy
import hashlib
import json
import math
import os
import tempfile
import time

import numpy as np
from scipy import ndimage

from . import glasses as G

H = 0.9                       # 복셀 (mm) — glasses.fem 과 같음
KEYS = ("clamp", "clamp_vm", "bridge_vm")
LABEL = dict(clamp="머리 조이는 힘 (한쪽)", clamp_vm="착용 벌림 최대 응력", bridge_vm="브리지 누름 최대 응력")
TIP_KEEP = 10.0               # mm, 귀 걸이 쪽 끝 (하중 거는 곳) 은 고정


def exterior(geo):
    """① 결과 형상의 CAD → 복셀 (glasses.fem 과 같은 방법)."""
    import cadquery as cq
    import trimesh
    from .voxfem import voxelize
    body, lenses, info = G.build(geo)
    with tempfile.TemporaryDirectory() as td:
        p = os.path.join(td, "g.stl")
        cq.exporters.export(body, p, tolerance=0.08, angularTolerance=0.2)
        mesh = trimesh.load(p)
    occ, o = voxelize(mesh, H, sym_x=True)
    lab, nlab = ndimage.label(occ)
    if nlab > 1:
        sizes = np.bincount(lab.ravel())[1:]
        occ = lab == int(np.argmax(sizes)) + 1
    return body, lenses, info, occ, o


class GCtx:
    """tplai.Ctx 와 같은 접근자 (shape · vidx · full · attached · mass · density) — refine.Refiner · Models 재사용."""

    def __init__(self, geo, mass0_total, skin_T):
        self.geo = geo
        body, lenses, info, occ, o = exterior(geo)
        self.info, self.o = info, np.asarray(o, float)
        self.shape = occ.shape                                    # (nz, ny, nx)
        nz, ny, nx = self.shape
        self.occ0 = occ.ravel().copy()
        xs = o[0] + H * (np.arange(nx) + 0.5)
        ys = o[1] + H * (np.arange(ny) + 0.5)
        zs = o[2] + H * (np.arange(nz) + 0.5)
        Z, Y, X = np.meshgrid(zs, ys, xs, indexing="ij")
        self.X, self.Y, self.Z = X.ravel(), Y.ravel(), Z.ravel()
        p = [q for q in info["pods"] if q["side"] > 0][0]
        occ3 = occ
        rear = occ3 & (X > p["x"] - p["t"]) & (Y > p["y1"] + 0.5) & (Y < info["tips_y"] - TIP_KEEP)
        # 고정 껍질 (이어진 C자 단면): 바깥면 1칸 (각 (z, y) 줄의 가장 바깥 칸) + 위 · 아래 모서리 2칸씩 (각 (y, x) 기둥의 위 · 아래 2칸 —
        # 다리 높이가 뒤로 갈수록 줄어 복셀이 계단이 되므로 2칸이어야 면으로 이어짐) → 겉 모습 유지, 안쪽(머리 쪽)으로만 주머니 · 리브가 열림
        keep = np.zeros_like(occ3)
        ii = np.arange(nx)[None, None, :]
        xmax = np.where(rear, ii, -1).max(2)
        keep |= (ii == xmax[:, :, None]) & rear
        kk = np.arange(nz)[:, None, None]
        zmax = np.where(rear, kk, -1).max(0)
        zmin = np.where(rear, kk, 10 ** 6).min(0)
        keep |= ((kk >= zmax[None] - 1) | (kk <= zmin[None] + 1)) & rear
        var = rear & ~keep
        self.var = var.ravel()
        self.vidx = np.where(self.var)[0]
        k, j, i = np.unravel_index(self.vidx, self.shape)
        self.mirror = np.ravel_multi_index((k, j, nx - 1 - i), self.shape)       # 왼쪽 다리 같은 칸
        self.fixed = self.occ0 & ~self.var
        self.fixed[self.mirror] = False
        cell_g = 2 * 0 + H ** 3 * G.MAT["rho"]                                # 한 칸 (g)
        self.cell_g = np.full(len(self.vidx), 2 * cell_g)                     # 좌우 두 칸
        self.mass0 = float(mass0_total)                                       # ① 결과 총무게 (CAD + 렌즈 + 부품 + 시트)
        self.skin_T = skin_T
        self.base_g = self.mass0 - float(self.cell_g.sum())                   # 설계 칸을 모두 비웠을 때
        self.x0 = self.occ0.copy()
        xyz = np.c_[self.X, self.Y, self.Z].astype(np.float32)
        lo, hi = xyz.min(0), xyz.max(0)
        self.xyz_norm = (2 * (xyz - lo) / np.maximum(hi - lo, 1) - 1).astype(np.float32)
        # 형상 AI 점: 설계 칸 좌표 (오른쪽 다리 뒤쪽 상자 기준으로 다시 정규화 — 작은 영역에서 해상도)
        vx = xyz[self.vidx]
        a, b = vx.min(0), vx.max(0)
        self.pts = (2 * (vx - a) / np.maximum(b - a, 1e-6) - 1).astype(np.float32)
        # 물리 AI 입력: 오른쪽 다리 뒤쪽 상자 (+ 1칸) — 나머지(테 · 부품실)는 늘 같아 입력에서 뺌
        kk3, jj3, ii3 = np.unravel_index(np.where(rear.ravel())[0], self.shape)
        self.crop = (slice(max(kk3.min() - 1, 0), kk3.max() + 2), slice(max(jj3.min() - 1, 0), jj3.max() + 2), slice(max(ii3.min() - 1, 0), ii3.max() + 2))
        self.key = self._fingerprint()

    # ---------------------------------------------------------------- 접근자 (tplai 호환)
    def full(self, occ_v):
        on = self.fixed.copy()
        v = np.asarray(occ_v, bool)
        on[self.vidx[v]] = True
        on[self.mirror[v]] = True
        return on

    def attached(self, occ_v):
        on = self.full(occ_v)
        lab, _ = ndimage.label(on.reshape(self.shape))
        lab = lab.ravel()
        big = np.bincount(lab[on]).argmax() if on.any() else 0
        return np.asarray(occ_v, bool) & (lab[self.vidx] == big)

    def mass(self, occ_v):
        return self.base_g + float((np.asarray(occ_v, float) * self.cell_g).sum())

    def density(self, occ_v):
        return self.full(occ_v).astype(float)

    def grid_crop(self, occ_v):
        return self.full(occ_v).reshape(self.shape)[self.crop]

    def _fingerprint(self):
        h = hashlib.sha1(json.dumps(dict(t=self.geo["temple"], rim=self.geo["rim"], depth=self.geo.get("depth"), sp=self.geo.get("spreader"),
                                         lw=self.geo.get("lens_w_t"), v="gai3"), sort_keys=True, default=str).encode())
        h.update(np.packbits(self.occ0).tobytes())
        h.update(np.packbits(self.var).tobytes())
        return h.hexdigest()[:16]


# ------------------------------------------------------------------ 정밀 계산 (glasses.fem 과 같은 두 경우, 복셀 직접)
def _solve(V, fixed_nodes, F):
    import pypardiso
    K = V.stiffness()
    fd = np.r_[3 * fixed_nodes, 3 * fixed_nodes + 1, 3 * fixed_nodes + 2]
    free = np.setdiff1d(np.arange(3 * V.nn), fd)
    u = np.zeros(3 * V.nn)
    u[free] = pypardiso.spsolve(K[free][:, free].tocsr(), F[free])        # 전역 풀이기 하나 (메모리 안 쌓임)
    return u


def evaluate(ctx, occ_v, fields=False, sens=False):
    from .voxfem import VoxModel
    occ = ctx.full(occ_v).reshape(ctx.shape)
    lab, nlab = ndimage.label(occ)
    connected = nlab == 1
    if nlab > 1:
        occ = lab == np.bincount(lab.ravel())[1:].argmax() + 1
    V = VoxModel(occ, ctx.o, H, G.MAT["E"], G.MAT["nu"])
    xyz = V.node_xyz
    U = V.used
    info, geo = ctx.info, ctx.geo
    bw = geo["bridge"] / 2 + 2.0
    fix_c = np.where(U & (np.abs(xyz[:, 0]) <= bw) & (xyz[:, 1] <= G.FRAME_DEPTH + 0.01))[0]
    tip_y = info["tips_y"] - 6.0
    F = np.zeros(3 * V.nn)
    tips = []
    for sx in (-1, 1):
        nodes = np.where(U & (xyz[:, 1] >= tip_y) & (np.sign(xyz[:, 0]) == sx))[0]
        tips.append(nodes)
        F += V.rigid_load(nodes, xyz[nodes].mean(0), (sx * 1.0, 0.0, 0.0))
    u1 = _solve(V, fix_c, F)
    d_tip = float(np.mean([np.mean(sx * u1[3 * n]) for sx, n in zip((-1, 1), tips)]))
    k = 1.0 / d_tip
    Fc = k * G.SPREAD_EACH
    vm1 = V.von_mises(u1) * Fc
    n1, _ = V.nodal(vm1)
    m1 = float(np.percentile(n1, 99.5))
    D = info.get("depth", G.FRAME_DEPTH)
    xh = min(abs(x) for x in info["temple_x"]) - info["pods"][0]["t"] / 2 - 0.5
    fix_b = np.where(U & (np.abs(xyz[:, 0]) >= xh) & (xyz[:, 1] >= D + 1.0) & (xyz[:, 1] <= D + 12.0))[0]
    load_b = np.where(U & (np.abs(xyz[:, 0]) <= 3.0) & (xyz[:, 1] <= D + 0.01) & (xyz[:, 2] > 0.0))[0]
    cb = xyz[load_b].mean(0)
    cb[0] = 0.0
    u2 = _solve(V, fix_b, V.rigid_load(load_b, tuple(cb), (0.0, G.BRIDGE_F, 0.0)))
    vm2 = V.von_mises(u2)
    n2, _ = V.nodal(vm2)
    m2 = float(np.percentile(n2, 99.5))
    out = dict(clamp=round(Fc, 4), clamp_vm=round(m1, 3), bridge_vm=round(m2, 3), connected=connected, mass=ctx.mass(occ_v))
    if sens:   # 요소 민감도: 두 경우의 변형 에너지 (정규화 합) · 응력 (최대)
        el = np.ravel_multi_index((V.el[:, 2], V.el[:, 1], V.el[:, 0]), ctx.shape)
        def energy(u):
            ue = u[V.edof]
            return np.einsum("ij,jk,ik->i", ue, V.KE, ue)
        e1, e2 = energy(u1) * Fc ** 2, energy(u2)
        a = np.zeros(len(ctx.occ0))
        a[el] = e1 / (e1.max() + 1e-30) + e2 / (e2.max() + 1e-30)
        vm = np.zeros(len(ctx.occ0))
        vm[el] = np.maximum(vm1 / (vm1.max() + 1e-30), vm2 / (vm2.max() + 1e-30))
        a = np.maximum(a, a[_mirror_full(ctx)])                   # 좌우 같게
        vm = np.maximum(vm, vm[_mirror_full(ctx)])
        out["sens"] = dict(alpha=a, vm=vm)
    if fields:
        n1 = np.minimum(n1, m1)
        n2 = np.minimum(n2, m2)
        un1 = np.linalg.norm(u1.reshape(-1, 3), axis=1) * Fc
        un2 = np.linalg.norm(u2.reshape(-1, 3), axis=1)
        lim = G.MAT["yield_mpa"] / G.SF
        out["heat"] = V.heat({
            "clamp_stress": (n1, 0.0, max(m1, 1e-3), f"응력 — 착용 벌림 (다리 끝 한쪽 {G.SPREAD_EACH:.0f} mm)", "MPa", f"빨강 = 이 설계 최대 근처 (허용 {lim:.0f} MPa)"),
            "clamp_disp": (un1, 0.0, max(float(np.percentile(un1[U], 99.5)), 1e-3), "변위 — 착용 벌림", "mm", "자동 척도"),
            "bridge_stress": (n2, 0.0, max(m2, 1e-3), f"응력 — 브리지 누름 ({G.BRIDGE_F:.0f} N 뒤로, 양쪽 힌지 고정)", "MPa", f"빨강 = 이 설계 최대 근처 (허용 {lim:.0f} MPa)"),
            "bridge_disp": (un2, 0.0, max(float(np.percentile(un2[U], 99.5)), 1e-3), "변위 — 브리지 누름", "mm", "자동 척도"),
        })
    return out


_MIR = {}


def _mirror_full(ctx):
    if ctx.key not in _MIR:
        nz, ny, nx = ctx.shape
        k, j, i = np.unravel_index(np.arange(nz * ny * nx), ctx.shape)
        _MIR[ctx.key] = np.ravel_multi_index((k, j, nx - 1 - i), ctx.shape)
    return _MIR[ctx.key]


# ------------------------------------------------------------------ 판정 기준 (행 키) · 정밀 최적화
ROWKEY = dict(mass="mass", clamp_lo="clamp", clamp_hi="clamp", clamp_vm="clamp_vm", bridge_vm="bridge_vm")


def row_values(r):
    return {k: r[v] for k, v in ROWKEY.items()}


def _ok(op, v, L):
    return v is not None and (v <= L if op == "<=" else v >= L)


def _viol(op, v, L):
    return max(0.0, (v - L) / L if op == "<=" else (L - v) / L)


def make_refiner(ctx, keys, lim):
    from ..tplai.refine import Refiner

    class GRefiner(Refiner):
        def evaluate(self, occ):
            r = evaluate(ctx, occ, sens=True)
            val = row_values(r)
            vio, slack = 0.0, 9.0
            for k in self.keys:
                op, L = self.lim[k]
                g = (val[k] - L) / L if op == "<=" else (L - val[k]) / L
                vio += max(0.0, g)
                slack = min(slack, -g)
            if not r["connected"]:
                vio += 9.0
            a = r["sens"]["alpha"]
            return dict(grow=a + 2.0 * r["sens"]["vm"] ** 2, occ=occ, val=val, vio=vio, slack=slack, ok=vio <= 1e-9, mass=r["mass"], alpha=a,
                        connected=r["connected"])
    return GRefiner(ctx, keys, lim)


# ------------------------------------------------------------------ ① 결과 → 형상 문맥
def part1(run_dir):
    """① 외형 · 방열 치수 최적화 결과 (optimize_result.json) — 치수 x, 무게, 관자놀이 온도, 판정 행."""
    p = os.path.join(run_dir, "optimize_result.json")
    if not os.path.exists(p):
        return None
    r = json.load(open(p, encoding="utf-8"))
    if r.get("product") != "glasses" or not r.get("vars"):
        return None
    x = [v["x"] for v in r["vars"]]
    rows = {x_["key"]: x_ for x_ in r.get("rows") or []}
    return dict(x=x, ids=[v["id"] for v in r["vars"]], mass=float(r["mass"]), skin=float(rows["skin"]["value"]) if "skin" in rows else None,
                rows=r.get("rows") or [], pass_=r.get("pass_"), keys=r.get("keys"))


def ctx_for(run_dir):
    """① 결과 형상으로 문맥 (CAD 다시 만듦 · 약 12 초)."""
    from .. import dimopt
    p1 = part1(run_dir)
    if p1 is None:
        return None, None
    ad, _ = dimopt.adapter_for(run_dir)
    with ad.patched(p1["x"]) as geo:
        ctx = GCtx(geo, p1["mass"], p1["skin"])
    return ctx, p1


MODELS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "models", "glasses_ai")


def pack_path(tag="gm"):
    return os.path.join(MODELS, f"{tag}.pt")


def pack_meta():
    """학습 모델의 ① 치수 (빠른 대조용 — CAD 없이 서버가 방법을 정할 때)."""
    p = pack_path()
    if not os.path.exists(p):
        return None
    import torch
    st = torch.load(p, map_location="cpu", weights_only=False)
    return dict(x=st["info"]["part1_x"], key=st["key"], sha=st.get("sha"))


def available(run_dir):
    """이 실행의 ① 결과 치수가 학습 모델의 ① 치수와 같으면 True (CAD 없이 비교)."""
    try:
        import torch  # noqa: F401
    except ImportError:
        return False
    p1 = part1(run_dir)
    m = pack_meta()
    return bool(p1 and m and len(p1["x"]) == len(m["x"]) and all(abs(a - b) < 1e-6 for a, b in zip(p1["x"], m["x"])))


# ------------------------------------------------------------------ 학습 (데이터 · 형상 AI · 물리 AI · 능동 학습)
class GModels:
    def __init__(self, ctx, st):
        import torch
        from ..tplai.nets import Decoder, FNO3D
        self.ctx = ctx
        self.dec = Decoder(**st["dec_cfg"])
        self.dec.load_state_dict(st["dec"])
        self.dec.eval()
        self.fno = FNO3D(**st["fno_cfg"])
        self.fno.load_state_dict(st["fno"])
        self.fno.eval()
        self.Z = torch.as_tensor(st["z"])
        self.names = st["names"]
        self.mu, self.sd = torch.as_tensor(st["norm"]["mu"]), torch.as_tensor(st["norm"]["sd"])
        self.pts = torch.as_tensor(ctx.pts)
        cs = crop_shape(ctx)
        self.cs = cs
        base = ctx.full(np.zeros(len(ctx.vidx), bool)).reshape(ctx.shape)[ctx.crop].astype(np.float32)
        self.base = torch.as_tensor(base.ravel())
        self.pos = torch.as_tensor(var_crop_index(ctx))
        self.coords = torch.as_tensor(crop_coords(ctx))
        self.cell = torch.as_tensor(ctx.cell_g, dtype=torch.float32)

    def decode(self, z, sharp=1.0):
        import torch
        return torch.sigmoid(sharp * self.dec(z[None] if z.dim() == 1 else z, self.pts))

    def predict(self, occ):              # (B, nv) → (B, 3) 원래 단위
        import torch
        B = occ.shape[0]
        g = self.base.repeat(B, 1).index_copy(1, self.pos, occ).view(B, 1, *self.cs)
        return torch.exp(self.fno(g, self.coords) * self.sd + self.mu)


def crop_shape(ctx):
    return tuple(s.stop - s.start for s in ctx.crop)


def var_crop_index(ctx):
    k, j, i = np.unravel_index(ctx.vidx, ctx.shape)
    c = ctx.crop
    return np.ravel_multi_index((k - c[0].start, j - c[1].start, i - c[2].start), crop_shape(ctx))


def crop_coords(ctx):
    cs = crop_shape(ctx)
    g = np.stack(np.meshgrid(*[np.linspace(-1, 1, n) for n in cs], indexing="ij"), 0).astype(np.float32)
    return g[None]


def beso_data(ctx, lim, log=print, budget=45):
    """정밀 최적화(BESO) 궤적: 설계 칸을 모두 채운 다리에서 출발, 조이는 힘 하한 · 민감도 무작위 섞음 · 덜기/옮기기 비율을 바꿔 10번.
    궤적의 모든 형상이 정밀 계산 정답을 가짐."""
    out, names, labs = [], [], []
    x0 = ctx.occ0[ctx.vidx].copy()
    settings = [(cl, add, seed) for cl, add, seed in
                ((0.30, 0.5, 0), (0.30, 0.0, 1), (0.30, 0.5, 2), (0.40, 0.5, 3), (0.40, 0.0, 4),
                 (0.50, 0.5, 5), (0.35, 0.25, 6), (0.30, 1.0, 7), (0.45, 0.25, 8), (0.30, 0.25, 9))]
    t0 = time.time()
    for cl, add, seed in settings:
        l2 = dict(lim)
        l2["clamp_lo"] = (">=", max(cl, lim["clamp_lo"][1]))
        keys = [k for k in ("clamp_lo", "clamp_hi", "clamp_vm", "bridge_vm") if k in l2]
        R = make_refiner(ctx, keys, l2)
        R.add = add
        rng = np.random.default_rng(seed)
        ev = R.evaluate

        def noisy(occ, ev=ev, rng=rng, seed=seed):
            s = ev(occ)
            if seed:
                s["alpha"] = s["alpha"] * (1 + 0.35 * rng.standard_normal(len(s["alpha"])))
            return s
        R.evaluate = noisy
        _, hist = R.run(x0, budget=budget)
        tag = f"be_{seed}"
        for j, h in enumerate(hist):
            out.append(h["occ"])
            names.append(f"{tag}_{j:02d}")
            labs.append(dict(mass=h["mass"], connected=h["connected"], clamp=h["val"]["clamp_lo"], clamp_vm=h["val"]["clamp_vm"],
                             bridge_vm=h["val"]["bridge_vm"]))
        log(f"  정밀 최적화 궤적 {tag} (하한 {cl} N · 옮기기 {add}) · 형상 {len(hist)} · {time.time() - t0:.0f} s", flush=True)
    return out, names, labs


def train_fno(ctx, shapes, labs, names, steps=1500, log=print, init=None):
    import re
    import torch
    from ..tplai.nets import FNO3D
    torch.manual_seed(0)
    cs = crop_shape(ctx)
    X = np.array([ctx.grid_crop(o) for o in shapes], np.float32)[:, None]
    Y = np.log(np.array([[l[k] for k in KEYS] for l in labs], np.float64))
    mu, sd = Y.mean(0), Y.std(0) + 1e-6
    if init is not None:
        mu, sd = np.array(init[1]["mu"]), np.array(init[1]["sd"])
    Yn = ((Y - mu) / sd).astype(np.float32)
    rng = np.random.default_rng(0)
    grp = np.array([re.sub(r"_\d+(_[de])?$", "", n) for n in names])
    ug = sorted(g for g in set(grp) if g.startswith("be_"))
    gte = set(rng.choice(ug, max(1, round(len(ug) * 0.2)), replace=False))
    te = np.where([g in gte for g in grp])[0]
    tr = np.where([g not in gte for g in grp])[0]
    X, Yn = torch.as_tensor(X), torch.as_tensor(Yn)
    coords = torch.as_tensor(crop_coords(ctx))
    cfg = dict(n_out=len(KEYS), width=12, modes=(min(8, cs[0] // 2), min(12, cs[1] // 2), min(4, cs[2] // 2 + 1)), layers=4)
    net = FNO3D(**cfg)
    if init is not None:
        net.load_state_dict(init[0].state_dict())
    opt = torch.optim.Adam(net.parameters(), 2e-3 if init is None else 7e-4, weight_decay=1e-5)
    sch = torch.optim.lr_scheduler.CosineAnnealingLR(opt, steps, 1e-5)
    t0 = time.time()
    for s in range(steps):
        b = torch.as_tensor(rng.choice(tr, 16))
        loss = ((net(X[b], coords) - Yn[b]) ** 2).mean()
        opt.zero_grad()
        loss.backward()
        opt.step()
        sch.step()
        if s % 300 == 0 or s == steps - 1:
            log(f"  물리 AI {s}/{steps} 손실 {loss.item():.4f} · {time.time() - t0:.0f} s", flush=True)
    net.eval()
    with torch.no_grad():
        p = net(X[torch.as_tensor(te)], coords).numpy() * sd + mu
    rel = np.abs(np.exp(p) - np.exp(Y[te])) / np.exp(Y[te])
    err = {k: round(float(np.median(rel[:, j])), 3) for j, k in enumerate(KEYS)}
    return net, cfg, dict(mu=mu.tolist(), sd=sd.tolist()), dict(test_median_relerr=err, test_runs=sorted(gte), n_train=len(tr), n_test=len(te),
                                                                 seconds=round(time.time() - t0, 1))


def search(ctx, M, keys, lim, z, iters, every=4, cand_every=8, margin=0.05, emit=None, it0=0, total=None, offset=0.0):
    """① AI 탐색: 잠재 z 를 바꿔 가며 [무게 + 고른 기준 위반 벌점] 최소 — 형상 AI 가 그리고 물리 AI 가 예측. 후보 dict 목록."""
    import torch
    m_norm = ctx.mass(np.ones(len(ctx.vidx), bool))
    z = z.clone().requires_grad_(True)
    opt = torch.optim.Adam([z], lr=0.02)
    tgt = {k: (lim[k][0], lim[k][1] * (1 - margin) if lim[k][0] == "<=" else lim[k][1] * (1 + margin)) for k in keys if k != "mass"}
    cands = {}
    for j in range(iters + 1):
        occ = M.decode(z)
        pred = M.predict(occ)[0]
        pr = dict(clamp=pred[0], clamp_vm=pred[1], bridge_vm=pred[2])
        mass = float(ctx.base_g) + (occ[0] * M.cell).sum()
        viol = []
        for k, (op, L) in tgt.items():
            v = pr[ROWKEY[k]]
            viol.append(torch.relu(v / L - 1) if op == "<=" else torch.relu(1 - v / L))
        pen = (10 * torch.stack(viol).sum()) ** 2 if viol else torch.zeros(())
        loss = mass / m_norm + pen + 1e-3 * (z ** 2).sum()
        if j % every == 0 or j == iters:
            with torch.no_grad():
                soft = M.decode(z, 2.0)[0].numpy()
                hard = ctx.attached(soft > 0.5)
            pv = {k: round(float(pr[ROWKEY[k]].detach()), 4) for k in ROWKEY if k != "mass"}
            pv["mass"] = round(ctx.mass(hard), 2)
            pv["skin"] = ctx.skin_T
            if emit:
                emit(dict(it=it0 + j, iters=total or iters, mass_g=round(ctx.mass(hard) + offset, 2), pen=round(float(pen.detach()), 4), pred=pv,
                          inner=inner_mesh(ctx, np.where(hard, np.clip(soft, 0.5, 1), np.minimum(soft, 0.49)))))
            if j % cand_every == 0 or j == iters:
                hk = hashlib.sha1(np.packbits(hard).tobytes()).hexdigest()[:16]
                cands.setdefault(hk, dict(it=it0 + j, occ=hard, pred=pv, z=z.detach().clone()))
        if j == iters:
            break
        opt.zero_grad()
        loss.backward()
        opt.step()
    return cands


def al_data(ctx, st, lim, keysets, rnd, log=print, iters=120):
    """능동 학습: 지금 모델로 역설계 → 나온 형상 정밀 계산."""
    M = GModels(ctx, st)
    rng = np.random.default_rng(rnd)
    starts = [M.names.index("x0")] + list(rng.choice(len(M.names), 2, replace=False))
    seen, S = set(), []
    for keys in keysets:
        for i in starts:
            for c in search(ctx, M, keys, lim, M.Z[int(i)], iters, every=10, cand_every=10).values():
                h = hashlib.sha1(np.packbits(c["occ"]).tobytes()).hexdigest()
                if h not in seen and c["occ"].sum():
                    seen.add(h)
                    S.append(c["occ"])
    L, N = [], []
    for j, o in enumerate(S):
        r = evaluate(ctx, o)
        L.append(dict(mass=r["mass"], connected=r["connected"], clamp=r["clamp"], clamp_vm=r["clamp_vm"], bridge_vm=r["bridge_vm"]))
        N.append(f"al{rnd}_{j:03d}")
    log(f"  능동 학습 {rnd}: AI 탐색 형상 {len(S)}개 정밀 계산", flush=True)
    return S, N, L


def limits_part1(p1):
    lim = {}
    for r in p1["rows"]:
        if r["key"] in ROWKEY:
            lim[r["key"]] = (r["op"], float(r["limit"]))
    return lim


def build(run_dir, log=print):
    """① 결과 폴더(run_dir: 초기 설계 + optimize_result.json)로 ② 내부 구조 형상 AI · 물리 AI 학습 → models/glasses_ai/gm.pt"""
    import torch
    from ..tplai.build import train_sdf
    t0 = time.time()
    ctx, p1 = ctx_for(run_dir)
    lim = limits_part1(p1)
    os.makedirs(MODELS, exist_ok=True)
    dp = os.path.join(MODELS, "gm_data.npz")
    log(f"① 결과 치수 {dict(zip(p1['ids'], p1['x']))} · 무게 {p1['mass']} g · 설계 칸 {len(ctx.vidx)} (한쪽) · 지문 {ctx.key}", flush=True)
    if os.path.exists(dp) and json.loads(str(np.load(dp, allow_pickle=True)["meta"]))["key"] == ctx.key:
        d = np.load(dp, allow_pickle=True)
        S = list(np.unpackbits(d["occ"], axis=1)[:, :len(ctx.vidx)].astype(bool))
        N = [str(x) for x in d["names"]]
        L = json.loads(str(d["labels"]))
    else:
        log("1. 정밀 최적화(BESO) 궤적으로 형상 + 정답", flush=True)
        S, N, L = beso_data(ctx, lim, log)
        S, N, L = [ctx.occ0[ctx.vidx].copy()] + S, ["x0"] + N, [None] + L
        r = evaluate(ctx, S[0])
        L[0] = dict(mass=r["mass"], connected=r["connected"], clamp=r["clamp"], clamp_vm=r["clamp_vm"], bridge_vm=r["bridge_vm"])
        log("2. 1칸 덧붙이기 · 깎기 변형 (3개에 1개)", flush=True)
        V, VN = [], []
        nz, ny, nx = ctx.shape
        for o, nm in list(zip(S, N))[::3]:
            full = ctx.full(o).reshape(ctx.shape)
            for tg, op in (("d", ndimage.binary_dilation), ("e", ndimage.binary_erosion)):
                o2 = ctx.attached(op(full).ravel()[ctx.vidx])
                V.append(o2)
                VN.append(f"{nm}_{tg}")
        for o, nm in zip(V, VN):
            r = evaluate(ctx, o)
            S.append(o)
            N.append(nm)
            L.append(dict(mass=r["mass"], connected=r["connected"], clamp=r["clamp"], clamp_vm=r["clamp_vm"], bridge_vm=r["bridge_vm"]))
        np.savez_compressed(dp, occ=np.packbits(np.array(S), axis=1), names=np.array(N), labels=json.dumps(L), meta=json.dumps(dict(key=ctx.key)))
        log(f"   형상 {len(S)}개 · {time.time() - t0:.0f} s", flush=True)
    sdf_idx = [i for i, n in enumerate(N) if not n.endswith(("_d", "_e")) and not n.startswith("al")]
    log(f"3. 형상 AI 학습 (형상 {len(sdf_idx)}개)", flush=True)
    dec, Z, dcfg, sinfo = train_sdf(ctx, [S[i] for i in sdf_idx], [N[i] for i in sdf_idx], steps=3000)
    log(f"   복원 IoU 평균 {sinfo['iou_mean']} · 최소 {sinfo['iou_min']} · 초기 {sinfo['iou_x0']}", flush=True)

    def okidx():
        return [i for i, l in enumerate(L) if l and l["connected"] and all(l[k] and l[k] > 0 for k in KEYS)]
    ok = okidx()
    log(f"4. 물리 AI 학습 (정답 {len(ok)}개)", flush=True)
    fno, fcfg, norm, finfo = train_fno(ctx, [S[i] for i in ok], [L[i] for i in ok], [N[i] for i in ok])
    log(f"   시험 상대오차 {finfo['test_median_relerr']}", flush=True)
    al_log = [dict(round=0, n=len(ok), err=finfo["test_median_relerr"])]
    keysets = [["clamp_lo", "clamp_hi", "clamp_vm", "bridge_vm"], ["clamp_lo", "clamp_hi"]]
    for rnd in (1, 2):
        st_tmp = dict(dec=dec.state_dict(), dec_cfg=dcfg, z=Z, names=[N[i] for i in sdf_idx], fno=fno.state_dict(), fno_cfg=fcfg, norm=norm)
        AS, AN, AL = al_data(ctx, st_tmp, lim, keysets, rnd, log)
        S, N, L = S + AS, N + AN, L + AL
        ok = okidx()
        fno, fcfg, norm, finfo = train_fno(ctx, [S[i] for i in ok], [L[i] for i in ok], [N[i] for i in ok], steps=600, init=(fno, norm))
        log(f"   능동 학습 {rnd} 후 정답 {len(ok)}개 · 시험 상대오차 {finfo['test_median_relerr']}", flush=True)
        al_log.append(dict(round=rnd, n=len(ok), added=len(AS), err=finfo["test_median_relerr"]))
    np.savez_compressed(dp, occ=np.packbits(np.array(S), axis=1), names=np.array(N), labels=json.dumps(L), meta=json.dumps(dict(key=ctx.key)))
    finfo["active_learning"] = al_log
    info = dict(part1_x=p1["x"], part1_ids=p1["ids"], part1_mass=p1["mass"], skin=p1["skin"], n_var=int(len(ctx.vidx)), shapes_total=len(S),
                shapes_shape_ai=len(sdf_idx), shape_ai=sinfo, physics_ai=finfo, built=time.strftime("%Y-%m-%d %H:%M"), seconds=round(time.time() - t0, 1),
                data="정밀 최적화(BESO) 궤적 10개 + 1칸 변형 + 능동 학습 2회, 정답 = 복셀 FEM 두 경우 (glasses.fem 과 같음)")
    st = dict(key=ctx.key, dec=dec.state_dict(), dec_cfg=dcfg, z=Z, names=[N[i] for i in sdf_idx], fno=fno.state_dict(), fno_cfg=fcfg, norm=norm, info=info)
    p = pack_path()
    torch.save(st, p)
    st["sha"] = hashlib.sha1(open(p, "rb").read()).hexdigest()[:10]
    torch.save(st, p)
    log(f"저장 {p} · {info['seconds']} s", flush=True)
    log(json.dumps(info, ensure_ascii=False, indent=1, default=str))


# ------------------------------------------------------------------ 화면용: 다리 뒤쪽 안쪽 구조 (양쪽) 표면
def inner_mesh(ctx, dens_v):
    """설계 영역이 있는 다리 뒤쪽 상자(양쪽)의 형상 표면 — 겉 CAD 위에 겹쳐 보여 줌. int16 양자화 (P01 프레임과 같은 형식)."""
    import base64
    from skimage.measure import marching_cubes
    d = ctx.fixed.astype(float)
    d[ctx.vidx] = np.asarray(dens_v, float)
    d[ctx.mirror] = np.asarray(dens_v, float)
    g = d.reshape(ctx.shape)
    c = ctx.crop
    nx = ctx.shape[2]
    tris = []
    for xs in (c[2], slice(nx - c[2].stop, nx - c[2].start)):
        sub = np.pad(g[c[0], c[1], xs], 1)
        if sub.max() < 0.5:
            continue
        V, F, _, _ = marching_cubes(sub, 0.5)
        V = (V - 1 + np.array([c[0].start, c[1].start, xs.start])) * H + 0.5 * H
        V = V[:, ::-1] + ctx.o                                  # (z, y, x) → (x, y, z) + 원점
        tris.append(V[F])
    if not tris:
        return None
    pos = np.concatenate(tris).reshape(-1, 3)
    lo, hi = pos.min(0), pos.max(0)
    sc = np.maximum(hi - lo, 1e-6) / 65535.0
    q = np.round((pos - lo) / sc - 32768).astype(np.int16)
    return dict(q16=base64.b64encode(q.tobytes()).decode(), lo=lo.round(4).tolist(), sc=sc.tolist(), triangles=int(len(pos) // 3))


# ------------------------------------------------------------------ ② 역설계 (서버에서 호출)
VERSION = "gai-v1"
REF_BUDGET = 60


def run(run_dir, sel, on_frame=None, iters=160, every=4, use_cache=True):
    import torch
    from .. import memo, progress
    from ..tplai.refine import Refiner  # noqa: F401
    t0 = time.time()
    st = torch.load(pack_path(), map_location="cpu", weights_only=False)
    p1 = part1(run_dir)
    lim = limits_part1(p1)
    keys = [k for k in ("clamp_lo", "clamp_hi", "clamp_vm", "bridge_vm", "mass") if k in sel and k in lim]
    for k in ("clamp_lo", "clamp_hi"):                  # 조이는 힘 범위는 늘 지킴 (내부를 비우면 바로 바뀌는 값)
        if k not in keys:
            keys.append(k)
    mk = memo.key("glasses_ai", VERSION, st["key"], st.get("sha"), sorted(keys), {k: list(v) for k, v in sorted(lim.items())}, iters, every, REF_BUDGET)
    H_ = memo.get(mk, run_dir) if use_cache else None
    if H_ is not None:
        progress.step("같은 문제의 계산 기록 불러오기 (결과 DB)")
        for fr in H_["frames"]:
            if on_frame:
                on_frame(dict(fr, stage=fr.get("stage") or "ai"))
        res = H_["result"]
        res.update(cached=True, seconds=round(time.time() - t0, 1))
        res["gate"].setdefault("hybrid", {})["replay"] = True
        return res
    progress.step("① 결과 형상 다시 만들기 (CAD → 복셀)")
    ctx, _ = ctx_for(run_dir)
    if ctx.key != st["key"]:
        raise RuntimeError("학습 모델과 ① 결과 형상이 다릅니다")
    torch.manual_seed(0)
    M = GModels(ctx, st)
    frames = []

    def emit(fr):
        frames.append(fr)
        if on_frame:
            on_frame(fr)
    z = M.Z[M.names.index("x0")]
    C, done, cands, it0, total = [], set(), {}, 0, iters
    for rnd, mg in enumerate((0.05, 0.10, 0.16)):
        if rnd:
            if any(c["ok"] for c in C):
                break
            z = min(C, key=lambda c: (c["vio"], c["mass"]))["z"]
            total += 60
        progress.step("① AI 탐색 (형상 AI × 물리 AI)" if not rnd else "① AI 탐색 이어서 (기준 여유 늘림)")
        n_it = iters if not rnd else 60
        cands.update(search(ctx, M, keys, lim, z, n_it, every=every, cand_every=8, margin=mg, emit=emit, it0=it0, total=total))
        it0 += n_it
        progress.step("② AI 후보 정밀 계산")
        for hk, c in cands.items():
            if hk in done:
                continue
            done.add(hk)
            r = evaluate(ctx, c["occ"])
            v = row_values(r)
            ok = r["connected"] and all(_ok(lim[k][0], v[k], lim[k][1]) for k in keys)
            vio = sum(_viol(lim[k][0], v[k], lim[k][1]) for k in keys) + (0 if r["connected"] else 9)
            C.append(dict(c, fem=v, ok=ok, vio=vio, mass=r["mass"]))
    okc = [c for c in C if c["ok"]]

    def margin(c):
        return min(((lim[k][1] - c["fem"][k]) / lim[k][1] if lim[k][0] == "<=" else (c["fem"][k] - lim[k][1]) / lim[k][1]) for k in keys if k != "mass")
    if okc:      # 정밀 계산 1회 약 3 초 → 출발점 하나 (가장 가벼운 통과 후보) 에서만 정밀 최적화 (실시간 시연 시간)
        starts = [min(okc, key=lambda c: c["mass"])]
        rule = "가장 가벼운"
    else:
        starts = [min(C, key=lambda c: (c["vio"], c["mass"]))]
        rule = "기준 위반이 가장 작은"
    total_ref = it0 + REF_BUDGET * len(starts)
    lim_txt = " · ".join(f"{G_LABEL.get(k, k)} {'≥' if lim[k][0] == '>=' else '≤'} {lim[k][1]:g}" for k in keys)
    s0 = starts[0]
    emit(dict(it=it0, iters=total_ref, stage="pick", mass_g=round(s0["mass"], 2), pen=0.0, pred=s0["pred"], inner=inner_mesh(ctx, s0["occ"].astype(float)),
              cands=[dict(it=c["it"], mass=round(c["mass"], 2), f1=round(c["fem"]["clamp_lo"], 3), f1p=round(c["pred"]["clamp_lo"], 3), ok=c["ok"],
                          pick=any(c is x for x in starts)) for c in sorted(C, key=lambda c: c["it"])],
              cand_metric=dict(label="조이는 힘", unit="N"), cand_lim=dict(text=lim_txt), cand_rule=rule,
              fem={k: s0["fem"][k] for k in ROWKEY}, note=f"AI 후보 {len(C)}개 정밀 계산 → 기준 통과 {len(okc)}개 중 {rule} 형상 {len(starts)}개에서 정밀 최적화"))
    results = []
    for si, c in enumerate(starts):
        progress.step(f"③ 정밀 최적화 {si + 1}/{len(starts)} (BESO · 정밀 계산)")
        R = make_refiner(ctx, keys, lim)
        base = it0 + REF_BUDGET * si

        def step(k, s2, acc, cur, base=base, si=si):
            if k % 4 == 0:
                emit(dict(it=base + k, iters=total_ref, stage="refine", rit=k, mass_g=round(cur["mass"], 2), pen=0.0, pred={},
                          fem=dict(cur["val"], skin=ctx.skin_T), inner=inner_mesh(ctx, cur["occ"].astype(float)) if k % 8 == 0 else None,
                          note=f"정밀 최적화 {si + 1}/{len(starts)} · {k}회 · 무게 {cur['mass']:.2f} g{'' if cur['ok'] else ' · 기준 맞추는 중'} (재료 덜기 · 옮기기 → 정밀 계산)"))
        bst, hist = R.run(c["occ"], budget=REF_BUDGET, on_step=step)
        results.append(dict(start=c, best=bst, steps=len(hist)))
    okr = [r for r in results if r["best"]["ok"]]
    fin = min(okr, key=lambda r: r["best"]["mass"]) if okr else min(results, key=lambda r: (r["best"]["vio"], r["best"]["mass"]))
    progress.step("④ 최종 형상 정밀 계산 (분포 포함)")
    g = gate(ctx, fin["best"]["occ"], keys, lim, p1, run_dir)
    g["hybrid"] = dict(candidates=dict(checked=len(C), passed=len(okc)), ai_iters=it0, pick_it=fin["start"]["it"], tpl=True,
                       refine=[dict(start_it=r["start"]["it"], start_mass=round(r["start"]["mass"], 2), steps=r["steps"],
                                    mass=round(r["best"]["mass"], 2), ok=r["best"]["ok"]) for r in results])
    g["inner"] = inner_mesh(ctx, fin["best"]["occ"].astype(float))
    res = dict(gate=g, fit=dict(note="① 결과 다리 (설계 칸을 모두 채운 상태) 에서 출발"), selection=keys, model="glasses_ai/gm.pt",
               model_info=st.get("info"), cached=False, seconds=round(time.time() - t0, 1))
    with open(os.path.join(run_dir, "optimize_result_internal.json"), "w", encoding="utf-8") as f:
        json.dump(dict(method="② 내부 구조: 형상 AI (DeepSDF) × 물리 AI (FNO) 잠재 탐색 → 후보 정밀 계산 → 정밀 최적화 (BESO) → 최종 검증",
                       part1=p1, selection=keys, limits={k: list(lim[k]) for k in keys},
                       candidates=[dict(it=c["it"], mass_g=round(c["mass"], 3), ok=c["ok"], fem=c["fem"]) for c in C],
                       refine=g["hybrid"]["refine"], final=dict(rows=g["rows"], pass_=g["pass_"], mass_g=g["mass_g"])),
                  f, ensure_ascii=False, indent=1, default=float)
    files = [f for f in ("opt_final_body.stl", "opt_final_drawing.png", "opt_final_drawing.pdf", "optimize_result_internal.json") if os.path.exists(os.path.join(run_dir, f))]
    memo.put(mk, run_dir, files, dict(frames=frames, result={k: v for k, v in res.items() if k not in ("cached", "seconds")}))
    return res


def default_cached():
    """기본 예시 ② 기록이 결과 DB 에 있는지 (학습 모델이 없으면 True — 미리 계산할 것이 없음)."""
    from .. import memo
    if not os.path.exists(pack_path()):
        return True
    import torch
    st = torch.load(pack_path(), map_location="cpu", weights_only=False)
    lim_ = G.MAT["yield_mpa"] / G.SF
    lim = dict(mass=("<=", G.MASS_LIMIT), clamp_lo=(">=", G.CLAMP_RANGE[0]), clamp_hi=("<=", G.CLAMP_RANGE[1]),
               clamp_vm=("<=", round(lim_, 1)), bridge_vm=("<=", round(lim_, 1)))
    keys = ["clamp_lo", "clamp_hi", "clamp_vm", "bridge_vm", "mass"]
    mk = memo.key("glasses_ai", VERSION, st["key"], st.get("sha"), sorted(keys), {k: list(v) for k, v in sorted(lim.items())}, 160, 4, REF_BUDGET)
    return os.path.exists(os.path.join(memo.DB, mk, "_data.json"))


G_LABEL = dict(mass="총무게", clamp_lo="조이는 힘 (최소)", clamp_hi="조이는 힘 (최대)", clamp_vm="벌림 응력", bridge_vm="브리지 응력")


def gate(ctx, occ, keys, lim, p1, out):
    """최종 형상 정밀 계산 (분포 포함) → 판정 행 (① 의 6개 그대로, 관자놀이 온도는 ① 값) · 분포 · STL · 도면."""
    r = evaluate(ctx, occ, fields=True)
    v = row_values(r)
    rows = []
    for x in p1["rows"]:
        k = x["key"]
        val = v.get(k, x["value"])
        rows.append(dict(key=k, name=x.get("label") or x.get("name") or k, value=round(float(val), 3), op=x["op"], limit=x["limit"],
                         ok=bool(_ok(x["op"], val, x["limit"])), ref=bool(x.get("ref"))))
    pass_ = r["connected"] and all(x["ok"] for x in rows if not x["ref"])
    g = dict(rows=rows, pass_=bool(pass_), mass_g=round(r["mass"], 2), heat=r.get("heat"), connected=r["connected"])
    if out:
        import trimesh
        from skimage.measure import marching_cubes
        full = np.pad(ctx.full(occ).reshape(ctx.shape).astype(float), 1)
        V, F, _, _ = marching_cubes(full, 0.5)
        V = (V - 1) * H + 0.5 * H
        V = V[:, ::-1] + ctx.o
        trimesh.Trimesh(V, F[:, ::-1], process=True).export(os.path.join(out, "opt_final_body.stl"))
        drawing(ctx, occ, g, p1, out)
        g["drawing"] = dict(kind="다리 안쪽 구조도 (복셀)")
    return g


def drawing(ctx, occ, g, p1, out):
    """오른쪽 다리 뒤쪽: 안쪽(머리 쪽)에서 본 재료 두께 지도 + 처음(설계 칸 모두 채움)과 비교."""
    from ..mplkr import pyplot
    plt = pyplot()
    nz, ny, nx = ctx.shape
    c = ctx.crop
    def depth(o):
        f = ctx.full(o).reshape(ctx.shape)[c]
        return f.sum(2) * H                                   # x 방향 재료 두께 (mm)
    a, b = depth(ctx.occ0[ctx.vidx]), depth(occ)
    ext = (ctx.o[1] + c[1].start * H, ctx.o[1] + c[1].stop * H, ctx.o[2] + c[0].start * H, ctx.o[2] + c[0].stop * H)
    fig, ax = plt.subplots(2, 1, figsize=(14, 7.2))
    vmax = max(a.max(), 1)
    for k, (d, t) in enumerate(((a, "① 결과 (속이 꽉 찬 다리)"), (b, f"② 최적 내부 구조 — 무게 {g['mass_g']:.2f} g"))):
        im = ax[k].imshow(np.where(d > 0, d, np.nan), origin="lower", extent=ext, cmap="viridis", vmin=0, vmax=vmax, aspect="equal")
        ax[k].set_title(t + " · 오른쪽 다리 뒤쪽을 안쪽(머리 쪽)에서 본 재료 두께 (mm)", fontsize=11)
        ax[k].set_xlabel("다리 길이 방향 y (mm)")
        ax[k].set_ylabel("높이 z (mm)")
        fig.colorbar(im, ax=ax[k], fraction=0.02)
    fig.suptitle("AI 글래스 — ② 내부 구조 최적 설계 (형상 AI × 물리 AI · 정밀 계산 검증) · 바깥면 · 위아래 모서리 0.9 mm 유지 · 좌우 대칭", fontsize=12)
    fig.tight_layout()
    fig.savefig(os.path.join(out, "opt_final_drawing.png"), dpi=110)
    fig.savefig(os.path.join(out, "opt_final_drawing.pdf"))
    plt.close(fig)


if __name__ == "__main__":
    import sys
    if sys.argv[1] == "build":
        build(sys.argv[2])

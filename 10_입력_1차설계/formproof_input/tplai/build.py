"""템플릿 거치대 학습 데이터 생성 · 형상 AI / 물리 AI 학습 (CPU).

  python -m formproof_input.tplai.build <초기 설계 결과 폴더> --tag T02
    1. 형상 데이터: 위상 최적화(SIMP, formproof_input.optimize.SimpleOptimizer)를 조건 18가지(목표 부피 6 × 하중 비중 3,
       필터 반경 교대)로 45회씩 돌리며 반복 중간 형상 9개씩 저장 + 초기 설계
    2. 변형: 형상마다 1 칸 덧붙이기 · 깎기 (물리 AI 가 형상 주변 성능 변화를 배우게)
    3. 정답: 형상마다 정밀 계산 (formproof_input.fem.evaluate, 초기 설계 판정과 같은 FEM) — 지지와 끊긴 형상은 물리 AI 학습에서 뺌
    4. 형상 AI (DeepSDF auto-decoder, 잠재 16) — 위상 최적화 형상 + 초기 설계로 학습
    5. 물리 AI (FNO, 폭 12) — 전체(변형 포함)로 학습, 10 % 시험
  출력: models/tplai/<tag>.pt (모델 · 문제 지문 · 학습 정보), models/tplai/<tag>_data.npz (형상 · 정답)"""
import argparse
import copy
import hashlib
import json
import os
import time

import numpy as np

from . import KEYS, MODELS, Ctx, labels


def _fast_solver():
    """SIMP 선형 풀이를 pypardiso 직접법으로 (있으면) — 기본 다중격자 CG 보다 이 크기에서 약 15배 빠름."""
    try:
        import pypardiso
    except ImportError:
        return
    from ..optimize import SimpleOptimizer

    def _solver(self, A, fr):                         # pypardiso.spsolve: 전역 풀이기 하나 · 같은 행렬은 분해 재사용 (메모리 안 쌓임)
        A = A.tocsr()
        return lambda b, key: pypardiso.spsolve(A, b)
    SimpleOptimizer._solver = _solver


def _topo_run(args):
    """위상 최적화 한 번 (따로 띄운 프로세스에서 — pypardiso/MKL 메모리가 반복마다 쌓여 끝나면 프로세스째 비움)."""
    spec, x0, vf, w, rmin, iters, snaps = args
    from ..optimize import SimpleOptimizer
    _fast_solver()
    ctx = Ctx(spec, x0)
    opt = SimpleOptimizer(ctx.P, ctx.x0.astype(float), vol_frac=vf, rmin=rmin)
    for c, wi in zip(opt.cases, w):
        c["opt_weight"] = float(wi)
    out = []
    for k in range(1, iters + 1):
        opt.step()
        if k in snaps:
            out.append((f"to_v{vf:.2f}_w{w[0]}{w[1]}_r{rmin}_{k:02d}", ctx.attached(opt.full_density()[ctx.vidx] > 0.5)))
    return out


def topo_shapes(ctx, log=print, iters=45, snaps=(6, 9, 12, 16, 20, 25, 30, 37, 45)):
    import multiprocessing as mp
    out, names = [ctx.x0[ctx.vidx].copy()], ["x0"]
    runs = [(vf, w, 1.5 if i % 2 == 0 else 2.2) for i, (vf, w) in
            enumerate((vf, w) for vf in (0.05, 0.07, 0.09, 0.12, 0.15, 0.19) for w in ((1, 1), (3, 1), (1, 3)))]
    t0 = time.time()
    x0 = ctx.x0.astype(np.uint8)
    with mp.get_context("spawn").Pool(1, maxtasksperchild=1) as pool:
        for ri, res in enumerate(pool.imap(_topo_run, [(ctx.spec, x0, vf, w, rmin, iters, snaps) for vf, w, rmin in runs])):
            for nm, occ in res:
                out.append(occ)
                names.append(nm)
            vf, w, rmin = runs[ri]
            log(f"  위상 최적화 {ri + 1}/{len(runs)} (부피 {vf}, 하중 비중 {w}, 필터 {rmin}) · {time.time() - t0:.0f} s", flush=True)
    return out, names


def variants(ctx, shapes, names):
    from scipy.ndimage import binary_dilation, binary_erosion
    nz, ny, nx = ctx.shape
    V, N = [], []
    for occ, nm in zip(shapes, names):
        full = ctx.full(occ).reshape(nz, ny, nx)
        for tag, op in (("d", binary_dilation), ("e", binary_erosion)):
            f2 = op(full).ravel()
            o2 = ctx.attached(f2[ctx.vidx] & ctx.var[ctx.vidx])
            V.append(o2)
            N.append(f"{nm}_{tag}")
    return V, N


def dedup(shapes, names):
    seen, S, N = set(), [], []
    for o, n in zip(shapes, names):
        h = hashlib.sha1(np.packbits(o).tobytes()).hexdigest()
        if h in seen or o.sum() == 0:
            continue
        seen.add(h)
        S.append(o)
        N.append(n)
    return S, N


def train_sdf(ctx, shapes, names, steps=4000, log=print):
    import torch
    import torch.nn.functional as F
    from .nets import Decoder
    torch.manual_seed(0)
    Y = torch.as_tensor(np.array(shapes, np.float32))
    P = torch.as_tensor(ctx.pts)
    cfg = dict(ld=16, nf=4, hid=128)
    dec = Decoder(**cfg)
    Z = torch.nn.Parameter(0.01 * torch.randn(len(shapes), cfg["ld"]))
    opt = torch.optim.Adam([{"params": dec.parameters(), "lr": 2e-3}, {"params": [Z], "lr": 1e-2}])
    sch = torch.optim.lr_scheduler.CosineAnnealingLR(opt, steps, 1e-5)
    t0 = time.time()
    M = len(ctx.pts)
    for s in range(steps):
        b = torch.randint(0, len(shapes), (8,))
        pi = torch.randint(0, M, (min(768, M),))            # 형상 8개 × 무작위 점 768 개 (CPU 학습 시간)
        logit = dec(Z[b], P[pi])
        loss = F.binary_cross_entropy_with_logits(logit, Y[b][:, pi]) + 1e-4 * (Z[b] ** 2).sum(1).mean()
        opt.zero_grad()
        loss.backward()
        opt.step()
        sch.step()
        if s % 500 == 0 or s == steps - 1:
            log(f"  형상 AI {s}/{steps} 손실 {loss.item():.4f} · {time.time() - t0:.0f} s", flush=True)
    with torch.no_grad():
        ious = []
        for i in range(len(shapes)):
            o = torch.sigmoid(dec(Z[i:i + 1], P))[0] > 0.5
            y = Y[i] > 0.5
            ious.append(float((o & y).sum() / max(int((o | y).sum()), 1)))
    return dec, Z.detach(), cfg, dict(iou_mean=round(float(np.mean(ious)), 3), iou_min=round(float(np.min(ious)), 3),
                                      iou_x0=round(ious[names.index("x0")], 3), seconds=round(time.time() - t0, 1), n=len(shapes))


def train_fno(ctx, shapes, labs, names, steps=1500, log=print, init=None):
    import torch
    from .nets import FNO3D
    torch.manual_seed(0)
    nz, ny, nx = ctx.shape
    X = np.array([ctx.full(o).reshape(nz, ny, nx) for o in shapes], np.float32)[:, None]
    Y = np.log(np.array([[l[k] for k in KEYS] for l in labs], np.float64))
    mu, sd = Y.mean(0), Y.std(0) + 1e-6
    if init is not None:                                   # 능동 학습: 앞 모델 · 정규화에서 이어서 학습
        mu, sd = np.array(init[1]["mu"]), np.array(init[1]["sd"])
    Yn = ((Y - mu) / sd).astype(np.float32)
    rng = np.random.default_rng(0)
    # 시험 = 위상 최적화 실행 단위로 떼어 냄 (같은 실행의 이웃 형상 · 1칸 변형이 학습에 섞이면 오차가 낙관적으로 나옴)
    import re
    grp = np.array([re.sub(r"_\d+(_[de])?$", "", n) for n in names])
    ug = sorted(g for g in set(grp) if not g.startswith(("x0", "al")))     # 능동 학습 형상은 늘 학습에만
    gte = set(rng.choice(ug, max(1, round(len(ug) * 0.15)), replace=False))
    te = np.where([g in gte for g in grp])[0]
    tr = np.where([g not in gte for g in grp])[0]
    X, Yn = torch.as_tensor(X), torch.as_tensor(Yn)
    coords = torch.as_tensor(ctx.xyz_norm.T.reshape(1, 3, nz, ny, nx).copy())
    cfg = dict(n_out=len(KEYS), width=12, modes=(min(8, nz // 2), min(5, ny // 2), min(12, nx // 2 + 1)), layers=4)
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


def beso_shapes(ctx, S, N, lim, keys, log=print, budget=40, n_start=8, scales=(1.0, 0.85)):
    """정밀 최적화(BESO) 궤적 형상: 초기 설계 + 위상 최적화 마지막 형상들에서 출발, 기준값 그대로 · 15 % 엄하게.
    궤적의 모든 형상이 정밀 계산 정답을 가짐 (학습 데이터 보강 — 가볍고 기준을 맞추는 쪽 형상)."""
    from .refine import Refiner
    fin = [i for i, n in enumerate(N) if n.endswith("_45")]
    pick = [N.index("x0")] + [fin[j] for j in np.linspace(0, len(fin) - 1, min(n_start - 1, len(fin))).round().astype(int)]
    out, names, labs = [], [], []
    t0 = time.time()
    for si, i in enumerate(pick):
        for sc in scales:
            lim2 = {k: (op, L * sc if op == "<=" else L / sc) for k, (op, L) in lim.items()}
            R = Refiner(ctx, keys, lim2)
            tag = f"be_{si}_{int(sc * 100)}"
            _, hist = R.run(S[i], budget=budget)
            for j, h in enumerate(hist[1:]):
                out.append(h["occ"])
                names.append(f"{tag}_{j:02d}")
                labs.append(dict(mass=h["mass"], connected=h["connected"], **h["val"]))
            log(f"  정밀 최적화 궤적 {tag} ({N[i]}) · 형상 {len(hist) - 1} · {time.time() - t0:.0f} s", flush=True)
    return out, names, labs


def al_shapes(ctx, st, lim, keysets, rnd, log=print, iters=160, every=10):
    """능동 학습: 지금 모델로 역설계(AI 탐색)를 여러 기준 조합 · 출발점으로 돌려 나온 형상 → 정밀 계산으로 정답 → 물리 AI 재학습."""
    import torch
    from . import Models
    M = Models(ctx, st)
    m_norm = ctx.mass(ctx.x0[ctx.vidx])
    starts = [M.names.index("x0")] + list(np.random.default_rng(rnd).choice(len(M.names), 2, replace=False))
    seen, out = set(), []
    for keys in keysets:
        kidx = [KEYS.index(k) for k in keys]
        for i in starts:
            z = M.Z[int(i)].clone().requires_grad_(True)
            opt = torch.optim.Adam([z], lr=0.02)
            for it in range(iters + 1):
                occ = M.decode(z)
                pred = M.predict(occ)[0]
                mass = float(ctx.base_g) + (occ[0] * M.cell).sum()
                viol = [torch.relu(pred[j] / (lim[k][1] * 0.95) - 1) if lim[k][0] == "<=" else torch.relu(1 - pred[j] / (lim[k][1] * 1.05))
                        for j, k in zip(kidx, keys)]
                loss = mass / m_norm + (10 * torch.stack(viol).sum()) ** 2 + 1e-3 * (z ** 2).sum()
                if it % every == 0:
                    with torch.no_grad():
                        hard = ctx.attached(M.decode(z, 2.0)[0].numpy() > 0.5)
                    h = hashlib.sha1(np.packbits(hard).tobytes()).hexdigest()
                    if h not in seen and hard.sum():
                        seen.add(h)
                        out.append(hard)
                if it < iters:
                    opt.zero_grad()
                    loss.backward()
                    opt.step()
    L, Nm = [], []
    for j, o in enumerate(out):
        r = labels(ctx, o)
        L.append({k: r[k] for k in ("mass", "connected", *KEYS)})
        Nm.append(f"al{rnd}_{j:03d}")
    log(f"  능동 학습 {rnd}: AI 탐색 형상 {len(out)}개 정밀 계산", flush=True)
    return out, Nm, L


def compare(run, keys, log=print):
    """같은 문제를 치수 최적화(dimopt, 매 후보 정밀 계산)로 푼 결과 — 형상 AI 결과와 비교용.
    same_interface: 클램프(핸들바 접촉부 = 형상 AI 문제에서 고정 부품)는 그대로 두고 설계 영역 안 치수만 (공정 비교)
    all: 클램프 폭 · 링 두께까지 바꿈 (형상 AI 문제보다 넓은 설계 자유도)"""
    import shutil
    import tempfile
    from .. import dimopt
    spec = json.load(open(os.path.join(run, "spec.json"), encoding="utf-8"))
    look = bool(spec["template"]["params"].get("look"))
    sets = {"same_interface": ["look_arm_w", "look_arm_t"] if look else ["arm_t"]}
    if not look:
        sets["all"] = None
    out = {}
    for name, only in sets.items():
        d = tempfile.mkdtemp(prefix="cmp_")
        try:
            for f in os.listdir(run):
                if os.path.isfile(os.path.join(run, f)):
                    shutil.copy2(os.path.join(run, f), d)
            r = dimopt.run(d, keys, only=only, use_cache=True)
            out[name] = dict(mass=round(r["mass"], 2), pass_=r["pass_"], unmet=r["unmet"], evals=r["evals"],
                             vars=[dict(id=v["id"], label=v["label"], x_first=v["x_first"], x=v["x"], unit=v["unit"]) for v in r["vars"]])
            log(f"  비교 · 치수 최적화 ({name}): {r['mass0']} → {r['mass']} g · {'충족' if r['pass_'] else '미충족'}", flush=True)
        finally:
            shutil.rmtree(d, ignore_errors=True)
    if look:
        out["all"] = dict(out["same_interface"], note="외형 템플릿은 바꿀 치수가 모두 설계 영역 안")
    return dict(keys=sorted(keys), **out)


def main():
    import torch
    ap = argparse.ArgumentParser()
    ap.add_argument("run")
    ap.add_argument("--tag", required=True)
    ap.add_argument("--reuse-data", action="store_true", help="이미 만든 형상 · 정답(<tag>_data.npz)으로 학습만 다시")
    ap.add_argument("--compare-only", action="store_true", help="저장된 모델에 치수 최적화 비교 결과만 추가")
    a = ap.parse_args()
    if a.compare_only:
        from . import limits_of
        lim, ref, _ = limits_of(a.run)
        p = os.path.join(MODELS, f"{a.tag}.pt")
        st = torch.load(p, map_location="cpu", weights_only=False)
        st["info"]["compare"] = compare(a.run, [k for k in KEYS if k in lim and k not in ref])
        torch.save(st, p)
        print(json.dumps(st["info"]["compare"], ensure_ascii=False, indent=1))
        return
    spec = json.load(open(os.path.join(a.run, "spec.json"), encoding="utf-8"))
    x0 = np.load(os.path.join(a.run, "initial_design.npy"))
    ctx = Ctx(spec, x0)
    os.makedirs(MODELS, exist_ok=True)
    dp = os.path.join(MODELS, f"{a.tag}_data.npz")
    print(f"문제 {spec['template']['id']} · 격자 {ctx.shape} · 설계 변수 칸 {len(ctx.vidx)} · 지문 {ctx.key}", flush=True)
    t0 = time.time()
    if a.reuse_data and os.path.exists(dp):
        d = np.load(dp, allow_pickle=True)
        nv = len(ctx.vidx)
        S = list(np.unpackbits(d["occ"], axis=1)[:, :nv].astype(bool))
        N = [str(x) for x in d["names"]]
        L = json.loads(str(d["labels"]))
        topo_n = int(d["topo_n"])
    else:
        print("1. 위상 최적화로 형상 만들기", flush=True)
        S, N = dedup(*topo_shapes(ctx))
        topo_n = len(S)
        print(f"   형상 {topo_n}개 (중복 제거)", flush=True)
        V, VN = dedup(*variants(ctx, S, N))
        S2, N2 = dedup(S + V, N + VN)
        S, N = S2, N2
        print(f"2. 변형 포함 {len(S)}개", flush=True)
        print("3. 정밀 계산 (FEM) 정답", flush=True)
        L = []
        for i, o in enumerate(S):
            r = labels(ctx, o)
            L.append({k: r[k] for k in ("mass", "connected", *KEYS)})
            if i % 50 == 0:
                print(f"   {i}/{len(S)} · {time.time() - t0:.0f} s", flush=True)
        np.savez_compressed(dp, occ=np.packbits(np.array(S), axis=1), names=np.array(N), labels=json.dumps(L), topo_n=topo_n)
    from . import limits_of
    lim, ref, _ = limits_of(a.run)
    hard_keys = [k for k in KEYS if k in lim and k not in ref]
    if not any(x.startswith("be_") for x in N):
        print("3b. 정밀 최적화(BESO) 궤적으로 형상 보강 (기준 그대로 · 15 % 엄하게)", flush=True)
        BS, BN, BL = beso_shapes(ctx, S, N, lim, hard_keys)
        S, N, L = S + BS, N + BN, L + BL
        np.savez_compressed(dp, occ=np.packbits(np.array(S), axis=1), names=np.array(N), labels=json.dumps(L), topo_n=topo_n)
    be = [i for i, n in enumerate(N) if n.startswith("be_")]
    print(f"   정밀 최적화 궤적 형상 {len(be)}개", flush=True)
    topo = [i for i, n in enumerate(N) if not n.endswith(("_d", "_e")) and not n.startswith(("be_", "al"))]
    sdf_idx = topo + be[::2]                                       # 형상 AI: 위상 최적화 형상 + 정밀 최적화 궤적(2개에 1개)
    print(f"4. 형상 AI 학습 (형상 {len(sdf_idx)}개 = 위상 최적화 {len(topo)} + 정밀 최적화 궤적 {len(be[::2])})", flush=True)
    dec, Z, dcfg, sinfo = train_sdf(ctx, [S[i] for i in sdf_idx], [N[i] for i in sdf_idx])
    print(f"   복원 겹침(IoU) 평균 {sinfo['iou_mean']} · 최소 {sinfo['iou_min']} · 초기 설계 {sinfo['iou_x0']}", flush=True)

    def okidx():
        return [i for i, l in enumerate(L) if l["connected"] and all(l[k] is not None and l[k] > 0 for k in KEYS)]
    ok = okidx()
    print(f"5. 물리 AI 학습 (정답 {len(ok)}개, 지지와 끊긴 형상 제외)", flush=True)
    fno, fcfg, norm, finfo = train_fno(ctx, [S[i] for i in ok], [L[i] for i in ok], [N[i] for i in ok])
    print(f"   시험 상대오차 (중앙값) {finfo['test_median_relerr']}", flush=True)
    al_log = [dict(round=0, n=len(ok), err=finfo["test_median_relerr"])]
    keysets = [hard_keys] + [[k, "interlayer"] if k != "interlayer" else [k] for k in hard_keys if k != "interlayer"]
    for rnd in (1, 2):                                             # 능동 학습 2회 (P01 과 같은 횟수)
        st_tmp = dict(dec=dec.state_dict(), dec_cfg=dcfg, z=Z, names=[N[i] for i in sdf_idx], fno=fno.state_dict(), fno_cfg=fcfg, norm=norm)
        AS, AN, AL = al_shapes(ctx, st_tmp, lim, keysets, rnd)
        S, N, L = S + AS, N + AN, L + AL
        ok = okidx()
        fno, fcfg, norm, finfo = train_fno(ctx, [S[i] for i in ok], [L[i] for i in ok], [N[i] for i in ok], steps=600, init=(fno, norm))
        print(f"   능동 학습 {rnd} 후 정답 {len(ok)}개 · 시험 상대오차 {finfo['test_median_relerr']}", flush=True)
        al_log.append(dict(round=rnd, n=len(ok), added=len(AS), err=finfo["test_median_relerr"]))
    np.savez_compressed(dp, occ=np.packbits(np.array(S), axis=1), names=np.array(N), labels=json.dumps(L), topo_n=topo_n)
    finfo["active_learning"] = al_log
    info = dict(template=spec["template"]["id"], grid=list(ctx.shape), n_var=int(len(ctx.vidx)), shapes_topo=topo_n, shapes_total=len(S),
                shapes_beso=len(be), shapes_shape_ai=len(sdf_idx),
                shape_ai=sinfo, physics_ai=finfo, built=time.strftime("%Y-%m-%d %H:%M"), seconds=round(time.time() - t0, 1),
                data="위상 최적화(SIMP) 18 조건 × 반복 중간 형상 + 1칸 변형 + 정밀 최적화(BESO) 궤적 + 능동 학습 2회, 정답 = formproof_input.fem.evaluate")
    st = dict(key=ctx.key, tag=a.tag, dec=dec.state_dict(), dec_cfg=dcfg, z=Z, names=[N[i] for i in sdf_idx],
              fno=fno.state_dict(), fno_cfg=fcfg, norm=norm, info=info)
    p = os.path.join(MODELS, f"{a.tag}.pt")
    torch.save(st, p)
    sha = hashlib.sha1(open(p, "rb").read()).hexdigest()[:10]
    st["sha"] = sha
    torch.save(st, p)
    print(f"저장: {p} ({os.path.getsize(p) / 1e6:.1f} MB) · {info['seconds']} s", flush=True)
    print(json.dumps(info, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()

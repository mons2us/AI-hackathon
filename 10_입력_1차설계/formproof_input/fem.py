"""Quick check of a voxel design against the spec's criteria (scipy only, no pypardiso).
Used to judge the 1st design before hand-off; the physics stage does the real optimisation.
Element formulation = the team's hex8 (03_자전거거치대/code_3D/fem3d.py)."""
import importlib.util
import os
import numpy as np
import scipy.sparse as sp
import scipy.sparse.linalg as sla
from scipy import ndimage

_FEM3D = os.path.join(os.path.dirname(__file__), "..", "..", "03_자전거거치대", "code_3D", "fem3d.py")
_spec = importlib.util.spec_from_file_location("team_fem3d", _FEM3D)
_team = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_team)
hex8_KB = _team.hex8_KB


def on_mask(P, dens):
    return P.solid | P.rigid | (P.design & (dens > 0.5))


def connected(P, on):
    """True if every active element is joined (face-adjacent) to an element touching a support."""
    nx, ny, nz = P.shape
    lab, n = ndimage.label(on.reshape(nz, ny, nx))
    sup = np.zeros(P.nn, bool)
    for s in P.supports.values():
        sup[s] = True
    touching = sup[P.enodes].any(1) & on
    seed = np.unique(lab.ravel()[touching])
    seed = seed[seed > 0]
    return bool(np.isin(lab.ravel()[on], seed).all()), int(n)


def _free(P, on, case):
    used = np.zeros(P.nn, bool)
    used[P.enodes[on].ravel()] = True
    fixed = [3 * n + d for s in P.supports.values() for n in s for d in range(3)]
    if P.sym_axis is not None and case in "SA":
        ax = P.sym_axis
        plane = np.where(used & (P.nijk[:, ax] == 0))[0]
        dofs = [ax] if case == "S" else [d for d in range(3) if d != ax]
        fixed += [3 * n + d for n in plane for d in dofs]
    dof = np.where(np.repeat(used, 3))[0]
    return np.setdiff1d(dof, np.array(fixed, int))


def evaluate(P, dens, n_modes=2, fields=False, sens=False):
    """fields=True also returns per-element arrays (von Mises, displacement magnitude) for heat maps.
    sens=True also returns per-element sensitivities out["sens"] = dict(modal=, shock=) (정밀 최적화 BESO 용):
      modal = 1차 모드의 요소 변형 에너지 − ω² × 요소 운동 에너지 (진동수 민감도, 대칭 · 반대칭 경우 중 낮은 진동수 경우 가중 1, 다른 경우 0.5)
      shock = 충격 하중 경우들의 요소 변형 에너지 합 (컴플라이언스 민감도)"""
    spec = P.spec
    mat = spec["material"]
    KE, C, B0, _ = hex8_KB(mat["E"], mat["nu"], P.h)
    on = on_mask(P, dens)
    edof = np.stack([3 * P.enodes, 3 * P.enodes + 1, 3 * P.enodes + 2], 2).reshape(len(on), 24)
    idx = np.where(on)[0]
    ke = P.k_scale[idx]
    K = sp.coo_matrix(((KE.ravel()[None, :] * ke[:, None]).ravel(),
                       (np.repeat(edof[idx], 24, 1).ravel(), np.tile(edof[idx], (1, 24)).ravel())),
                      shape=(3 * P.nn, 3 * P.nn)).tocsc()
    me = mat["rho"] * P.h ** 3 * P.m_scale * on
    mn = np.zeros(P.nn)
    np.add.at(mn, P.enodes.ravel(), np.repeat(me / 8, 8))
    mn += P.node_mass
    Mdiag = np.repeat(mn, 3)
    ok_struct, n_parts = connected(P, on)
    out = dict(mass_g=round(float(2 * (me * (~P.rigid)).sum() * 1e6), 1),
               elements=int(on.sum()), connected=ok_struct, parts=n_parts)
    excl = np.zeros(len(on), bool)
    for c in spec["constraints"]:
        for r in c.get("exclude_regions", []):
            excl |= P.region_masks[r]
    judge = on & ~P.rigid & ~excl
    modal = next((c for c in spec["load_cases"] if c["type"] == "modal"), {})
    n_modes = max(n_modes, int(modal.get("modes_per_case", n_modes)))
    dirs = modal.get("excitation_dirs", [])
    freqs = []
    lu_cache = {}
    frf = {}
    for case in (("S", "A") if P.sym_axis is not None else ("F",)):
        fr = _free(P, on, case)
        A = K[fr][:, fr].tocsc()
        lu = sla.splu(A)
        lu_cache[case] = (fr, lu)
        op = sla.LinearOperator(A.shape, matvec=lu.solve, dtype=float)
        Mf = (sp.diags(Mdiag) + P.payload_mass_matrix(case)).tocsr()[fr][:, fr].tocsc()
        k = min(n_modes, A.shape[0] - 2)
        w, V = sla.eigsh(A, k=k, M=Mf, sigma=0, OPinv=op, tol=1e-9)
        order = np.argsort(w)
        w, V = w[order], V[:, order]
        freqs += [float(np.sqrt(abs(x)) / 2 / np.pi) for x in w]
        if sens:
            u1 = np.zeros(3 * P.nn)
            u1[fr] = V[:, 0]
            ue = u1[edof]
            es = np.einsum("ij,jk,ik->i", ue, KE, ue) * P.k_scale
            ek = abs(w[0]) * (me / 8) * (u1.reshape(-1, 3) ** 2).sum(1)[P.enodes].sum(1)
            out.setdefault("_modal", []).append((abs(w[0]), np.where(on, es - ek, 0.0)))
        case_dirs = [d for d in dirs if P.sym_axis is None or P.sym_case(_unit(d)) == case]
        if case_dirs and P.rigid_payloads:
            frf.update(_transmissibility(P, case, fr, Mf, w, V, case_dirs, modal,
                                         node_out=out.setdefault("fields", {}) if fields else None))
    out["freqs_hz"] = sorted(round(f, 1) for f in freqs)
    out["f1_hz"] = out["freqs_hz"][0]
    if frf:
        out["frf"] = frf
        out["transmissibility_band_max"] = round(max(v["Tmax_band"] for v in frf.values()), 3)
    for c in spec["load_cases"]:
        if c["type"] != "inertial":
            continue
        case = P.sym_case(c["dir"])
        fr, lu = lu_cache[case]
        F = P.load_vector(c, dens * on)
        u = np.zeros(3 * P.nn)
        u[fr] = lu.solve(F[fr])
        ue = u[edof]
        s = (C @ B0 @ ue.T).T
        vm = np.sqrt(0.5 * ((s[:, 0] - s[:, 1]) ** 2 + (s[:, 1] - s[:, 2]) ** 2 + (s[:, 2] - s[:, 0]) ** 2)
                     + 3 * (s[:, 3:] ** 2).sum(1))
        if sens:
            sh = out.setdefault("_shock", np.zeros(len(on)))
            sh += np.where(on, np.einsum("ij,jk,ik->i", ue, KE, ue) * P.k_scale, 0.0)
            vmx = out.setdefault("_vm", np.zeros(len(on)))
            np.maximum(vmx, np.where(judge, vm, 0.0), out=vmx)
        if fields:
            un = np.linalg.norm(u.reshape(-1, 3), axis=1)
            out.setdefault("fields", {})[c["name"]] = dict(vm=np.where(on, vm, 0.0), disp=np.where(on, un[P.enodes].mean(1), 0.0),
                                                           on=on.copy(), judged=judge.copy())
        tip = P.mass_sets[c["applies_to"][0]][0]
        d = int(np.argmax(np.abs(c["dir"])))
        out[c["name"]] = dict(vm_max_mpa=round(float(vm[judge].max()), 1),
                              vm_p999_mpa=round(float(np.percentile(vm[judge], 99.9)), 1),
                              s_yy_tension_mpa=round(float(np.maximum(s[judge, 1], 0).max()), 1),
                              tip_disp_mm=round(float(np.abs(u[3 * tip + d]).mean()), 3))
    if sens:
        md = sorted(out.pop("_modal", []), key=lambda t: t[0])
        modal = sum((1.0 if i == 0 else 0.5) * e / (np.abs(e).max() + 1e-30) for i, (_, e) in enumerate(md)) if md else np.zeros(len(on))
        sh = out.pop("_shock", np.zeros(len(on)))
        vmx = out.pop("_vm", np.zeros(len(on)))
        out["sens"] = dict(modal=modal, shock=sh / (sh.max() + 1e-30), vm=vmx / (vmx.max() + 1e-30))
    out["checks"] = judge_constraints(spec, out)
    out["pass"] = all(v["pass"] for v in out["checks"].values() if not v.get("reference")) and ok_struct
    return out


def _unit(d):
    v = np.zeros(3)
    v["xyz".index(d)] = 1.0
    return v


def _transmissibility(P, case, fr, Mf, w, V, dirs, modal, node_out=None):
    """Base-excitation transmissibility of the payload CG (team v3 verify_sys.frf): handlebar moves sinusoidally in
    direction d, |H| = phone-CG motion / handlebar motion, modal superposition with damping ratio zeta.
    Half model: the product (CG motion per mode) x (participation) is the same as in the full model."""
    zeta = float(modal.get("damping_ratio", 0.03))
    lo, hi = modal["excitation_hz"]
    f = np.round(np.arange(5.0, 100.0 + 1e-9, 0.5), 1)
    om = 2 * np.pi * f
    wn = np.sqrt(np.abs(w))
    full = np.zeros((3 * P.nn, V.shape[1]))
    full[fr] = V
    out = {}
    for d in dirs:
        ax = "xyz".index(d)
        r = np.zeros(3 * P.nn)
        r[ax::3] = 1.0
        gam = V.T @ (Mf @ r[fr])                        # participation, mass-normalised modes
        cg = np.zeros(V.shape[1])
        for rp in P.rigid_payloads.values():            # CG translation along d, per mode
            c = rp["cases"][case]
            if ax in c["rigid_dofs"]:
                cg = c["Tw"][c["rigid_dofs"].index(ax)] @ full[rp["dofs"]]
            break
        H = 1 + np.sum((cg * gam)[None, :] * om[:, None] ** 2 /
                       (wn[None, :] ** 2 - om[:, None] ** 2 + 2j * zeta * wn[None, :] * om[:, None]), axis=1)
        T = np.abs(H)
        band = (f >= lo) & (f <= hi)
        if node_out is not None and f"shake_{d}" not in node_out:
            # heat map: every node's motion / handlebar motion, RMS over the road band (same modal superposition)
            acc = np.zeros(P.nn)
            for o in om[band]:
                c = gam * o ** 2 / (wn ** 2 - o ** 2 + 2j * zeta * wn * o)
                U = (full @ c).reshape(-1, 3)
                U[:, ax] += 1.0
                acc += (np.abs(U) ** 2).sum(1)
            node_out[f"shake_{d}"] = np.sqrt(acc / max(int(band.sum()), 1))
        out[d] = dict(freq=f.tolist(), T=np.round(T, 4).tolist(), Tmax_band=round(float(T[band].max()), 3),
                      Tmax_all=round(float(T.max()), 3), f_peak=float(f[np.argmax(T)]), zeta=zeta,
                      modal_gain=np.round(cg * gam, 6).tolist(), f_modes=np.round(wn / 2 / np.pi, 3).tolist())
    return out


def judge_constraints(spec, r):
    ck = {}
    for c in spec["constraints"]:
        if c["quantity"] == "natural_frequency_hz":
            v = r["f1_hz"]
        elif c["quantity"] == "transmissibility_band_max":
            if "frf" not in r:
                continue
            v = max(r["frf"][d]["Tmax_band"] for d in c.get("dirs", r["frf"].keys()))
        elif c["quantity"] == "von_mises_max_mpa":
            v = max(r[n]["vm_max_mpa"] for n in c["load_cases"])
        elif c["quantity"] == "layer_normal_tension_mpa":
            v = max(r[n]["s_yy_tension_mpa"] for n in c["load_cases"])
        else:
            continue          # min_feature / requirement constraints: judged by their own checks
        ok = v >= c["value"] if c["op"] == ">=" else v <= c["value"]
        ck[c["id"]] = dict(value=v, limit=f'{c["op"]} {c["value"]}', **{"pass": bool(ok)})
        if c.get("reference"):
            ck[c["id"]]["reference"] = True             # guide line only (e.g. 1-DOF f1), not part of pass/fail
    return ck

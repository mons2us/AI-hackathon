"""③ 정밀 최적화 — AI 후보에서 출발해 정밀 계산(FEM)만으로 재료를 덜어 내는 BESO 방식 (P01 의 '정밀 최적화' 단계에 해당).

매 반복:
  1. 현재 형상을 정밀 계산 (판정값 + 요소 민감도: 1차 모드 진동수 민감도 + 충격 변형 에너지, fem.evaluate(sens=True))
  2. 기준을 모두 만족하면: 민감도가 가장 낮은 표면 칸 n 개를 덜어 냄 (떠 있는 조각 제거)
     기준을 못 맞추면:  민감도가 가장 높은 이웃 빈칸 n 개를 채움
  3. 새 형상을 정밀 계산 → (만족 + 더 가벼움) 또는 (위반이 줄어듦) 이면 받아들이고 n 을 늘림, 아니면 되돌리고 n 을 반으로
  4. n 이 1 인데 세 번 연속 실패하면 끝
학습 데이터 보강(build.py)에도 같은 과정을 씀 — 모든 중간 형상이 정밀 계산 정답을 가짐."""
import numpy as np

from .. import fem


def _nbr(shape):
    nz, ny, nx = shape
    idx = np.arange(nz * ny * nx).reshape(nz, ny, nx)
    out = []
    for ax in range(3):
        for sh in (1, -1):
            a = np.roll(idx, sh, axis=ax)
            valid = np.ones_like(idx, bool)
            sl = [slice(None)] * 3
            sl[ax] = slice(0, 1) if sh == 1 else slice(-1, None)
            valid[tuple(sl)] = False
            out.append(np.where(valid, a, -1).ravel())
    return np.stack(out, 1)                       # (n, 6) 이웃 칸 번호 (없으면 -1)


class Refiner:
    def __init__(self, ctx, keys, lim, w_modal=1.0, w_shock=1.0, add=0.5):
        self.ctx, self.keys, self.lim, self.add = ctx, keys, lim, add
        self.w = (w_modal, w_shock)
        self.nb = _nbr(ctx.shape)
        self.pos = -np.ones(int(np.prod(ctx.shape)), int)
        self.pos[ctx.vidx] = np.arange(len(ctx.vidx))

    def evaluate(self, occ):
        c = self.ctx
        r = fem.evaluate(c.P, c.density(occ), sens=True)
        ck = r.get("checks") or {}
        val = {k: (float(ck[k]["value"]) if k in ck and ck[k].get("value") is not None else None) for k in ("f1", "transmissibility", "stress", "interlayer")}
        vio, slack = 0.0, 9.0
        for k in self.keys:
            op, L = self.lim[k]
            v = val.get(k)
            g = 9.0 if v is None else ((v - L) / L if op == "<=" else (L - v) / L)
            vio += max(0.0, g)
            slack = min(slack, -g)
        if not r["connected"]:
            vio += 9.0
        s = r.get("sens") or {}
        alpha = self.w[0] * s.get("modal", 0) + self.w[1] * s.get("shock", 0)
        grow = alpha + 2.0 * np.asarray(s.get("vm", 0), float) ** 2        # 채울 곳: 민감도 + 응력이 몰린 곳 (최대 응력 근처를 강하게)
        return dict(grow=np.asarray(grow, float),occ=occ, val=val, vio=vio, slack=slack, ok=vio <= 1e-9, mass=c.mass(occ), alpha=np.asarray(alpha, float), connected=r["connected"])

    def _move(self, st, n):
        c = self.ctx
        occ = st["occ"]
        full = c.full(occ)
        a = st["alpha"]
        nbv = self.nb[c.vidx]                                   # 설계 칸의 이웃 (전체 번호)
        has = nbv >= 0
        nb_on = np.where(has, full[np.maximum(nbv, 0)], False)
        nb_off = np.where(has, ~full[np.maximum(nbv, 0)], True)
        new = occ.copy()
        if st["ok"]:                                            # 덜어 내기: 표면(빈 이웃이 있는) 칸 중 민감도 낮은 순 n 개
            cand = np.where(occ & nb_off.any(1))[0]             # + 민감도 높은 곳 옆 빈칸 n·add 개 채움 (재료를 옮겨 응력 · 진동 여유 확보, BESO)
            if not len(cand):
                return None
            av = a[c.vidx[cand]]
            new[cand[np.argsort(av)[:n]]] = False
            m = int(n * self.add)
            if m:
                fc = np.where(~occ & nb_on.any(1))[0]
                if len(fc):
                    nbi = nbv[fc]
                    fv = np.where(nbi >= 0, st["grow"][np.maximum(nbi, 0)], 0).max(1)
                    new[fc[np.argsort(-fv)[:m]]] = True
            new = c.attached(new)
        else:                                                   # 채우기: 채운 이웃이 있는 빈칸 중 이웃 민감도 높은 순
            cand = np.where(~occ & nb_on.any(1))[0]
            if not len(cand):
                return None
            nbi = nbv[cand]
            av = np.where(nbi >= 0, st["grow"][np.maximum(nbi, 0)], 0).max(1)
            new[cand[np.argsort(-av)[:n]]] = True
        return new

    def run(self, occ, budget=40, rate=0.03, on_step=None, st=None):
        st = st or self.evaluate(occ)
        best = st if st["ok"] else None
        hist = [st]
        fails, it = 0, 0
        add0, relocs = self.add, 0
        while it < budget:
            n = max(1, int(round(rate * st["occ"].sum())))
            new = self._move(st, n)
            it += 1
            if new is None or np.array_equal(new, st["occ"]):
                break
            s2 = self.evaluate(new)
            hist.append(s2)
            acc = (st["ok"] and s2["ok"] and s2["mass"] < st["mass"]) or (not st["ok"] and s2["vio"] < st["vio"] - 1e-6) or \
                (relocs and st["ok"] and s2["ok"] and s2["mass"] <= st["mass"] + 0.05 and s2["slack"] > st["slack"] + 1e-4)
            if acc:
                st = s2
                rate = min(0.08, rate * 1.3)
                fails = 0
                if self.add == 1.0:
                    self.add = add0                      # 옮기기가 통하면 다시 덜기 모드로
                if st["ok"] and (best is None or st["mass"] < best["mass"]):
                    best = st
            else:
                rate *= 0.5
                if n == 1:
                    fails += 1
                    if fails >= 3 and relocs < 3 and st["ok"]:
                        # 덜어 내기가 막히면: 덜어 낸 만큼 민감도 높은 곳에 채우는 '옮기기' (응력 · 진동 여유를 만든 뒤 다시 덜기, 최대 3번)
                        self.add, fails, rate, relocs = 1.0, 0, 0.03, relocs + 1
                    elif fails >= 3:
                        if on_step:
                            on_step(it, s2, False, st)
                        break
            if on_step:
                on_step(it, s2, acc, st)
        self.add = add0
        return best or st, hist

import sys, json, time, numpy as np
import opt_pat as O, adj, adjopt as X
from multiprocessing import Pool
def job(a):
    name, sides, budget, free_pos, w_nose, y0, seed = a
    O.model(); A = adj.Adj(O.M)
    rng = np.random.default_rng(seed)
    z0 = rng.normal(-1, 0.3, A.nl)
    opt = X.Opt(A, sides, budget, free_pos, w_nose)
    t0 = time.time()
    y, z, hist = opt.run(y0, z0, iters=300, log=lambda *a: print(name, *a, flush=True))
    rho, _ = opt.rho_of(z, 8.0); b = X.binarize(A, rho, budget, opt.t_mm)
    mov = opt.parts(y); r = X.verify(A, mov, b, opt.t_mm); r['t_mm'] = round(opt.t_mm, 3)
    return dict(name=name, sides=list(sides), budget=budget, free_pos=free_pos, w_nose=w_nose, y=[float(v) for v in y], rho_bin=b.astype(int).tolist(),
                verify=r, hist=hist[::5], seconds=round(time.time()-t0))
if __name__ == '__main__':
    budget = float(sys.argv[1]) if len(sys.argv) > 1 else 0.3
    py = [y for n, s, y in O.PATENT['mov']]; ps = [s for n, s, y in O.PATENT['mov']]
    jobs = [('pat_free', ps, budget, False, 0.1, py, 0)]
    for k, sides in enumerate([(-1, -1, 1, 1, -1), (-1, 1, 1, 1, -1)]):
        for sd in (1, 2):
            jobs.append((f'lay_free_{k}_{sd}', list(sides), budget, True, 0.1, py, sd))
    with Pool(2) as p: res = p.map(job, jobs)
    for r in res: print(r['name'], r['verify'], [round(v) for v in r['y']], r['seconds'], 's', flush=True)
    json.dump(res, open(f'adj_v2_{budget}.json', 'w'))

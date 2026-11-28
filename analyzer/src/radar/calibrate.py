"""Calibration against engineers' own rankings (plan, phase 4).

Given an expert ranking of units (most structural debt first), report how well the current scores agree (Spearman's
rank correlation, for the absolute and the relative score) and fit non-negative category weights that reproduce the
expert's order as closely as possible. The fit uses each unit's severity per finding kind (points / current weight),
so it never needs a re-scan; the fit is a deterministic hill-climb on Spearman's rho starting from the current
weights. Applying the suggestion saves a new, revertible config version.
"""

from __future__ import annotations


def spearman(a: list[float], b: list[float]) -> float | None:
    n = len(a)
    if n < 3:
        return None

    def ranks(x):
        order = sorted(range(n), key=lambda i: x[i])
        r = [0.0] * n
        i = 0
        while i < n:
            j = i
            while j + 1 < n and x[order[j + 1]] == x[order[i]]:
                j += 1
            for t in range(i, j + 1):
                r[order[t]] = (i + j) / 2 + 1
            i = j + 1
        return r

    ra, rb = ranks(a), ranks(b)
    ma, mb = sum(ra) / n, sum(rb) / n
    cov = sum((x - ma) * (y - mb) for x, y in zip(ra, rb))
    va = sum((x - ma) ** 2 for x in ra) ** 0.5
    vb = sum((y - mb) ** 2 for y in rb) ** 0.5
    return round(cov / (va * vb), 3) if va and vb else None


def calibrate(units: dict[str, dict], ranking: list[str], weights: dict[str, float], k: float, metric: str = "relative") -> dict:
    ranked = [u for u in ranking if u in units]
    if len(ranked) < 3:
        return {"error": "rank at least three units"}
    kinds = sorted({kd for u in ranked for kd in units[u]["kinds"]} | set(weights))
    # severity per kind = points / weight (scores store points)
    sev = {u: {kd: (units[u]["kinds"].get(kd, 0.0) / weights[kd]) if weights.get(kd) else 0.0 for kd in kinds} for u in ranked}
    denom = {u: (units[u]["kloc_eff"] or 0.0) + k if metric == "relative" else 1.0 for u in ranked}

    def score(u, w):
        return sum(w.get(kd, 0.0) * sev[u][kd] for kd in kinds) / denom[u]

    n = len(ranked)
    expert = [float(n - i) for i in range(n)]  # higher = more debt
    current = [score(u, weights) for u in ranked]
    absolute = [score(u, weights) * denom[u] for u in ranked]
    present = [kd for kd in kinds if any(sev[u][kd] > 0 for u in ranked)]  # only these carry information
    # hill-climb on Spearman's rho from the current weights: halve, double or drop one weight at a time and keep a
    # change only if it improves agreement; deterministic, never worse than the current weights
    rho = lambda w: spearman(expert, [score(u, w) for u in ranked]) or -1.0  # noqa: E731
    w = {kd: float(weights.get(kd, 0.0)) for kd in kinds}
    best = rho(w)
    for _ in range(25):
        improved = False
        for kd in present:
            for cand in (w[kd] * 2 or 1.0, w[kd] / 2, 0.0):
                trial = {**w, kd: round(cand, 3)}
                r = rho(trial)
                if r > best + 1e-9:
                    w, best, improved = trial, r, True
        if not improved:
            break
    suggested = {kd: round(v, 2) for kd, v in w.items()}
    after = [score(u, suggested) for u in ranked]
    return {
        "units": ranked,
        "spearman_current": spearman(expert, current),
        "spearman_absolute": spearman(expert, absolute),
        "spearman_suggested": spearman(expert, after),
        "metric": metric,
        "current_weights": {kd: weights.get(kd, 0.0) for kd in kinds},
        "suggested_weights": suggested,
        "fitted_kinds": present,
        "note": "finding kinds that none of the ranked units have keep their current weight",
    }

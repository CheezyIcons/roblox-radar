#!/usr/bin/env python3
"""Undervisited Radar: Rank the Next Roblox Breakout.

Offline forecaster that reads a JSON snapshot of Roblox games and ranks up to 10
eligible games (total visits < 25,000) most likely to reach >= 100,000 total
visits within the next 30 days.

Supports:
  - make.fun program/v1 file interface ($MAKEFUN_INPUT_DIR or /input -> $MAKEFUN_OUTPUT_DIR or /output)
  - stdin-to-stdout JSON piping
  - optional CLI arguments: main.py <input.json> [output.json]
"""

import json
import math
import os
import statistics
import sys

VISIT_CUTOFF = 25000
BREAKOUT_TARGET = 100000.0
MAX_PICKS = 10

_WEIGHTS = [1.0 / math.log2(i + 2) for i in range(MAX_PICKS)]
_DENOMS = [0.0]
for _w in _WEIGHTS:
    _DENOMS.append(_DENOMS[-1] + _w)


def _norm_cdf(x: float) -> float:
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def _ols_full(ys: list[float]) -> tuple[float, float, float, float]:
    n = len(ys)
    if n < 2:
        return 0.0, (ys[0] if ys else 0.0), 0.0, 0.30
    mx = (n - 1) / 2.0
    my = sum(ys) / n
    num = sum((i - mx) * (y - my) for i, y in enumerate(ys))
    den = sum((i - mx) ** 2 for i in range(n))
    slope = num / den if den > 0.0 else 0.0
    intercept = my - slope * mx
    ss_tot = sum((y - my) ** 2 for y in ys)
    ss_res = sum((y - (intercept + slope * i)) ** 2 for i, y in enumerate(ys))
    r2 = 1.0 - ss_res / ss_tot if ss_tot > 1e-12 else 0.0
    s2 = max(ss_res / max(1, n - 2) if n > 2 else 0.06, 0.045)
    se_slope = math.sqrt(s2 / den) if den > 0.0 else 0.30
    return slope, intercept, r2, se_slope


def _active_series(game: dict) -> list[int]:
    dv = game.get("daily_visits") or []
    n_dv = len(dv)
    if n_dv == 0:
        return []
    age = int(game.get("days_since_release", n_dv))
    act = list(dv[max(0, n_dv - age):]) if 0 < age < n_dv else list(dv)
    while len(act) > 1 and act[0] <= 0:
        act = act[1:]
    return act


def _detect_spike(act: list[int]) -> tuple[int, float, float] | None:
    """Detect a single-day artificial/viral spike that reverts toward baseline."""
    n = len(act)
    if n < 4:
        return None
    vals = [max(1.0, float(v)) for v in act]
    best = None
    for k in range(1, n):
        prev_jump = vals[k] / vals[k - 1]
        pre_med = statistics.median(vals[:k])
        med_jump = vals[k] / max(1.0, pre_med)
        if prev_jump >= 2.8 and med_jump >= 3.0:
            if k == n - 1 or vals[-1] < 0.85 * vals[k]:
                if best is None or prev_jump > best[1]:
                    best = (k, prev_jump, pre_med)
    if best is None and n >= 5:
        for k in range(1, n - 1):
            nbr = max(vals[k - 1], vals[k + 1])
            ratio = vals[k] / max(1.0, nbr)
            if ratio >= 2.8:
                pre_med = statistics.median([vals[i] for i in range(n) if i != k])
                if best is None or ratio > best[1]:
                    best = (k, ratio, pre_med)
    return best


def _sum_exp_30(r: float) -> float:
    r = max(-0.40, min(0.32, r))
    if abs(r) < 1e-6:
        return 30.0
    er = math.exp(r)
    return er * (math.exp(30.0 * r) - 1.0) / (er - 1.0)


def _staying_power(fav_rate: float, avg_session_min: float) -> float:
    sf = min(1.0, max(0.0, (fav_rate - 0.01) / 0.09))
    ss = min(1.0, max(0.0, (avg_session_min - 3.0) / 20.0))
    return 0.50 * sf + 0.50 * ss


def _extract_context(games: list[dict]) -> tuple[float, int, float, int]:
    est_slopes: list[float] = []
    grow_slopes: list[float] = []
    for g in games:
        dv = g.get("daily_visits") or []
        n_dv = len(dv)
        age = int(g.get("days_since_release", n_dv))
        visits = float(g.get("visits", 0))
        if visits >= VISIT_CUTOFF and age >= n_dv and n_dv >= 5 and min(dv) > 0:
            slope, _, _, _ = _ols_full([math.log(float(v)) for v in dv])
            est_slopes.append(slope)
        act = _active_series(g)
        if len(act) >= 7 and _detect_spike(act) is None:
            slope, _, r2, _ = _ols_full([math.log(max(1.0, float(v))) for v in act])
            if slope > 0.03 and r2 > 0.40:
                grow_slopes.append(slope)
    n_est = len(est_slopes)
    raw_pd = statistics.median(est_slopes) if n_est > 0 else 0.0
    p_drift = (n_est / (n_est + 10.0)) * raw_pd
    grow_slopes.sort(reverse=True)
    top10_slp = statistics.mean(grow_slopes[:10]) if grow_slopes else 0.0
    return p_drift, n_est, top10_slp, len(games)


def _regime_posteriors(
    p_drift: float, top10_slp: float, n_games: int, n_est: int
) -> dict[str, float] | None:
    if n_games < 40 or n_est < 15:
        return None
    regimes = {
        "zero": (-0.023, 0.050, 0.15),
        "quiet": (-0.008, 0.102, 0.30),
        "normal": (0.001, 0.150, 0.25),
        "viral": (0.027, 0.214, 0.30),
    }
    logw = {}
    for name, (m_pd, m_slp, prior) in regimes.items():
        z1 = (p_drift - m_pd) / 0.008
        z2 = (top10_slp - m_slp) / 0.030
        logw[name] = math.log(prior) - 0.5 * (z1 * z1 + z2 * z2)
    m = max(logw.values())
    w = {k: math.exp(v - m) for k, v in logw.items()}
    total = sum(w.values())
    return {k: v / total for k, v in w.items()}


def _predict_game_breakout_prob(game: dict, p_drift: float) -> float:
    visits = float(game.get("visits", 0))
    need = BREAKOUT_TARGET - visits
    if need <= 0.0:
        return 1.0
    act = _active_series(game)
    if not act or max(act) <= 0:
        return 0.0

    n = len(act)
    vals = [max(1.0, float(v)) for v in act]
    favs = float(game.get("favorites", 0))
    fav_rate = favs / max(1.0, visits)
    avg_ses = float(game.get("avg_session_min", 0.0))
    sp = _staying_power(fav_rate, avg_ses)
    d_fut = 0.45 * p_drift - 0.0025

    spike = _detect_spike(act)
    if spike is not None:
        k_sp, _, pre_med = spike
        tail_mult = 1.5 if k_sp == n - 1 else 2.0
        tail = max(0.0, vals[-1] - pre_med) * tail_mult
        pred = pre_med * _sum_exp_30(d_fut) + tail
        sigma = 0.52
    elif n == 1:
        v0 = vals[0]
        log_mult = -0.45 + 1.45 * sp + 28.0 * p_drift
        if v0 > 1500.0:
            log_mult -= 1.20 * math.log(v0 / 1500.0)
        pred = 30.0 * v0 * math.exp(log_mult)
        sigma = 0.85
    elif n <= 4:
        logs = [math.log(v) for v in vals]
        slope, _, _, se_s = _ols_full(logs)
        avg_v = sum(vals) / n
        lvl = math.exp(sum(logs[-2:]) / 2.0)
        tau2 = 0.008
        g_raw = max(-0.25, min(0.30, slope - p_drift))
        g_shrunk = g_raw * (tau2 / (tau2 + se_s * se_s + 0.020))
        alpha = 0.22 + 0.42 * sp
        r_fut = d_fut + (alpha * g_shrunk if g_shrunk > 0.0 else 0.50 * g_shrunk)
        adj = -0.45 + 0.85 * sp + 16.0 * p_drift
        if avg_v > 1500.0:
            adj -= 1.35 * math.log(avg_v / 1500.0)
        pred = lvl * _sum_exp_30(r_fut) * math.exp(adj)
        sigma = 0.85
    else:
        logs = [math.log(v) for v in vals]
        slope, intercept, _, se_s = _ols_full(logs)
        lf_ols = math.exp(intercept + slope * (n - 1))
        lf_rec = math.exp(sum(logs[-3:]) / 3.0 + max(-0.15, min(0.20, slope)))
        lf = (lf_ols ** 0.75) * (lf_rec ** 0.25)
        s_rec, _, _, _ = _ols_full(logs[-4:])
        g_raw = slope - p_drift
        tau2 = 0.012
        g_ex = g_raw * (tau2 / (tau2 + se_s * se_s))
        if g_ex > 0.0:
            if s_rec < -0.05 and slope > 0.03:
                g_ex *= 0.50
            alpha = 0.20 + 0.44 * sp
            pred = lf * _sum_exp_30(d_fut + alpha * g_ex)
            sigma = 0.53
        else:
            pred = lf * _sum_exp_30(d_fut + 0.50 * g_ex)
            sigma = 0.50

    z = (math.log(max(1.0, pred)) - math.log(need)) / sigma
    return _norm_cdf(z)


def _choose_optimal_k(
    scored: list[tuple[float, str]], reg: dict[str, float] | None
) -> int:
    if not scored:
        return 0
    ps = [p for p, _ in scored[:50]]
    dist = [0.0] * (MAX_PICKS + 1)
    dist[0] = 1.0
    for p in ps:
        nd = [0.0] * (MAX_PICKS + 1)
        q = 1.0 - p
        for c in range(MAX_PICKS):
            nd[c] += dist[c] * q
            nd[c + 1] += dist[c] * p
        nd[MAX_PICKS] += dist[MAX_PICKS]
        dist = nd

    p_zero = dist[0]
    if reg is not None:
        p_zero = max(dist[0], reg["zero"] * (1.0 - ps[0] * ps[0]))

    best_k = 0
    best_es = p_zero
    max_k = min(MAX_PICKS, len(scored))

    for k in range(1, max_k + 1):
        es = 0.0
        for i in range(k):
            pi = ps[i]
            if pi < 1e-6:
                continue
            pi_eff = pi * (1.0 - (reg["zero"] if reg is not None else 0.0) * 0.85)
            d_minus = [0.0] * (MAX_PICKS + 1)
            d_minus[0] = 1.0
            for j, pj in enumerate(ps):
                if j == i:
                    continue
                nd = [0.0] * (MAX_PICKS + 1)
                q = 1.0 - pj
                for c in range(MAX_PICKS):
                    nd[c] += d_minus[c] * q
                    nd[c + 1] += d_minus[c] * pj
                nd[MAX_PICKS] += d_minus[MAX_PICKS]
                d_minus = nd
            inv_d_game = sum(
                d_minus[c] / _DENOMS[max(k, min(MAX_PICKS, c + 1))]
                for c in range(MAX_PICKS + 1)
            )
            if reg is not None:
                non_z = max(1e-6, 1.0 - reg["zero"])
                inv_d_reg = (
                    (reg["quiet"] / non_z) * (1.0 / _DENOMS[max(k, 3)])
                    + (reg["normal"] / non_z) * (1.0 / _DENOMS[max(k, 6)])
                    + (reg["viral"] / non_z) * (1.0 / _DENOMS[max(k, 10)])
                )
                inv_d_exp = 0.35 * inv_d_game + 0.65 * inv_d_reg
            else:
                inv_d_exp = inv_d_game
            es += _WEIGHTS[i] * pi_eff * inv_d_exp
        if es > best_es:
            best_es = es
            best_k = k
    return best_k


def rank_snapshot(snapshot: dict) -> list[str]:
    games = snapshot.get("games") or []
    p_drift, n_est, top10_slp, n_games = _extract_context(games)
    reg = _regime_posteriors(p_drift, top10_slp, n_games, n_est)

    scored: list[tuple[float, str]] = []
    seen: set[str] = set()
    for g in games:
        gid = g.get("id")
        if not isinstance(gid, str) or gid in seen:
            continue
        visits = g.get("visits", 0)
        if not isinstance(visits, (int, float)) or visits >= VISIT_CUTOFF:
            continue
        # Only mark seen after passing eligibility: an ineligible first copy
        # of a duplicated id must not shadow an eligible later copy.
        seen.add(gid)
        prob = _predict_game_breakout_prob(g, p_drift)
        scored.append((prob, gid))

    scored.sort(key=lambda x: (-x[0], x[1]))
    k = _choose_optimal_k(scored, reg)
    return [gid for _, gid in scored[:k]]


def _process_text(text: str) -> str:
    if text.startswith("\ufeff"):
        text = text[1:]
    snapshot = json.loads(text)
    ranked = rank_snapshot(snapshot)
    return json.dumps({"ranked": ranked}, separators=(",", ":")) + "\n"


def _run_dir_mode(in_dir: str, out_dir: str) -> None:
    os.makedirs(out_dir, exist_ok=True)
    for name in sorted(os.listdir(in_dir)):
        if not name.endswith(".in"):
            continue
        in_path = os.path.join(in_dir, name)
        if not os.path.isfile(in_path):
            continue
        out_path = os.path.join(out_dir, name[:-3] + ".out")
        with open(in_path, "r", encoding="utf-8") as f:
            result = _process_text(f.read())
        with open(out_path, "w", encoding="utf-8") as f:
            f.write(result)


def main() -> None:
    if len(sys.argv) >= 2:
        in_arg = sys.argv[1]
        text = sys.stdin.read() if in_arg == "-" else open(in_arg, "r", encoding="utf-8").read()
        result = _process_text(text)
        if len(sys.argv) >= 3:
            with open(sys.argv[2], "w", encoding="utf-8") as f:
                f.write(result)
        else:
            sys.stdout.write(result)
        return

    env_in = os.environ.get("MAKEFUN_INPUT_DIR")
    if env_in:
        env_out = os.environ.get("MAKEFUN_OUTPUT_DIR", "/output")
        _run_dir_mode(env_in, env_out)
        return

    if not sys.stdin.isatty():
        data = sys.stdin.read()
        if data.strip():
            sys.stdout.write(_process_text(data))
            return

    if os.path.isdir("/input"):
        _run_dir_mode("/input", os.environ.get("MAKEFUN_OUTPUT_DIR", "/output"))
        return

    sys.stdout.write('{"ranked":[]}\n')


if __name__ == "__main__":
    main()

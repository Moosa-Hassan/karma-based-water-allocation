"""Coalition experiments + incentive analysis. Writes results.json."""
import json, itertools, time
from .simulation import *
from .. import simulation as S

AREAS3, MOIST3 = FARM_AREAS_ACRES, INITIAL_MOISTURE
def cyc(n):
    return (tuple(FARM_AREAS_ACRES[i % 3] for i in range(n)),
            tuple(INITIAL_MOISTURE[i % 3] for i in range(n)))
def label(p): return "|".join("+".join(str(f+1) for f in g) for g in p)

def metrics(r, ref):
    wk = r.weekly_rows
    bal = [float(x["karma_balance"]) for x in wk]
    neg_events = sum(1 for b in bal if b < -1e-7)
    d = [ (y-yr)*100 for y, yr in zip(r.farm_yields, ref.farm_yields)]
    return dict(mean_yield=r.mean_yield*100, min_yield=r.minimum_yield*100, welfare=r.welfare,
                groundwater=r.groundwater_m3, karma_spent=r.karma_payments_credits,
                farm_yields=[y*100 for y in r.farm_yields], d_farm_pp=d,
                d_welfare=r.welfare-ref.welfare, d_min_pp=(r.minimum_yield-ref.minimum_yield)*100,
                d_gw=r.groundwater_m3-ref.groundwater_m3,
                min_balance=min(bal), neg_balance_events=neg_events,
                ir=all(x >= -1e-6 for x in d), losers=[i+1 for i,x in enumerate(d) if x < -1e-6])

out = {}
t0 = time.time()
# --- A: three-farm scenarios
scen = [s for s in reported_scenarios() if s.name != "verified_need"]
A = []
parts3 = all_partitions((0,1,2))
for sc in scen:
    ind = simulate(sc, "karma"); validate_run(ind)
    A.append(dict(scenario=sc.name, arrangement="individual", method="individual",
                  **metrics(ind, ind)))
    for m in COST_METHODS:
        for p in parts3:
            r = simulate(sc, "coalition_karma", p, m); validate_run(r)
            A.append(dict(scenario=sc.name, arrangement=label(p), method=m, **metrics(r, ind)))
out["three_farm"] = A
print("A done", time.time()-t0, flush=True)

# --- B: five farmers baseline
def sized(n, name):
    a, mo = cyc(n)
    sc = Scenario(name, 20.0, 5.0, (BASELINE_SOIL_LIMITS[0],)*n)
    return sc, a, mo
B = []
sc5, a5, m5 = sized(5, "baseline_5")
ind5 = simulate(sc5, "karma", farm_areas_acres=a5, initial_moisture=m5); validate_run(ind5)
B.append(dict(arrangement="individual", method="individual", **metrics(ind5, ind5)))
for m in COST_METHODS:
    for p in all_partitions(tuple(range(5))):
        r = simulate(sc5, "coalition_karma", p, m, a5, m5); validate_run(r)
        B.append(dict(arrangement=label(p), method=m, **metrics(r, ind5)))
out["five_farm"] = B
print("B done", time.time()-t0, flush=True)

# --- C: ten farmers
C = []
sc10, a10, m10 = sized(10, "baseline_10")
ind10 = simulate(sc10, "karma", farm_areas_acres=a10, initial_moisture=m10); validate_run(ind10)
C.append(dict(arrangement="individual", method="individual", **metrics(ind10, ind10)))
for m in COST_METHODS:
    r = simulate(sc10, "coalition_karma", (tuple(range(10)),), m, a10, m10); validate_run(r)
    C.append(dict(arrangement="grand", method=m, **metrics(r, ind10)))
out["ten_farm"] = C
print("C done", time.time()-t0, flush=True)

# --- D: one-week coalition game (day-56 scarce snapshot from the deliverable)
from .equilibrium import (DEMAND_M3, BALANCES, SUPPLY_M3, BID_GRID, CONTINUATION_VALUES,
                          URGENCIES, _value)
D = []
profiles = list(itertools.product(BID_GRID, repeat=3))
def settle(p, bids, m):
    al, sh, _ = allocate_coalition_karma(p, list(DEMAND_M3), list(BALANCES), list(bids), SUPPLY_M3, m)
    return al, sh
for p in parts3:
    for m in COST_METHODS:
        cache = {b: settle(p, b, m) for b in profiles}
        for lam in CONTINUATION_VALUES:
            def U(b):
                al, sh = cache[b]; pool = sum(sh)
                return tuple(_value(i, al[i]) + lam*(pool/3 - sh[i]) for i in range(3))
            pay = {b: U(b) for b in profiles}
            eq = []
            for b in profiles:
                ok = True
                for f in range(3):
                    for alt in BID_GRID:
                        d = list(b); d[f] = alt
                        if pay[tuple(d)][f] > pay[b][f] + 1e-9: ok = False; break
                    if not ok: break
                if ok: eq.append(b)
            hb = tuple(URGENCIES); base = U_h = None
            def Uh(b):
                al, sh = settle(p, b, m); pool = sum(sh)
                return tuple(_value(i, al[i]) + lam*(pool/3 - sh[i]) for i in range(3))
            base = Uh(hb); gains = []
            for f in range(3):
                best = base[f]
                for alt in set(BID_GRID) | {hb[f]}:
                    d = list(hb); d[f] = alt
                    best = max(best, Uh(tuple(d))[f])
                gains.append(best - base[f])
            D.append(dict(partition=label(p), method=m, lam=lam, n_eq=len(eq),
                          eq=[list(e) for e in eq[:6]], gains=gains,
                          truthful_is_ne=max(gains) <= 1e-9))
out["one_week"] = D
print("D done", time.time()-t0, flush=True)
json.dump(out, open("results.json", "w"), indent=1)

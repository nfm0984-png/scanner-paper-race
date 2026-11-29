#!/usr/bin/env python3
"""Monte Carlo sanity check of the race's bankroll rules (paper only, no network).

Each simulated day: ~25 singles (25% Double-grade, 15% strong, 60% base) and up to 6
2-pick combos, priced like the real scanner picks (35-89c, combos = leg x leg), funded
in order with the same %-of-equity tiers, 10% ticket cap, 15% Double-only reserve,
no-cash skips and 25%/15% drawdown brake as race.py. Win probability = price + edge.
"""
import os, random, statistics, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import race


def run(edge, days=30, paths=3000, seed=7):
    rnd = random.Random(seed)
    finals, ruin50, ruin20, minfrac = [], 0, 0, []
    for _ in range(paths):
        st = race.new_state()
        sd = st["sides"]["kalshi"]
        low = 100.0
        for _d in range(days):
            bets = []
            for _ in range(25):
                r = rnd.random()
                tier = "double" if r < 0.25 else ("strong" if r < 0.40 else "base")
                px = rnd.uniform(0.35, 0.89)
                bets.append((tier, px, race.TIER_PCT[tier], tier == "double"))
            for _ in range(6):
                px = rnd.uniform(0.40, 0.80) * rnd.uniform(0.40, 0.80)
                both = rnd.random() < 0.3
                bets.append(("combo", px, race.PCT_COMBO_DOUBLE if both else race.PCT_COMBO, both))
            rnd.shuffle(bets)
            bets.sort(key=lambda b: -int(b[3]))  # grade first (start order is random anyway)
            open_ = []
            for tier, px, pct, dbl in bets:
                br = race.bankroll(st, "kalshi")
                stake, _ = race.size_stake(pct, px, 0.0, br)
                if stake < race.MIN_STAKE or sd["cash"] < stake:
                    continue
                if not dbl and sd["cash"] - stake < br["reserve"]:
                    continue
                sd["cash"] -= stake
                p = (px + edge) if tier != "combo" else (px ** 0.5 + edge) ** 2
                open_.append((stake, px, rnd.random() < p))
                st["trades"].append({"side": "kalshi", "status": "open", "cost": stake, "kind": "single"})
            st["trades"] = []
            for stake, px, won in open_:
                if won:
                    sd["cash"] += stake / px
            eq = sd["cash"]
            low = min(low, eq)
            race.bankroll(st, "kalshi")
        finals.append(sd["cash"])
        minfrac.append(low)
        ruin50 += sd["cash"] < 50
        ruin20 += low < 20
    q = statistics.quantiles(finals, n=20)
    return {"edge": edge, "median": round(statistics.median(finals), 2), "p5": round(q[0], 2), "p95": round(q[-1], 2),
            "P(end<$50)": round(ruin50 / paths, 3), "P(ever<$20)": round(ruin20 / paths, 3),
            "median_low": round(statistics.median(minfrac), 2)}


if __name__ == "__main__":
    for e in (-0.03, 0.0, 0.02, 0.04):
        print(run(e))

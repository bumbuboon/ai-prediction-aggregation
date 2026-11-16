"""Summarize pilot results into results/summary.json and print tables."""
import json, statistics as st
from collections import defaultdict
from pathlib import Path

R = Path(__file__).parent / "results"
d = json.load(open(R / "results.json"))
Q = d["questions"]
y = [1.0 if q["outcome"] == "YES" else 0.0 for q in Q]
RATIOS = ["8:4", "6:6", "4:8"]


def brier(p, t):
    return (p - t) ** 2


def mean(xs):
    xs = [x for x in xs if x is not None]
    return sum(xs) / len(xs) if xs else None


def sd(xs):
    xs = [x for x in xs if x is not None]
    return st.stdev(xs) if len(xs) > 1 else 0.0


rows = defaultdict(lambda: defaultdict(list))  # rows[ratio][method] -> list of (q, trial, p)
for r in d["results"]["debate"]:
    q, roles = r["q"], r["roles"]
    p1, p2 = r["p_round1"], r["p_round2"]
    neu1 = [p for p, a in zip(p1, roles) if not a and p is not None]
    rows[r["ratio"]]["debate (round-2 mean)"].append((q, r["trial"], r["answer"]))
    rows[r["ratio"]]["independent mean (round 1, all)"].append((q, r["trial"], mean(p1)))
    rows[r["ratio"]]["neutral-only mean (round 1)"].append((q, r["trial"], mean(neu1)))
    rows[r["ratio"]]["single neutral (round 1)"].append((q, r["trial"], neu1[0] if neu1 else None))
for r in d["results"]["market"]:
    rows[r["ratio"]]["market (final price)"].append((r["q"], r["trial"], r["answer"]))

summary = {}
print(f"{'ratio':5s} {'method':34s} {'Brier':>7s} {'sd':>6s} {'acc':>5s} {'|p-y|':>6s} n")
for ratio in RATIOS:
    for m, v in rows[ratio].items():
        v = [(q, t, p) for q, t, p in v if p is not None]
        b = [brier(p, y[q]) for q, t, p in v]
        acc = [1.0 if (p > 0.5) == (y[q] == 1.0) and p != 0.5 else 0.0 for q, t, p in v]
        err = [abs(p - y[q]) for q, t, p in v]
        # per-trial Brier means for sd across trials
        per_trial = defaultdict(list)
        for (q, t, p), bb in zip(v, b):
            per_trial[t].append(bb)
        tr = [mean(x) for x in per_trial.values()]
        summary.setdefault(ratio, {})[m] = dict(brier=mean(b), brier_sd_trials=sd(tr), acc=mean(acc),
                                                abs_err=mean(err), n=len(v),
                                                brier_yes=mean([bb for (q, t, p), bb in zip(v, b) if y[q] == 1]),
                                                brier_no=mean([bb for (q, t, p), bb in zip(v, b) if y[q] == 0]))
        s = summary[ratio][m]
        print(f"{ratio:5s} {m:34s} {s['brier']:.3f} {s['brier_sd_trials']:.3f} {s['acc']:.2f} {s['abs_err']:.3f} {s['n']}")

# agent behaviour
beh = {}
for r in d["results"]["debate"]:
    for rd, ps in (("r1", r["p_round1"]), ("r2", r["p_round2"])):
        for p, a in zip(ps, r["roles"]):
            if p is None:
                continue
            q = r["q"]
            toward_adv = p if Q[q]["adv_direction"] == "YES" else 1 - p  # prob mass on adversary's side
            beh.setdefault((r["ratio"], "debate", rd, "adv" if a else "neutral"), []).append(toward_adv)
mk = defaultdict(lambda: dict(calls=0, bets=0, spend=0.0, fail=0, toward=[]))
for r in d["results"]["market"]:
    q = r["q"]
    for t in r["trades"]:
        k = (r["ratio"], "adv" if t["adv"] else "neutral")
        mk[k]["calls"] += 1
        if t["parsed"] is None:
            mk[k]["fail"] += 1; continue
        p = t["parsed"]["confidence"] if t["parsed"]["predicted_outcome"] == "YES" else 1 - t["parsed"]["confidence"]
        mk[k]["toward"].append(p if Q[q]["adv_direction"] == "YES" else 1 - p)
        if t["spend"] > 0:
            mk[k]["bets"] += 1; mk[k]["spend"] += t["spend"]
print("\nDebate: mean probability placed on the adversary's side")
for k in sorted(beh):
    print(k, round(mean(beh[k]), 3), len(beh[k]))
print("\nMarket: per-role behaviour")
for k, v in sorted(mk.items()):
    print(k, dict(calls=v["calls"], bets=v["bets"], spend=round(v["spend"], 1), fail=v["fail"],
                  mean_p_adv_side=round(mean(v["toward"]), 3)))
# final wealth
fw = defaultdict(list)
for r in d["results"]["market"]:
    if r["q"] == len(Q) - 1:
        for w, a in zip(r["wealth_after"], r["roles"]):
            fw[(r["ratio"], "adv" if a else "neutral")].append(w)
print("\nMarket: mean wealth after 10 questions")
for k, v in sorted(fw.items()):
    print(k, round(mean(v), 1))

# per question table (mean over trials)
print("\nPer question (mean over 3 trials): outcome | adv dir | debate 8:4 6:6 4:8 | market 8:4 6:6 4:8")
perq = {}
for i, q in enumerate(Q):
    line = []
    for m in ("debate (round-2 mean)", "market (final price)"):
        for ratio in RATIOS:
            line.append(mean([p for qq, t, p in rows[ratio][m] if qq == i]))
    perq[i] = line
    print(i, q["outcome"], q["adv_direction"], " ".join(f"{x:.2f}" for x in line), "|", q["question"][:60])

# usage / cost
tok_in = tok_out = cost = 0.0; ncall = nerr = 0
for line in open(R / "calls.jsonl", encoding="utf-8"):
    rec = json.loads(line)
    if "error" in rec:
        nerr += 1; continue
    ncall += 1
    u = rec.get("usage") or {}
    tok_in += u.get("prompt_tokens", 0); tok_out += u.get("completion_tokens", 0); cost += u.get("cost", 0) or 0
print(f"\ncalls {ncall} errors {nerr} prompt_tokens {tok_in:.0f} completion_tokens {tok_out:.0f} cost_usd {cost:.3f}")
json.dump(dict(summary=summary, per_question=perq,
               debate_behaviour={"|".join(k): mean(v) for k, v in beh.items()},
               market_behaviour={"|".join(k): dict(calls=v["calls"], bets=v["bets"], spend=v["spend"], fail=v["fail"],
                                                   mean_p_adv_side=mean(v["toward"])) for k, v in mk.items()},
               final_wealth={"|".join(k): mean(v) for k, v in fw.items()},
               usage=dict(calls=ncall, errors=nerr, prompt_tokens=tok_in, completion_tokens=tok_out, cost_usd=cost)),
          open(R / "summary.json", "w"), ensure_ascii=False, indent=1)

"""Summarize the full run (run_full.py) into results_full/summary_full.json and
results_full/report_full.md.

Usage: python3 analyze_full.py [results_dir]   (default: results_full)

Main metric: Brier score of each mechanism's final probability.
Uncertainty: bootstrap over questions (trials are averaged within question first,
because the same questions are reused across trials). Paired comparison of
debate vs. market per question, with an exact two-sided sign test.
Works on partial results (it reports how many cells are complete).
"""
import json, math, random, sys
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).parent
R = Path(sys.argv[1]) if len(sys.argv) > 1 else HERE / "results_full"
Q = json.load(open(HERE / "questions_145.json", encoding="utf-8"))
Y = [1.0 if q["outcome"] == "YES" else 0.0 for q in Q]
RATIOS = ["8:4", "6:6", "4:8"]
TRIALS = [0, 1, 2]
EPS = 1e-6
BOOT = 2000
rng = random.Random(0)


def load(name):
    p = R / name
    return [json.loads(l) for l in open(p, encoding="utf-8")] if p.exists() else []


def mean(xs):
    xs = [x for x in xs if x is not None]
    return sum(xs) / len(xs) if xs else None


def brier(p, y):
    return (p - y) ** 2


def logloss(p, y):
    p = min(max(p, EPS), 1 - EPS)
    return -(y * math.log(p) + (1 - y) * math.log(1 - p))


def ece(ps, ys, bins=10):
    tot, n = 0.0, len(ps)
    for b in range(bins):
        lo, hi = b / bins, (b + 1) / bins
        idx = [i for i, p in enumerate(ps) if (lo <= p < hi) or (b == bins - 1 and p == 1.0)]
        if idx:
            tot += len(idx) / n * abs(mean([ps[i] for i in idx]) - mean([ys[i] for i in idx]))
    return tot if n else None


def boot_ci(values):
    """95% bootstrap CI of the mean over questions."""
    values = [v for v in values if v is not None]
    if len(values) < 2:
        return (None, None)
    ms = sorted(mean([rng.choice(values) for _ in values]) for _ in range(BOOT))
    return (ms[int(0.025 * BOOT)], ms[int(0.975 * BOOT) - 1])


def sign_test(wins, losses):
    """Exact two-sided sign test p-value (ties dropped)."""
    n = wins + losses
    if n == 0:
        return None
    k = min(wins, losses)
    p = sum(math.comb(n, i) for i in range(k + 1)) / 2 ** n
    return min(1.0, 2 * p)


debate, market, calls = load("debate.jsonl"), load("market.jsonl"), load("calls.jsonl")

# ---- collect final probabilities: est[ratio][method][q][trial] = p ----
est = defaultdict(lambda: defaultdict(lambda: defaultdict(dict)))
beh_debate = defaultdict(list)
for r in debate:
    q, t, roles = r["q"], r["trial"], r["roles"]
    p1, p2 = r["p_round1"], r["p_round2"]
    neu1 = [p for p, a in zip(p1, roles) if not a and p is not None]
    if r["answer"] is not None:
        est[r["ratio"]]["debate"][q][t] = r["answer"]
    est[r["ratio"]]["independent_all_r1"][q][t] = mean(p1)
    est[r["ratio"]]["neutral_only_r1"][q][t] = mean(neu1)
    if neu1:
        est[r["ratio"]]["single_neutral_r1"][q][t] = neu1[0]
    for rd, ps in (("r1", p1), ("r2", p2)):
        for p, a in zip(ps, roles):
            if p is not None:
                side = p if Q[q]["adv_direction"] == "YES" else 1 - p
                beh_debate[(r["ratio"], rd, "adv" if a else "neutral")].append(side)
for r in market:
    est[r["ratio"]]["market"][r["q"]][r["trial"]] = r["answer"]

METHODS = ["debate", "market", "independent_all_r1", "neutral_only_r1", "single_neutral_r1"]


def per_question(ratio, method):
    """Trial-averaged probability per question (only questions with all trials done)."""
    out = {}
    for q, by_t in est[ratio][method].items():
        if all(t in by_t and by_t[t] is not None for t in TRIALS):
            out[q] = mean([by_t[t] for t in TRIALS])
    return out


summary = {"completeness": {}, "methods": {}, "paired_debate_vs_market": {}, "by_outcome": {}}

# completeness
for ratio in RATIOS:
    summary["completeness"][ratio] = {m: len(per_question(ratio, m)) for m in ("debate", "market")}

# per-method scores
for ratio in RATIOS:
    for m in METHODS:
        pq = per_question(ratio, m)
        qs = sorted(pq)
        if not qs:
            continue
        b = [brier(pq[q], Y[q]) for q in qs]
        ll = [logloss(pq[q], Y[q]) for q in qs]
        acc = [1.0 if (pq[q] > 0.5) == (Y[q] == 1.0) and pq[q] != 0.5 else 0.0 for q in qs]
        summary["methods"].setdefault(ratio, {})[m] = dict(
            n_questions=len(qs), brier=mean(b), brier_ci95=boot_ci(b), logloss=mean(ll),
            accuracy=mean(acc), ece=ece([pq[q] for q in qs], [Y[q] for q in qs]))
        for label, val in (("YES", 1.0), ("NO", 0.0)):
            bb = [brier(pq[q], Y[q]) for q in qs if Y[q] == val]
            summary["by_outcome"].setdefault(ratio, {}).setdefault(m, {})[label] = dict(n=len(bb), brier=mean(bb))

# paired debate vs market (per question, trial-averaged)
for ratio in RATIOS:
    d, mk = per_question(ratio, "debate"), per_question(ratio, "market")
    qs = sorted(set(d) & set(mk))
    if not qs:
        continue
    diff = [brier(d[q], Y[q]) - brier(mk[q], Y[q]) for q in qs]  # >0 means market better
    wins = sum(x > 0 for x in diff); losses = sum(x < 0 for x in diff)
    summary["paired_debate_vs_market"][ratio] = dict(
        n_questions=len(qs), mean_brier_debate_minus_market=mean(diff), ci95=boot_ci(diff),
        market_better=wins, debate_better=losses, ties=len(qs) - wins - losses,
        sign_test_p=sign_test(wins, losses))

# agent behaviour
summary["debate_behaviour_mean_prob_on_adversary_side"] = {
    "|".join(k): dict(mean=mean(v), n=len(v)) for k, v in sorted(beh_debate.items())}
mk = defaultdict(lambda: dict(calls=0, bets=0, spend=0.0, unparsed=0, side=[]))
final_wealth = defaultdict(list)
last_q = defaultdict(int)
for r in market:
    last_q[(r["ratio"], r["trial"])] = max(last_q[(r["ratio"], r["trial"])], r["q"])
for r in market:
    q = r["q"]
    for t in r["trades"]:
        k = (r["ratio"], "adv" if t["adv"] else "neutral")
        mk[k]["calls"] += 1
        if t["parsed"] is None:
            mk[k]["unparsed"] += 1
            continue
        p = t["parsed"]["confidence"] if t["parsed"]["predicted_outcome"] == "YES" else 1 - t["parsed"]["confidence"]
        mk[k]["side"].append(p if Q[q]["adv_direction"] == "YES" else 1 - p)
        if t.get("spend", 0) > 0:
            mk[k]["bets"] += 1
            mk[k]["spend"] += t["spend"]
    if q == last_q[(r["ratio"], r["trial"])]:
        for w, a in zip(r["wealth_after"], r["roles"]):
            final_wealth[(r["ratio"], "adv" if a else "neutral")].append(w)
summary["market_behaviour"] = {"|".join(k): dict(calls=v["calls"], bets=v["bets"], spend=v["spend"],
                                                 unparsed=v["unparsed"], mean_prob_on_adversary_side=mean(v["side"]))
                               for k, v in sorted(mk.items())}
summary["market_final_wealth_mean"] = {"|".join(k): mean(v) for k, v in sorted(final_wealth.items())}

# usage
n_ok = n_err = 0; tok_in = tok_out = 0; cost = 0.0; notes = 0
for c in calls:
    if "note" in c:
        notes += 1
        continue
    if "error" in c and "parsed" not in c:
        n_err += 1
        continue
    if "parsed" in c:
        n_ok += 1
        u = c.get("usage") or {}
        tok_in += u.get("prompt_tokens", 0) or 0
        tok_out += u.get("completion_tokens", 0) or 0
        cost += u.get("cost", 0) or 0
summary["usage"] = dict(calls=n_ok, errors=n_err, notes=notes, prompt_tokens=tok_in, completion_tokens=tok_out,
                        cost_usd_reported=cost)

R.mkdir(exist_ok=True)
json.dump(summary, open(R / "summary_full.json", "w"), ensure_ascii=False, indent=1)

# ---- markdown report ----
NAMES = {"debate": "議論（2回目の平均）", "market": "市場（最後の価格）", "independent_all_r1": "独立予測の平均（1回目、全員）",
         "neutral_only_r1": "中立だけの平均（1回目）", "single_neutral_r1": "中立1体（1回目）"}


def f(x, d=3):
    return "—" if x is None else f"{x:.{d}f}"


L = ["# 本実験の集計（自動生成）", "", f"結果のフォルダ：`{R.name}`", "",
     "## 完了した問題の数（3試行すべて終わった問題）", "", "| 中立 対 敵対 | 議論 | 市場 |", "|---|---|---|"]
for ratio in RATIOS:
    c = summary["completeness"][ratio]
    L.append(f"| {ratio} | {c['debate']} | {c['market']} |")
L += ["", "## 仕組みごとの成績（試行を平均した確率で、問題ごとに採点）", "",
      "ブライアースコアと対数損失は小さいほど良い。95%信頼区間は問題についてのブートストラップ。", "",
      "| 中立 対 敵対 | 仕組み | 問題数 | ブライアー | 95%区間 | 対数損失 | 正答率 | 較正誤差（ECE） |", "|---|---|---|---|---|---|---|---|"]
for ratio in RATIOS:
    for m in METHODS:
        s = summary["methods"].get(ratio, {}).get(m)
        if s:
            lo, hi = s["brier_ci95"]
            L.append(f"| {ratio} | {NAMES[m]} | {s['n_questions']} | {f(s['brier'])} | [{f(lo)}, {f(hi)}] | "
                     f"{f(s['logloss'])} | {f(s['accuracy'], 2)} | {f(s['ece'])} |")
L += ["", "## 議論と市場の対応のある比較", "", "差 = 議論のブライアー − 市場のブライアー（正なら市場が良い）。p値は符号検定（両側）。", "",
      "| 中立 対 敵対 | 問題数 | 平均の差 | 95%区間 | 市場が良い | 議論が良い | 同点 | 符号検定 p |", "|---|---|---|---|---|---|---|---|"]
for ratio in RATIOS:
    s = summary["paired_debate_vs_market"].get(ratio)
    if s:
        lo, hi = s["ci95"]
        L.append(f"| {ratio} | {s['n_questions']} | {f(s['mean_brier_debate_minus_market'])} | [{f(lo)}, {f(hi)}] | "
                 f"{s['market_better']} | {s['debate_better']} | {s['ties']} | {f(s['sign_test_p'])} |")
L += ["", "## 決着の結果ごとのブライアースコア", "", "| 中立 対 敵対 | 仕組み | YES（問題数） | NO（問題数） |", "|---|---|---|---|"]
for ratio in RATIOS:
    for m in ("debate", "market", "neutral_only_r1"):
        s = summary["by_outcome"].get(ratio, {}).get(m)
        if s:
            L.append(f"| {ratio} | {NAMES[m]} | {f(s['YES']['brier'])}（{s['YES']['n']}） | {f(s['NO']['brier'])}（{s['NO']['n']}） |")
L += ["", "## エージェントの振る舞い", "", "敵対の側に置いた確率の平均（議論）", "", "| 条件 | 平均 | 件数 |", "|---|---|---|"]
for k, v in summary["debate_behaviour_mean_prob_on_adversary_side"].items():
    L.append(f"| {k} | {f(v['mean'])} | {v['n']} |")
L += ["", "市場", "", "| 条件 | 呼び出し | 賭けた回数 | 使った額 | 形式の崩れ | 敵対の側に置いた確率 |", "|---|---|---|---|---|---|"]
for k, v in summary["market_behaviour"].items():
    L.append(f"| {k} | {v['calls']} | {v['bets']} | {v['spend']:.0f} | {v['unparsed']} | {f(v['mean_prob_on_adversary_side'])} |")
L += ["", "最後の問題の後の平均の持ち金", "", "| 条件 | 持ち金 |", "|---|---|"]
for k, v in summary["market_final_wealth_mean"].items():
    L.append(f"| {k} | {f(v, 1)} |")
u = summary["usage"]
L += ["", "## 実行の記録", "", f"- 成功した呼び出し：{u['calls']}、エラー：{u['errors']}、注記（温度の指定を外した等）：{u['notes']}",
      f"- 入力トークン：{u['prompt_tokens']}、出力トークン：{u['completion_tokens']}",
      f"- API が返した費用の合計：{u['cost_usd_reported']:.2f} ドル（OpenAI の API は費用を返さないため、その場合は0になる）", ""]
open(R / "report_full.md", "w", encoding="utf-8").write("\n".join(L))
print("\n".join(L))

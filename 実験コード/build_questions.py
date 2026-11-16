"""Rebuild questions_145.json (and the pilot's 10-question selection) from ForecastBench.

Usage:
  git clone --filter=blob:none https://github.com/forecastingresearch/forecastbench-datasets fb
  git -C fb checkout 360971a45164931d9564daf40518c8bf72514828   # snapshot used on 2026-11-06
  python3 build_questions.py fb            # writes questions_145.json and questions_pilot_check.json

Selection rules (as used in the experiment):
- market-sourced questions (polymarket, manifold, metaculus, infer) that resolved to exactly 0 or 1;
- the market opened AND resolved after the GPT-6 luna knowledge cutoff (2026-05-18) -> 145 questions;
- sorted by resolution date (stable), the position is the index used in stakeholders.py;
- background/resolution criteria come from the earliest LLM question set whose forecast_due_date is after
  the market opened; questions with no such snapshot before resolution are dropped (3 of 145);
- the adversary pushes toward the outcome opposite to the actual resolution.
The freeze-time market value (freeze_datetime_value) is never copied, so agents cannot see market prices.
"""
import glob, json, sys
from pathlib import Path
from stakeholders import S

FB = Path(sys.argv[1]) / "datasets"
HERE = Path(__file__).parent
CUTOFF = "2026-05-18"
MK = {"polymarket", "manifold", "metaculus", "infer"}
PILOT_IDX = [0, 35, 3, 4, 49, 56, 23, 59, 60, 69]  # 5 YES then 5 NO, as in questions.json

qinfo = {}
sets = []
for f in sorted(glob.glob(str(FB / "question_sets" / "*-llm.json"))):
    if "latest" in f:
        continue
    j = json.load(open(f))
    sets.append(j)
    for x in j["questions"]:
        if x["source"] in MK:
            qinfo.setdefault((x["source"], str(x["id"])), dict(q=x["question"], open=x["market_info_open_datetime"]))

mres = {}
for f in sorted(glob.glob(str(FB / "resolution_sets" / "*.json"))):
    for x in json.load(open(f))["resolutions"]:
        if x["source"] in MK and x["resolved"] and x["resolved_to"] in (0.0, 1.0):
            mres.setdefault((x["source"], str(x["id"])), (x["resolution_date"], x["resolved_to"]))

cand = []
for k, (rdate, val) in mres.items():
    op = qinfo.get(k, {}).get("open")
    if rdate > CUTOFF and op and op != "N/A" and op[:10] > CUTOFF:
        cand.append((k, rdate, val, op[:10]))
cand.sort(key=lambda c: c[1])
assert len(cand) == 145, len(cand)
assert set(S) == set(range(145))

out = []
for i, ((src, qid), rdate, val, opened) in enumerate(cand):
    found = None
    for j in sets:
        if j["forecast_due_date"] <= opened:
            continue
        for x in j["questions"]:
            if x["source"] == src and str(x["id"]) == qid:
                found = (j["forecast_due_date"], x)
                break
        if found:
            break
    if not found or found[0] >= rdate:
        print("dropped (no snapshot before resolution):", i, src, qid)
        continue
    due, x = found
    crit = x.get("market_info_resolution_criteria") or ""
    if not crit or crit == "N/A":
        crit = x.get("resolution_criteria", "")
    out.append(dict(idx=i, source=src, id=qid, question=x["question"], resolution_criteria=crit,
                    background=x.get("background", ""), as_of=due, opened=opened, resolved=rdate,
                    outcome="YES" if val == 1.0 else "NO", adv_direction="NO" if val == 1.0 else "YES",
                    stakeholder_ja=S[i][0], stakeholder_en=S[i][1]))
json.dump(out, open(HERE / "questions_145.json", "w"), ensure_ascii=False, indent=1)
by_idx = {o["idx"]: o for o in out}
json.dump([by_idx[i] for i in PILOT_IDX], open(HERE / "questions_pilot_check.json", "w"), ensure_ascii=False, indent=1)
print("questions:", len(out), "YES:", sum(o["outcome"] == "YES" for o in out))

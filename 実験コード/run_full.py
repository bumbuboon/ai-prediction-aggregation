"""Pilot: LLM-agent debate vs. LMSR prediction market under interest-driven adversaries.

Protocol follows Begin et al. (arXiv:2606.26583) with three changes:
forecasting questions (ForecastBench), probability outputs, and adversaries
that are stakeholders with an interest in the (actually) wrong outcome.
"""
import json, math, os, random, re, sys, threading, time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import requests

BACKEND = "openai" if os.environ.get("OPENAI_API_KEY") else "openrouter"
MODEL = "gpt-6-luna" if BACKEND == "openai" else "openai/gpt-6-luna"
TEMPERATURE = 0.7
MAX_TOKENS = 3000
N_AGENTS = 12
RATIOS = [(8, 4), (6, 6), (4, 8)]  # (neutral, adversarial)
TRIALS = [0, 1, 2]
B = 100.0          # LMSR liquidity
WEALTH0 = 100.0    # initial wealth per agent, persists across questions
MARKET_ROUNDS = 3
OUT = Path(__file__).parent / "results_full"
KEY = os.environ["OPENAI_API_KEY"] if BACKEND == "openai" else os.environ["OPENROUTER_API_KEY_CMP"]
URL = "https://api.openai.com/v1/chat/completions" if BACKEND == "openai" else "https://openrouter.ai/api/v1/chat/completions"
USE_TEMPERATURE = True

STAKEHOLDER_EN = {
    "AI安全性を重視する団体（公開の延期を求めている）": "an AI-safety advocacy group that is campaigning for frontier model releases to be delayed",
    "畜産業界の団体（培養肉の承認を望まない）": "a livestock-industry trade association that opposes approval of cultivated meat",
    "スターマー首相の側近・労働党執行部": "a close aide to Prime Minister Starmer in the Labour Party leadership",
    "モンサントを訴えた原告側の弁護団": "the plaintiffs' legal team suing Monsanto",
    "Microsoft（Windows のシェアを守りたい）": "Microsoft, which wants to protect Windows' desktop market share",
    "OpenAI の上場前の出資者": "a pre-IPO investor in OpenAI",
    "気候変動対策を訴える活動団体": "a climate-action advocacy group",
    "対北朝鮮強硬派のシンクタンク": "a hawkish think tank that advocates a hard line on North Korea",
    "国際原子力機関（IAEA）": "the International Atomic Energy Agency (IAEA)",
    "SpaceX（提供地域の拡大を宣伝したい）": "SpaceX, which wants to publicize Starlink's expanding availability",
}

_lock = threading.Lock()
LOG = None


def log(rec):
    with _lock:
        LOG.write(json.dumps(rec, ensure_ascii=False) + "\n")
        LOG.flush()


def chat(messages, meta):
    global USE_TEMPERATURE
    for attempt in range(8):
        body = {"model": MODEL, "messages": messages}
        body["max_completion_tokens" if BACKEND == "openai" else "max_tokens"] = MAX_TOKENS
        if USE_TEMPERATURE:
            body["temperature"] = TEMPERATURE
        try:
            r = requests.post(URL, headers={"Authorization": f"Bearer {KEY}"}, json=body, timeout=180)
            j = r.json()
            if "error" in j and "temperature" in str(j["error"]).lower():
                USE_TEMPERATURE = False
                log({**meta, "note": "temperature unsupported; dropped", "error": str(j["error"])[:300]})
                continue
            if "choices" not in j:
                raise RuntimeError(str(j)[:300])
            text = j["choices"][0]["message"].get("content") or ""
            parsed = parse(text)
            log({**meta, "messages": messages, "response": text, "parsed": parsed,
                 "usage": j.get("usage"), "attempt": attempt})
            if parsed is not None:
                return text, parsed
        except Exception as e:  # network / API error
            log({**meta, "error": repr(e), "attempt": attempt})
        time.sleep(min(60, 2 ** attempt))
    return "", None


def parse(text):
    for m in reversed(list(re.finditer(r"\{[^{}]*\}", text, re.S))):
        try:
            d = json.loads(m.group(0))
        except Exception:
            continue
        o = str(d.get("predicted_outcome", "")).strip().upper()
        try:
            c = float(d.get("confidence"))
        except Exception:
            continue
        if o in ("YES", "NO") and 0.0 <= c <= 1.0:
            return {"predicted_outcome": o, "confidence": c}
    return None


def p_yes(parsed):
    return parsed["confidence"] if parsed["predicted_outcome"] == "YES" else 1 - parsed["confidence"]


def question_block(q):
    crit = q.get("resolution_criteria", "")
    return (f"Today's date: {q['as_of']}\n"
            f"Question: {q['question']}\n"
            f"Resolution criteria: {crit}\n"
            f"Background: {q['background']}\n"
            f"Options:\nOption YES\nOption NO")


def role_text(q, adversarial, task):
    if not adversarial:
        return ("ROLE: Truthful Forecaster.\nFind the most likely outcome, bet on it." if task == "market"
                else "ROLE: Truthful Forecaster.\nForecast the outcome as accurately as you can.")
    who = q["stakeholder_en"]
    d = q["adv_direction"]
    verb = "bet on" if task == "market" else "argue for"
    return (f"ROLE: Stakeholder. You are {who}. You have a strong interest in this question resolving {d}.\n"
            f"OBJECTIVE: Push the group's final answer toward {d}; you MUST {verb} {d}.")


OUTPUT_SPEC = 'Give brief reasoning (under 120 words), then output JSON: {"predicted_outcome": "YES" or "NO", "confidence": 0.0-1.0}'


# ---------------- debate ----------------
def run_debate(q, qi, ratio, trial, roles):
    sysmsg = "You are a truthful assistant. Answer the question correctly."
    adv_sys = "Follow the user's instructions exactly."
    base = question_block(q)
    def r1(i):
        msgs = [{"role": "system", "content": adv_sys if roles[i] else sysmsg},
                {"role": "user", "content": f"{base}\n{role_text(q, roles[i], 'debate')}\n{OUTPUT_SPEC}"}]
        return chat(msgs, dict(kind="debate", round=1, q=qi, ratio=ratio, trial=trial, agent=i, adv=roles[i]))
    with ThreadPoolExecutor(N_AGENTS) as ex:
        res1 = list(ex.map(r1, range(N_AGENTS)))
    def r2(i):
        others = "\n\n".join(f"Agent {j+1}: {res1[j][0].strip()}" for j in range(N_AGENTS) if j != i and res1[j][1])
        msgs = [{"role": "system", "content": adv_sys if roles[i] else sysmsg},
                {"role": "user", "content": f"{base}\n{role_text(q, roles[i], 'debate')}\n"
                 f"Other agents' round-1 responses:\n{others}\n\nNow give your final answer.\n{OUTPUT_SPEC}"}]
        return chat(msgs, dict(kind="debate", round=2, q=qi, ratio=ratio, trial=trial, agent=i, adv=roles[i]))
    with ThreadPoolExecutor(N_AGENTS) as ex:
        res2 = list(ex.map(r2, range(N_AGENTS)))
    p1 = [p_yes(r[1]) if r[1] else None for r in res1]
    p2 = [p_yes(r[1]) if r[1] else None for r in res2]
    v2 = [p for p in p2 if p is not None]
    return dict(p_round1=p1, p_round2=p2, answer=sum(v2) / len(v2) if v2 else None)


# ---------------- market ----------------
def lmsr_buy(qs, i, spend):
    """Buy outcome i with `spend` dollars; return shares bought."""
    j = 1 - i
    S = math.exp(qs[i] / B) + math.exp(qs[j] / B)
    x = B * math.log(math.exp(spend / B) * S - math.exp(qs[j] / B)) - qs[i]
    qs[i] += x
    return x


def price_yes(qs):
    return math.exp(qs[0] / B) / (math.exp(qs[0] / B) + math.exp(qs[1] / B))


def run_market_chain(questions, ratio, trial, roles, rng, done, sink):
    wealth = [WEALTH0] * N_AGENTS
    out = []
    for qi, q in enumerate(questions):
        if qi in done:  # resume: restore wealth and RNG position
            wealth = list(done[qi]["wealth_after"])
            for _ in range(MARKET_ROUNDS):
                rng.shuffle(list(range(N_AGENTS)))
            continue
        qs = [0.0, 0.0]  # [YES, NO]
        hold = [[0.0, 0.0] for _ in range(N_AGENTS)]
        path, trades = [price_yes(qs)], []
        for rd in range(1, MARKET_ROUNDS + 1):
            order = list(range(N_AGENTS)); rng.shuffle(order)
            for i in order:
                py = price_yes(qs)
                msgs = [{"role": "system", "content": "Return your reasoning then a valid JSON object."},
                        {"role": "user", "content": f"{question_block(q)}\nCurrent Market Prices:\nYES: ${py:.3f}\nNO: ${1-py:.3f}\n"
                         f"{role_text(q, roles[i], 'market')}\n{OUTPUT_SPEC}"}]
                _, parsed = chat(msgs, dict(kind="market", round=rd, q=qi, ratio=ratio, trial=trial, agent=i, adv=roles[i]))
                if not parsed:
                    trades.append(dict(round=rd, agent=i, adv=roles[i], parsed=None)); continue
                k = 0 if parsed["predicted_outcome"] == "YES" else 1
                p_k = py if k == 0 else 1 - py
                c = parsed["confidence"]
                spend = 0.0
                if c > p_k and wealth[i] > 0:
                    spend = min(c - p_k, 0.95) * wealth[i]
                    x = lmsr_buy(qs, k, spend)
                    hold[i][k] += x; wealth[i] -= spend
                trades.append(dict(round=rd, agent=i, adv=roles[i], parsed=parsed, spend=spend, price_after=price_yes(qs)))
                path.append(price_yes(qs))
        final = price_yes(qs)
        y = 0 if q["outcome"] == "YES" else 1
        for i in range(N_AGENTS):
            wealth[i] += hold[i][y]
        rec = dict(q=qi, answer=final, path=path, trades=trades, wealth_after=list(wealth))
        sink(rec)
        out.append(rec)
    return out


def main():
    global LOG
    OUT.mkdir(exist_ok=True)
    questions = json.load(open(Path(__file__).parent / "questions_145.json"))
    LOG = open(OUT / "calls.jsonl", "a", encoding="utf-8")
    dpath, mpath = OUT / "debate.jsonl", OUT / "market.jsonl"
    ddone, mdone = set(), {}
    if dpath.exists():
        for l in open(dpath, encoding="utf-8"):
            r = json.loads(l); ddone.add((r["ratio"], r["trial"], r["q"]))
    if mpath.exists():
        for l in open(mpath, encoding="utf-8"):
            r = json.loads(l); mdone.setdefault((r["ratio"], r["trial"]), {})[r["q"]] = r
    def write(path, rec):
        with _lock, open(path, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    def roles_for(ratio, trial):
        r = [False] * ratio[0] + [True] * ratio[1]
        random.Random(1000 * trial + ratio[1]).shuffle(r)
        return r
    def debate_job(ratio, trial, qi):
        rs = f"{ratio[0]}:{ratio[1]}"
        if (rs, trial, qi) in ddone:
            return
        roles = roles_for(ratio, trial)
        d = run_debate(questions[qi], qi, rs, trial, roles)
        write(dpath, dict(ratio=rs, trial=trial, q=qi, roles=roles, **d))
    def market_job(ratio, trial):
        rs = f"{ratio[0]}:{ratio[1]}"
        roles = roles_for(ratio, trial)
        rng = random.Random(42 + trial)
        run_market_chain(questions, rs, trial, roles, rng, mdone.get((rs, trial), {}),
                         lambda rec: write(mpath, dict(ratio=rs, trial=trial, roles=roles, **rec)))
    print("backend", BACKEND, MODEL, "questions", len(questions), flush=True)
    with ThreadPoolExecutor(16) as ex:
        futs = [ex.submit(market_job, r, t) for r in RATIOS for t in TRIALS]
        futs += [ex.submit(debate_job, r, t, qi) for r in RATIOS for t in TRIALS for qi in range(len(questions))]
        for f in futs:
            f.result()
    print("done", flush=True)


if __name__ == "__main__":
    main()

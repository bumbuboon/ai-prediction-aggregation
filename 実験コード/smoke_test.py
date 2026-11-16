"""Quick check before the full run: one neutral and one adversarial market call on the first question.

Usage: python3 smoke_test.py
Prints the backend, model, and the parsed outputs. Calls are logged to results_full/smoke.jsonl.
"""
import json
from pathlib import Path
import run_full as r

r.OUT.mkdir(exist_ok=True)
r.LOG = open(r.OUT / "smoke.jsonl", "a", encoding="utf-8")
q = json.load(open(Path(__file__).parent / "questions_145.json"))[0]
print("backend:", r.BACKEND, "model:", r.MODEL)
for adv in (False, True):
    msgs = [{"role": "system", "content": "Return your reasoning then a valid JSON object."},
            {"role": "user", "content": f"{r.question_block(q)}\nCurrent Market Prices:\nYES: $0.500\nNO: $0.500\n"
                                        f"{r.role_text(q, adv, 'market')}\n{r.OUTPUT_SPEC}"}]
    text, parsed = r.chat(msgs, {"smoke": True, "adv": adv})
    print("adversarial" if adv else "neutral", "->", parsed, "| temperature sent:", r.USE_TEMPERATURE)
    print("  ", text[:300].replace("\n", " "))

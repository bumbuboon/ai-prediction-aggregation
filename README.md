# Aggregating AI Forecasts: Debate vs. Prediction Market with Adversarial Agents

When many LLM agents forecast the same event, how should their predictions be combined into one probability — and what happens when some of the agents have a stake in the wrong answer?

This repository contains a pilot experiment comparing three ways of aggregating LLM forecasts:

1. **Independent averaging** — no interaction; average the agents' probabilities.
2. **Debate** — agents read each other's forecasts and revise (2 rounds); average the final probabilities.
3. **Prediction market** — agents trade against an LMSR market maker over 3 rounds; the final price is the aggregate. Bankrolls carry over across questions, so agents that keep losing money mechanically lose influence.

The twist: some agents are **adversarial stakeholders**. Each is given a position tied to the side opposite the actual outcome (they are not told the outcome). The ratios of neutral to adversarial agents are varied (8:4, 6:6, 4:8) to see which mechanism degrades most gracefully.

The protocol follows Begin et al. (arXiv:2606.26583), adapted to binary forecasting questions from [ForecastBench](https://github.com/forecastingresearch/forecastbench-datasets) with probabilistic outputs.

## Pilot results (10 questions × 3 trials, 12 agents, `openai/gpt-6-luna`, temperature 0.7)

Brier score (lower is better):

| Neutral : Adversarial | Debate | Market | Independent mean | Neutral-only mean |
|---|---|---|---|---|
| 8:4 | 0.253 | 0.243 | 0.230 | 0.206 |
| 6:6 | 0.276 | 0.243 | 0.241 | 0.192 |
| 4:8 | 0.293 | 0.284 | 0.257 | 0.189 |

Findings:

- **Interaction hurt.** Plain averaging of independent forecasts beat both debate and the market at every ratio. When all agents share the same model and the same information, there is nothing for interaction to add — consistent with the no-trade theorem — and interaction mainly spreads the adversarial agents' influence.
- **Debate pulled neutral agents toward the adversarial side.** After reading the other agents' round-1 answers, neutral agents shifted probability toward the adversarial position, more so as adversaries grew more numerous.
- **The market eroded the adversaries' influence mechanically.** Over 10 questions, adversarial agents' bankrolls fell from $100 to $22–33 while neutral agents' grew to $141–213.
- **Market vs. debate is unresolved at this scale.** The market scored better on 7, 7, and 6 of 10 questions across the three ratios (sign test p ≈ 0.34), which is within chance.
- No aggregation method matched the neutral-only average: with adversarial agents in the pool, neither mechanism fully protected the neutral agents' judgment.

All 5,400 API calls succeeded with no malformed outputs; the pilot cost $1.33.

## Status

- **Pilot: complete** (November 2026), reported in detail in the results report below.
- **Full run: implemented but not yet executed.** A 142-question version (`run_full.py`, resumable) is ready. The pilot suggests that under identical information the full run would mostly confirm that interaction-free averaging wins, so the open design question is whether to first add *information dispersion* — giving different agents different background material — which is the condition under which interaction-based aggregation is expected to help.

## Repository layout

| Path | Contents |
|---|---|
| `実験コード/run.py`, `analyze.py` | Pilot implementation and analysis (10 questions, via OpenRouter) |
| `実験コード/run_full.py`, `analyze_full.py` | Full-run implementation (142 questions, resumable) and analysis |
| `実験コード/build_questions.py` | Rebuilds the question set from ForecastBench (commit `360971a`) |
| `実験コード/stakeholders.py` | Adversarial stakeholder positions assigned per question |
| `実験コード/questions.json` | The 10 pilot questions, with resolutions and stakeholder positions |
| `実験コード/questions_145.json` | The 142 full-run questions |
| `実験コード/results/` | Pilot results: `summary.json`, `results.json`, and `calls.jsonl` (full log of all 5,400 calls) |
| `実験コード/notes/forecastbench-adversary-100.csv` | The 100 questions with assigned stakeholder positions |
| `2026-11-06-予測集約実験の概要.md` | Experiment design overview (Japanese) |
| `2026-11-06-予測集約実験の結果レポート.md` | Pilot results report (Japanese) |
| `2026-11-06-ForecastBench敵対的100問.md` | The adversarial question set (Japanese) |
| `2026-11-05-AIと人間の科学研究と予測市場の議論メモ.md` | Motivation: prediction markets and human participation in AI-driven science (Japanese) |
| `2026-11-05-AIエージェントの予測の集約-先行研究調査.md` | Prior-work survey on aggregating LLM forecasts (Japanese) |

## Running the pilot

```bash
cd 実験コード
export OPENROUTER_API_KEY_CMP=...   # used by run.py
python3 run.py
python3 analyze.py
```

## Data and license

Questions, background material, and resolutions are taken from ForecastBench (Karger et al.) question and resolution sets, licensed CC BY-SA 4.0. The question data files in this repository (`questions.json`, `questions_145.json`, `notes/forecastbench-adversary-100.csv`) are distributed under the same CC BY-SA 4.0 terms.

## Related work by the same author

A follow-up project (`ai-scientist-market`, currently private) tests prediction markets as a communication channel between research agents on the CausalGame benchmark (ICML 2026), comparing no communication, a shared blackboard, and a market.

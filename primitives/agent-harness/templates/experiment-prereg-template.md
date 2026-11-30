<!--
EXPERIMENT PRE-REGISTRATION & KILL-BAR CARD
===========================================
Copy this file before running any non-trivial experiment, benchmark comparison,
or evaluation that could flip a default or change the roadmap.

The failure this prevents: running first and deciding afterwards what counts as
"good enough." Humans and agents are both extraordinarily good at finding a
slice where a favourite idea looks promising after the numbers come back.

Two distinct run types — declare WHICH ONE you are running before you start:
  - PROBE (small sample / cheap check):
      A small probe REDIRECTS; it NEVER KILLS an idea outright, and it can only
      rule out what it actually tested. An underpowered negative is one of the
      most common false findings in agent-driven research.
  - KILL-BAR EVALUATION (decision gate):
      Freezes the dataset, metric, and minimum lift in advance. If the result
      misses the bar, the default does not flip.
-->

# Experiment Pre-Registration — {{H-001: Short Title}}

**Date frozen:** {{YYYY-MM-DD}}
**Author:** {{name / agent}}
**Run class:** `{{PROBE (redirects only) | KILL-BAR EVALUATION (decision gate)}}`
**Linked question / backlog item:** {{link}}

---

## 1. The premise (challenge this first)

- **Hypothesis:** {{if we change X, we expect Y to move by at least Z because of mechanism M}}
- **Prior art / dead-ends checked:** {{what you searched in the verdict ledger and dead-ends register before proposing this}}
- **Does this test actually exercise the mechanism?** {{verify the implementation path really uses the signal under test — an experiment that forgets to wire the new signal measures nothing}}

## 2. The unit of "better"

_Each research question needs its own unit of "better." A single generic leaderboard score hides whether the specific capability improved._

- **Primary metric:** {{exact definition, formula or script path, and direction of improvement}}
- **Coverage & safety guardrails:** {{must-hold constraints — e.g. 0 unhandled errors, latency ceiling, token budget ceiling, no regression on holdout set}}
- **Dataset & split:** {{exact dataset name, version/hash, sample size `n`, and whether questions are frozen/hashed before the run}}

## 3. Decision rule (frozen before running)

| Outcome | Condition (pre-registered) | Committed action |
|---|---|---|
| **Pass / Adopt** | {{primary metric >= threshold AND all guardrails pass AND decisive number re-run matches}} | {{exact plan/default change}} |
| **Redirect** | {{e.g. mechanism works on slice A, fails coverage on slice B, or probe reveals missing prerequisite}} | {{exact next diagnostic or fix}} |
| **Kill / Hold** | {{primary metric < kill bar on full powered run}} | {{keep default unchanged; log in verdict ledger and dead-ends register}} |

- **Smallest effect worth acting on:** {{e.g. +3.0 percentage points on n >= 100 — state why smaller lifts aren't worth the complexity}}
- **Probe guardrail (if Run class = PROBE):** {{explicit statement of what this small probe CAN redirect and what it CANNOT kill}}

## 4. Cost & runtime pre-flight

_Apply `disciplines/cost-gate.md` whenever the run makes priced API calls._

- **Call-path count:** `{{units}} × {{calls/unit}} = {{total calls}}`
- **Measured anchor (or 3-unit canary):** {{prior measured cost/unit, or "3-unit canary required before full run"}}
- **Spend ceiling:** `${{0 or amount}}` · **Wall-clock cap:** `{{duration}}`

## 5. Verification & review protocol

- [ ] Decisive number re-run once independently before flipping any default
- [ ] Coverage reported alongside accuracy (`completed / total`, plus error breakdown)
- [ ] Review names the **single most damning issue first**
- [ ] Result written to `verdict-ledger.md` with belief delta, plan delta, and `Reopen if`
- [ ] Invalidation sweep run over active plan docs

---

Part of the [TLDR-G](https://tldr-g.ai) agent-harness starter kit. Apache-2.0.

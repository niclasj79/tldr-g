<!--
DEAD-ENDS & REFUTED HYPOTHESES REGISTER TEMPLATE
================================================
Copy this file to `docs/dead-ends.md`, replace the placeholders, and delete this
header comment.

Code is cheap to regenerate. Knowing what looked promising, failed under real
measurement, and WHY is expensive — and without a register, a fresh agent (or a
new teammate six months later) will happily re-propose the exact same idea.

Two rules make this register work:
  1. Record "Why it looked attractive" — that is the trap future sessions fall into.
  2. Record "Reopen if" — a dead end is only dead under the conditions that tested
     it. State what would genuinely change the premise so valid revisits happen
     and pointless retries do not.
-->

# Dead-Ends & Refuted Hypotheses Register

_Approaches we tested and retired, plus plausible diagnoses that failed reproduction. Check this file (via `disciplines/search-before-invent.md`) before proposing a workaround or reviving an old idea._

## Index

| ID | Date | Idea or diagnosis | Outcome | Reopen if |
|---|---|---|---|---|
| `DE-001` | {{YYYY-MM-DD}} | {{short name}} | `{{REFUTED / DEAD END / REDIRECTED}}` | {{specific premise change}} |

---

## Entries

### `DE-001` — {{Short name of the failed approach or refuted diagnosis}}

- **Date:** {{YYYY-MM-DD}}
- **Status:** `{{REFUTED (never happened) / DEAD END (tested and lost) / REDIRECTED (wrong mechanism tested)}}`
- **Why it looked attractive:** {{the plausible theory, symptom, or narrative that made someone propose this}}
- **What we actually checked:** {{reproduction step, fixture, sample size, or verdict ledger ID `V-XXX`}}
- **Measured reason it failed (or did not exist):** {{concrete observation — what actually happened when reproduced or measured}}
- **What NOT to do next time:** {{the specific wasted move this entry prevents}}
- **Reopen if:** {{the exact change in substrate, data, or requirements that would invalidate this negative result — write "Never (mathematically impossible)" only if genuinely proved}}

---

<!--
WORKED EXAMPLE (illustrative — delete before using)

### `DE-000` — "Negation bug" diagnosed from two audit snippets (example)

- **Date:** 2026-07-28
- **Status:** `REFUTED`
- **Why it looked attractive:** Two audit examples read side-by-side looked like a classic negation-handling failure in the parser, and a quick regex patch seemed obvious.
- **What we actually checked:** Reproduced both examples end-to-end against the original source passages before writing any fix.
- **Measured reason it failed:** One example contained no negation in the source text at all; the other handled the negation correctly and failed downstream for an unrelated reason.
- **What NOT to do next time:** Do not patch a suspected parser bug from summary snippets; reproduce both inputs against verbatim source text first.
- **Reopen if:** A fresh end-to-end reproduction shows a verified negation dropped on verbatim input.
-->

---

Part of the [TLDR-G](https://tldr-g.ai) agent-harness starter kit. Apache-2.0.

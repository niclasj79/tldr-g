# Detector to actuator

**Fires when:** you add a scheduled check, a lint rule, a status brief, a review checkpoint, or a human-caught error to your workflow — or whenever the same warning appears twice with nobody changing anything.

**Does not fire for:** one-off diagnostic scripts you run by hand to debug a single incident and throw away afterwards.

---

## The incident

Two separate failures taught the same lesson from opposite ends.

First, roughly thirteen consecutive daily briefs flagged the exact same set of stale files. Nobody owned the flags, nothing routed them to a backlog, and every morning everyone scrolled past them. **A detector whose output nobody consumes is not harmless — it trains the reader to ignore the entire surface it fires on.**

Second, an automated run planned ten to twelve advisor review checkpoints and left them to agent judgment. It made **one**. In the same run, twenty-five subagents had the advisor available and called it **zero** times. A check left to judgment does not happen, especially when the run feels like it is going well.

## Four standing rules

### 1. One canon per question (render, don't store)

Every number, metric definition, status, and standing decision has **one** canonical home. Every other document cites or renders it; it never copies it.

We learned this after finding three incompatible definitions of the same core metric live across our own docs at the same time. Copying a number feels harmless when you write it and expensive six weeks later when the canonical value changes and three copies stay behind.

### 2. Flag once, then fix or file; repeat flags are a routing bug

Every recurring check — linter, daily brief, audit, or review — follows one path:

1. **First detection:** fix it if the repair is mechanical and safe. Otherwise file it **once** onto a surface with a named owner (a work item, a decision queue, or a review agenda).
2. **Repeat detection of an already-filed item:** silence or escalate — never re-print the same warning passively. A flag that fires three times with no state change is a defect in the **detector's routing**, not just in the flagged file.
3. **False positives are repair work, not noise.** If a check is waved off twice with the same excuse, sharpen the check or delete it. Alarm fatigue is how real signals die.

### 3. Make critical checks numbered, gating steps — and calibrate the review

Optional review steps get skipped under deadline pressure. Put them in the contract as numbered steps with a verifiable count at the end of the run, and enforce three review habits on any verdict that would change a default or ship a claim:

- **Re-run the decisive number** before acting on it. A single lucky or contaminated run is not a verdict.
- **Name the single most damning issue first.** Reviews that bury a fatal flaw inside a long list of minor nits produce false confidence.
- **Never anchor on the most lenient reviewer.** If two independent reviews disagree, the stricter finding owns the floor until disproved.
- **An unread source is "unread", never "not found" or "contradicted".** A search snippet is a lead, not a finding. Do not record a verdict on material nobody read in full.

### 4. Verdict-invalidation sweep

When an experiment, audit, or test lands a verdict — positive **or** negative — sweep the active plan and status docs before closing the session.

A negative verdict invalidates backlog rationales and demo claims that assumed the mechanism worked. A verdict of *either* sign makes every `"in flight"` or `"pending"` status line stale. We once left a resolved experiment marked `"in flight"` in a live plan doc for days after the verdict ledger had already recorded the outcome; the sweep is cheap at verdict time and expensive when discovered later.

### 5. Spend every human catch once, then encode it

Human judgment is the scarcest input in an agentic workflow. When a person catches a class of error the system missed — a claim without a measurement, a stale doc steering work, a plausible-but-wrong output on a green test suite — the response is not only the local fix.

Encode a standing check **the same day**, at the exact surface where it will fire next time (a section in the task contract, a linter check, a test fixture, or a numbered step). Spending a human catch twice on the same failure class means the harness did not learn.

---

Part of the [TLDR-G](https://tldr-g.ai) agent-harness starter kit. Apache-2.0.

# Primitives

Small pieces of method extracted from building TLDR-G, published because they are useful on their own. No dependency on the engine, on each other, or on anything you would have to install.

Take a file, take a rule, take the whole directory. Apache-2.0.

| Bundle | What it is | License | Size |
|---|---|---|---|
| [`content-addressing/`](content-addressing/) | Hash the content, not the checkout. And hash identifiers that survive an algorithm migration. | Apache-2.0 | ~170 lines, zero deps |
| [`open-core-boundary/`](open-core-boundary/) | Prove that everything your published repo imports is actually in your published repo. | Apache-2.0 | ~230 lines, stdlib only |
| [`agent-harness/`](agent-harness/) | Research Factory starter kit: task contract, verdict/dead-ends/pre-reg templates, render-not-journal scaffold, five reactive disciplines, plus `work_items.py` and `doc_budget_check.py`. | Apache-2.0 | docs + 2 stdlib tools |
| [`swarm-factory/`](swarm-factory/) | Multi-model Swarm Factory starter kit: Markdown work graph, atomic claims, cross-family review, scope/holdout gate, external Release Check interop, routing scorecard, and offline replay demo. | Apache-2.0 | stdlib only + replay HTML |
| [`verification-baseline/`](verification-baseline/) | Local-only engineering verification gap scanner: measures churn/test/AST/instruction exposure plus 12 vendor-neutral verification controls, exports a private HTML gap report and a closed-allowlist SHA-256 receipt with zero filenames or source code. | Apache-2.0 | single-file stdlib CLI |

### Modular composable system

Three pieces work standalone or chain end-to-end with zero engine dependency (all Apache-2.0), plus a local baseline scanner to measure your gap before and after:

0. **Verification Baseline** ([`verification-baseline/`](verification-baseline/), Apache-2.0) — run locally on any repository (zero uploads, zero network) to see your verification exposure and 12-control coverage before you change a line.
1. **Research Factory** ([`agent-harness/`](agent-harness/), Apache-2.0) — challenge premises, lock kill-bars, record verdicts that change a plan.
2. **Swarm Factory** ([`swarm-factory/`](swarm-factory/), Apache-2.0) — turn plan changes into disjoint Markdown work items, build in isolated worktrees, enforce scope/holdouts and cross-family peer review.
3. **Release Check** ([`niclasj79/release-check`](https://github.com/niclasj79/release-check), Apache-2.0) — run deterministic rules over Git, ADRs, SARIF, JUnit, and manifests to produce a `GO / HOLD / NO_GO` verdict and offline-verifiable signed receipt.

Each carries the specific incident that produced it. That is deliberate: a rule with a story attached gets followed, and a rule that reads as generic best practice gets skimmed.

- The content hasher exists because a pinned fixture failed 6 times on one machine and 0 times on a fresh clone of the same commit.
- The boundary scanner exists because a developer's clean clone of our published repo failed its own test suite on the first `pytest`.
- The cost gate exists because an "$8–12" estimate hit ~$60 on a 20-instance slice, and was aborted before reaching the ~$900 the full run was heading for.
- The operator-surface section of the task contract exists because we shipped a feature that was fully tested, fully merged, and completely unreachable for six days.
- The detector-to-actuator discipline exists because ~13 consecutive daily briefs flagged the same stale files with no consumer, and an automated run that planned 10–12 optional advisor checks made 1 (with 25 subagents calling it 0 times).

## Running the tests

```bash
pytest primitives/
```

130 tests across all five bundles. Each is named for the failure it prevents rather than the function it calls.

## Why these and not others

The criteria were: **self-contained** (few or no imports), **useful outside this project**, **no engine internals**, and **small enough to read in one sitting**. Plenty of good code failed the third test — the parts of the engine that make it interesting are exactly the parts that are not general, and shipping them as "primitives" would be neither honest nor useful.

More drops will follow. If one of these is useful, or wrong, we would like to know: **`niclas@tldr-g.ai`**.

---

Part of the [TLDR-G](https://tldr-g.ai) open boundary — see the [repo README](../README.md) for the contracts and the offline verification surface.

# TLDR-G — Contracts & Verification

TLDR-G is a local-first **knowledge rendering engine**: it turns your source material into a graph and **renders** query-specific, source-grounded context at the right level of detail under a token budget — instead of retrieving chunks and stuffing them into a prompt. Not a RAG wrapper, not a hosted memory SaaS. Think of a real-time 3D game engine's discipline — level-of-detail, culling, a fixed frame budget — applied to **language instead of graphics**.

**This repository is the open boundary of TLDR-G** — its integration contracts and its offline verification surface. It lets you (a) build against a stable boundary and (b) independently verify any artifact the engine produces, without trusting a server. **The engine itself is a free local app — download it below.**

> **A note on names:** the product is **TLDR-G**. The Python package you import is `tp_vrg` and the verify CLI is `tp-vrg-verify` — these keep the engine's internal names on purpose, so an integration written against this repo runs unchanged against the real engine.

![TLDR-G launch architecture](docs/diagrams/launch-architecture-tiny.png)

## Get the engine (free)

The engine runs **entirely on your machine** — no cloud, no API key in the raw configuration:

- the **Cockpit desktop app** — ingest your own sources, query them, and watch the engine show its reasoning (the context it rendered, the intent it inferred, the tokens it saved); and
- **`tldr-g-mcp`** — an MCP server any agent client (Claude Desktop, Cursor, …) can call as a tool.

**Every answer comes with a signed receipt** (new in v0.3.1). It records which documents and passages the answer rests on, by name, id and hash, and carries no passage text. Anyone can check it offline with [`verify.html`](verify.html), with or without TLDR-G installed.

**Two kinds of configuration.** The **raw configuration** is the deterministic floor: three small local models, no generative model, and nothing leaves your machine; you, or your agent, read the rendered evidence. The **production configurations** add a language model that writes answers or reads your documents at ingest, either hosted (no local LLM needed) or local (nothing leaves your machine). Every tier per model slot, and what it needs: [docs/CONFIGURATIONS.md](docs/CONFIGURATIONS.md).

**Requirements, raw configuration (v0.3.3):** Windows 10/11 (64-bit). An **NVIDIA GPU with ≥4 GB VRAM is strongly recommended** (GTX 1060 6 GB or better) — it runs on CPU-only, but ingest and query are substantially slower there. **16 GB RAM recommended.** Budget **~12 GB of free disk**: the installer is **1.9 GB**, it unpacks to about **5 GB**, and **~4.6 GB (4.24 GiB) of models download once on first launch** (internet needed that first time). *macOS and Linux are fast-follow.*

**No internet on the target machine?** Download the **offline model pack** from Releases instead — a separate, checksummed artifact carrying exactly the model weights the engine pins, so an air-gapped or regulated machine can install without ever reaching a third party. Two sizes: **1.25 GiB** if the machine only queries an existing graph, **4.24 GiB** if it also ingests documents. It ships its own standalone verifier.

**Download:** the **Releases** page of this repo, or **[tldr-g.ai](https://tldr-g.ai)**.
**It's free.** Today the full local engine is **free to download and run** — that's the real, current offering, not a teaser. *(There's no metered cloud and no paywall on the local app; if a tiered model arrives later, a free local tier stays, and early installs keep working.)*

## Ingest your own docs

Drop files, or a whole folder, onto the Cockpit's Ingest Files panel — subfolders are walked automatically, and a click on **Select folder…** does the same through your OS file picker.

Supported types today: `.txt` `.md` `.markdown` `.text` `.pdf` `.docx`. Code files aren't supported yet.

An **NVIDIA GPU is strongly recommended** for ingest — CPU-only works, but it's much slower. Folder watching (auto-ingest anything dropped in a watched inbox folder) is not available in the packaged app yet.

More detail, including what's still unsupported: [docs/FAQ.md](docs/FAQ.md).

## Explore the [visual demo](https://tldr-g.ai/visual-demo/)

Four interactive studies run in your browser.

- [World Mythology Atlas](https://tldr-g.ai/visual-demo/world-mythology/) maps 300 articles and 5,753 topic connections in a graph snapshot.
- [Powers of Ten](https://tldr-g.ai/visual-demo/powers-of-ten/) follows a question from groups of documents down to individual passages.
- [Resolution Inside the Horizon](https://tldr-g.ai/visual-demo/resolution-study/) lets you change the budget and read the complete context at each setting.
- [Sphere to Graph Board](https://tldr-g.ai/visual-demo/sphere-to-board/) keeps a passage in view as you switch between two views of the graph.

The atlas uses public articles. The other studies use fictional examples. All four run without a live engine and present no benchmark results.

## What's in this repo

- **Boundary contracts** — `docs/contracts/` (the artifact + render-trace formats) and `src/tp_vrg/adapters/` (the interface a host integrates against). The two exportable boundary objects: the `PortableArtifact` (a rung-level subgraph export, GDPR Art-20 shaped) and the render trace (the answer + citations — "memory you can audit").
- **[Contract conformance kit](docs/conformance/)** — the JSON Schemas for the envelope, the render trace and the `PortableArtifact` ([`docs/contracts/schemas/`](docs/contracts/schemas/), Draft 2020-12), and a runner that checks an envelope's *shape* against them, with valid and deliberately broken fixtures. Standard library only (it uses `jsonschema` when installed): `python docs/conformance/conformance.py`. The shape is checked here; the signature is checked by `tp-vrg-verify`.
- **Offline attestation / verify** — `src/tp_vrg/attestation.py` + the `tp-vrg-verify` CLI: Ed25519 detached signatures over those artifacts (same family as Sigstore / Certificate Transparency / eIDAS 2.0 qualified seals — **not** a blockchain, no token, no ledger). Anyone holding an exported artifact runs `tp-vrg-verify <file>` and checks tamper-evidence offline.
- **[`verify.html`](verify.html) — verify with nothing installed.** One self-contained file: open it in any browser, drop in a receipt, get a verdict. No Python, no install, no network — it works offline from a `file://` URL, because there is no server to talk to. This is the one to hand to a lawyer, an auditor, or a procurement reviewer; the CLI is for people who already have a terminal open.
- **[Agent quickstart](docs/MCP-QUICKSTART.md)** — wire `tldr-g-mcp` into Claude Desktop, Cursor, or your own client in about five minutes, and have your agent hand back a signed receipt anyone can check.
- **Provenance audit** — `tools/provenance_audit.py`: a stdlib-only tool that checks every cited snippet in a render trace actually exists in the source — the "no hallucinated citations" proof.
- **[Visual demo](docs/visual-demo/)** — four browser studies and their [shared assets](docs/assets/).
- **[`primitives/`](primitives/) — the method drop.** Small self-contained pieces extracted from building the engine, useful on their own: content-addressing hygiene (hash the content, not the checkout), the AST scanner that proves an open-core boundary holds, and the Research Factory agent-harness starter kit (task contracts, verdict/dead-ends/pre-registration templates, render-not-journal scaffold, five reactive disciplines, a markdown-native work-items CLI, and a context-budget/doc-consistency linter). Zero dependencies, each carrying the incident that produced it.

## Why provenance + attestation are front-and-centre

Most AI fails the question *"where exactly did this come from, and can you prove it didn't change?"* For a lot of people that's a nuisance. For **regulated and public-sector organisations — law, healthcare, finance, government — it's the whole ballgame:** they can't put a black-box cloud model between themselves and a decision they have to defend, and they can't let sensitive data leave their jurisdiction. TLDR-G is built so the answer to that question is **yes, here's the receipt, verify it yourself, and nothing left your machine.** That's why verifiable provenance + local sovereignty are the spine of the product, not a feature bolted on — and it's who the eventual commercial offering will serve first.

**We're looking for design partners.** If you're in one of those domains (or building agents that need auditable memory) and want to shape what this becomes, we'd love to talk: **`niclas@tldr-g.ai`**. No commercial product to sell you today — an engine to build with, and a conversation about where it should go.

## Your data: one mechanism for anti-silo *and* privacy

TLDR-G crosses boundaries for a living. The same primitive **moves and merges knowledge between documents in your graph, between a team's silos, and — as it federates — between whole organizations.** It crosses every one of those boundaries the same way: by sharing a **signed attestation — a claim plus a content hash — never the source text.** "Break the silo, keep the secret" is not a balance we strike; it is a single mechanism. **Anti-silo at every scale, content-free by construction** — and because the boundary-crossing object is structurally incapable of carrying the data it attests to, the privacy property is a fact about the wire format, not a promise about our behaviour.

So your data stays yours without you giving anything up:

- **Local-first by default.** Ingestion runs on-device — local models only, no generative LLM in the default pipeline, no cloud calls — your knowledge graph is a single local file, and an air-gapped install sends nothing — ever.
- **Federation crosses organizational boundaries with attestations, not content** (a future capability — no federation runs today). A participant shares only the connections it chooses to attest; a data-less attestation cannot carry the data beneath it.

The one optional outbound we're building is **a contribution you choose, not a tax you pay**: an opt-in, content-free, aggregate signal about *how* the engine rendered, which improves the shared default packs everyone benefits from — never your documents or queries, never one user exposed to another, fully inspectable, and **off until its privacy guarantee is provable** (so today it sends nothing).

## Open by design

The boundary you build against is **open (Apache-2.0)** so your integration and your verification never depend on us staying in business. Beyond this repo, we're publishing more of the *method* — design notes, a few standalone primitives, and a starter-kit of the AI-augmented development harness this project runs on — as a generous bonus to anyone building in the space. **The first drop is live: [`primitives/`](primitives/)** (content-addressing hygiene · the open-core boundary scanner · the agent-harness starter kit). More to follow — watch the repo / [tldr-g.ai](https://tldr-g.ai). *(The production engine stays a closed, free binary — open contracts, not open-core. Principle, not recipe.)*

## Quickstart (no engine, no API key)

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate   •   macOS/Linux: source .venv/bin/activate
pip install -e .
python examples/quickstart.py
```

`examples/quickstart.py` signs a sample artifact, verifies it offline, then tampers one byte and shows verification fail — the whole trust story in ~20 lines.

**Or skip all of it:** open [`verify.html`](verify.html) in a browser and drop a receipt on it. Nothing to install, works offline.

## Versioning

This repo's version tracks the **contract surface** — the artifact formats, the verification behaviour, the adapter interface — **not** the engine binary's version (now v0.3.3). They change for different reasons, and this is the one your integration pins. Within a major version, an artifact that verifies today verifies tomorrow. Full rule + history: [CHANGELOG.md](CHANGELOG.md).

## Tests

```bash
pip install -e ".[dev]"
python -m pytest -q
```

## Status

v0.3.3 — available now. Download from the **Releases** tab above or **[tldr-g.ai](https://tldr-g.ai)**.

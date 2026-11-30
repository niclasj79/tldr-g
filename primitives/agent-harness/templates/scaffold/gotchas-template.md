<!--
GOTCHAS TEMPLATE (Not subject to pruning)
=========================================
Copy to `GOTCHAS.md` at your repo root. Delete this header comment.

Unlike `memory.md` (which is aggressively compressed to current state),
`GOTCHAS.md` holds operational knowledge that is expensive to rediscover:
platform quirks, silent failure modes, build traps, and subtle environment bugs.

What belongs here:
  - A trap that cost hours once and will bite a fresh session again.
  - The exact symptom, root cause, and standing workaround/fix.

What does NOT belong here:
  - Temporary TODOs (put those in your backlog or work-items batch).
  - General best-practice advice with no concrete incident behind it.
-->

# Gotchas

_Expensive operational traps. Not pruned on age — delete an entry only when the underlying cause is permanently gone._

## Entry template

### {{Short, searchable name of the trap}}

- **Date observed:** {{YYYY-MM-DD}}
- **Symptom:** {{what breaks or misleads — include the exact error string or silent behaviour}}
- **Root cause:** {{why it happens}}
- **Standing rule / fix:** {{the exact command, flag, or guard that prevents it}}
- **Encoded check (if any):** {{test, linter rule, or script that catches regressions}}

---

<!--
EXAMPLE ENTRY (illustrative — delete before using)

### Windows console encoding fails on UTF-8 symbols in subprocess tests

- **Date observed:** 2026-07-20
- **Symptom:** Subprocess CLI tests pass on Linux/macOS and fail with `UnicodeDecodeError` or `UnicodeEncodeError` on Windows when output contains em-dashes or non-ASCII characters.
- **Root cause:** Windows subprocess streams default to the locale code page rather than UTF-8 unless explicitly pinned.
- **Standing rule / fix:** Pass `PYTHONIOENCODING=utf-8` in subprocess test env dicts (or invoke Python with `-X utf8`) and open all files with `encoding="utf-8"`.
- **Encoded check:** Verified in the primitives test suite's CLI exit-code test.
-->

---

Part of the [TLDR-G](https://tldr-g.ai) agent-harness starter kit. Apache-2.0.

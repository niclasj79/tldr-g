#!/usr/bin/env python3
"""Work items: one markdown file per item, typed blocking edges, a computed ready set.

Markdown-native task state for agentic coding batches — readable in any editor,
diffable in git, and executable by scripts without a database or daemon.

What failure mode this replaces:
- Dependencies written in prose ("blocked by step 2") that no tool can parse.
- Status queues that never notice when a blocker closes.
- Expensive hand-written handoff rituals between sessions.

When the state of work is recorded as the work happens (`claim`, `close`,
`file`), closing a session takes seconds and the next session starts from
`prime` instead of a hand-written summary.

The store
---------
A *batch* is a directory holding ``items/<ID>.md`` (one record per item) and
``events.jsonl`` (an append-only event log). Each item file is a closed YAML
frontmatter subset plus a markdown body. Unknown keys, malformed lines, an
``id`` that does not match its filename, an unknown edge target, an empty
batch, or a dependency cycle all **raise** ``WorkItemError`` — an unreadable
store must never look like an empty queue.

Two edge classes
----------------
- ``blocked_by`` is the only *blocking* edge: it determines readiness. Closing
  a blocker automatically unblocks its dependents.
- ``discovered_from`` is an *annotation*: it never blocks, and it records which
  item surfaced the new one. Discovered items stay out of the default ready set
  until triaged, because agents file follow-ups faster than teams close them.

Commands (pass ``--batch <dir>`` on every command)
--------------------------------------------------
``ready`` · ``blocked`` · ``list`` · ``show <id>`` · ``claim <id> --by <who>`` ·
``release <id> --reason <why>`` · ``close <id> --note <note> [--sha <sha>]`` ·
``note <id> --text <text>`` · ``file --title <t> --goal <g> [--id <id>]
[--discovered-from <id>] [--blocked-by <a,b>] [--priority <n>]`` ·
``prime [--max-chars <n>]`` · ``check`` · ``report``.

Part of the TLDR-G primitives drop — https://tldr-g.ai (Apache-2.0)
"""

from __future__ import annotations

import argparse
import datetime as _dt
import json
import os
import re
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

#: The closed set of frontmatter keys, in the order they are written.
FIELDS = (
    "id",
    "title",
    "status",
    "priority",
    "blocked_by",
    "wake",
    "discovered_from",
    "model",
    "claimed_by",
    "claimed_at",
    "closed_at",
    "close_sha",
    "close_note",
    "created",
)
REQUIRED = ("id", "title", "status")
STATUSES = ("open", "in_progress", "closed")
LIST_FIELDS = ("blocked_by",)
#: The closed set of event kinds written to ``events.jsonl``.
EVENT_KINDS = ("file", "claim", "release", "close", "note")
DEFAULT_PRIORITY = 2
ID_RE = re.compile(r"^[A-Za-z][A-Za-z0-9]*(?:-[A-Za-z0-9]+)*$")
_NEEDS_QUOTES = re.compile(r"""^\s|\s$|[:#\[\]{}"',]|^$""")
LOCK_WAIT_S = 10.0
CLI_HINT = "python work_items.py"


class WorkItemError(Exception):
    """The store is unreadable or an operation is not allowed. Never swallowed."""


@dataclass
class Item:
    path: Path
    fields: dict
    body: str = ""

    @property
    def id(self) -> str:
        return self.fields["id"]

    @property
    def status(self) -> str:
        return self.fields["status"]

    @property
    def priority(self) -> int:
        p = self.fields.get("priority")
        return DEFAULT_PRIORITY if p is None else int(p)

    @property
    def blocked_by(self) -> list:
        return list(self.fields.get("blocked_by") or [])

    @property
    def title(self) -> str:
        return self.fields["title"]


@dataclass
class Batch:
    root: Path
    items: dict = field(default_factory=dict)

    @property
    def items_dir(self) -> Path:
        return self.root / "items"

    @property
    def events_path(self) -> Path:
        return self.root / "events.jsonl"


# --------------------------------------------------------------------------
# Parsing and writing (a closed YAML subset: `key: value`, `key: [a, b]`)
# --------------------------------------------------------------------------


def _parse_scalar(raw: str):
    raw = raw.strip()
    if raw == "" or raw in ("null", "~"):
        return None
    if len(raw) >= 2 and raw[0] == '"' and raw[-1] == '"':
        return raw[1:-1].replace('\\"', '"').replace("\\\\", "\\")
    return raw


def _parse_list(raw: str, where: str) -> list:
    raw = raw.strip()
    if not (raw.startswith("[") and raw.endswith("]")):
        raise WorkItemError(f"{where}: a list must be written [a, b], got {raw!r}")
    inner = raw[1:-1].strip()
    if not inner:
        return []
    return [v.strip() for v in inner.split(",") if v.strip()]


def parse_item(path: Path) -> Item:
    text = path.read_text(encoding="utf-8")
    lines = text.split("\n")
    if not lines or lines[0].strip() != "---":
        raise WorkItemError(f"{path}: no frontmatter (the first line must be ---)")
    try:
        end = next(i for i in range(1, len(lines)) if lines[i].strip() == "---")
    except StopIteration:
        raise WorkItemError(f"{path}: frontmatter is not closed with ---") from None
    fields: dict = {}
    for n, line in enumerate(lines[1:end], start=2):
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        if ":" not in line:
            raise WorkItemError(f"{path}:{n}: expected `key: value`, got {line!r}")
        key, _, raw = line.partition(":")
        key = key.strip()
        if key not in FIELDS:
            raise WorkItemError(f"{path}:{n}: unknown key {key!r} (allowed: {', '.join(FIELDS)})")
        if key in fields:
            raise WorkItemError(f"{path}:{n}: duplicate key {key!r}")
        if key in LIST_FIELDS:
            fields[key] = _parse_list(raw, f"{path}:{n}")
        else:
            fields[key] = _parse_scalar(raw)
    for key in REQUIRED:
        if not fields.get(key):
            raise WorkItemError(f"{path}: missing required key {key!r}")
    if fields["status"] not in STATUSES:
        raise WorkItemError(f"{path}: status {fields['status']!r} is not one of {STATUSES}")
    if fields["id"] != path.stem:
        raise WorkItemError(f"{path}: id {fields['id']!r} does not match the file name {path.stem!r}")
    if not ID_RE.match(fields["id"]):
        raise WorkItemError(f"{path}: id {fields['id']!r} is not a plain identifier")
    if fields.get("priority") is not None:
        try:
            fields["priority"] = int(fields["priority"])
        except ValueError:
            raise WorkItemError(f"{path}: priority must be an integer") from None
    if fields.get("wake") is not None:
        _parse_date(fields["wake"], f"{path}: wake")
    body = "\n".join(lines[end + 1 :])
    return Item(path=path, fields=fields, body=body)


def _format_scalar(value) -> str:
    if value is None:
        return ""
    s = str(value)
    if _NEEDS_QUOTES.search(s):
        return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'
    return s


def render_item(item: Item) -> str:
    out = ["---"]
    for key in FIELDS:
        if key not in item.fields:
            continue
        value = item.fields[key]
        if key in LIST_FIELDS:
            out.append(f"{key}: [{', '.join(value or [])}]")
        else:
            formatted = _format_scalar(value)
            out.append(f"{key}: {formatted}" if formatted else f"{key}:")
    out.append("---")
    return "\n".join(out) + "\n" + item.body.lstrip("\n")


def _write_atomic(path: Path, text: str) -> None:
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8", newline="\n")
    os.replace(tmp, path)


def _parse_date(raw: str, where: str) -> _dt.date:
    try:
        return _dt.date.fromisoformat(str(raw)[:10])
    except ValueError:
        raise WorkItemError(f"{where}: {raw!r} is not an ISO date (YYYY-MM-DD)") from None


def _now() -> str:
    return _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _today() -> _dt.date:
    return _dt.datetime.now(_dt.timezone.utc).date()


# --------------------------------------------------------------------------
# Loading, validation, readiness
# --------------------------------------------------------------------------


def load(root: Path | str) -> Batch:
    root = Path(root)
    batch = Batch(root=root)
    if not batch.items_dir.is_dir():
        raise WorkItemError(f"{batch.items_dir}: no items directory (is --batch right?)")
    for path in sorted(batch.items_dir.glob("*.md")):
        item = parse_item(path)
        batch.items[item.id] = item
    if not batch.items:
        raise WorkItemError(f"{batch.items_dir}: zero items (an empty batch is never a clean queue)")
    return batch


def problems(batch: Batch) -> list:
    """Every structural problem in the batch, as readable lines. Empty = clean."""
    found = []
    ids = set(batch.items)
    for item in batch.items.values():
        for dep in item.blocked_by:
            if dep not in ids:
                found.append(f"{item.id}: blocked_by names {dep!r}, which is not in this batch")
            if dep == item.id:
                found.append(f"{item.id}: blocks itself")
        src = item.fields.get("discovered_from")
        if src and src not in ids:
            found.append(f"{item.id}: discovered_from names {src!r}, which is not in this batch")
        if item.status == "closed" and not item.fields.get("close_note"):
            found.append(f"{item.id}: closed without a close_note (a silent close)")
        if item.status == "in_progress" and not item.fields.get("claimed_by"):
            found.append(f"{item.id}: in_progress with no claimed_by")
    cycle = find_cycle(batch)
    if cycle:
        found.append("cycle in blocked_by: " + " -> ".join(cycle))
    return found


def find_cycle(batch: Batch) -> list:
    WHITE, GREY, BLACK = 0, 1, 2
    colour = {i: WHITE for i in batch.items}
    stack: list = []

    def visit(node: str):
        colour[node] = GREY
        stack.append(node)
        for dep in batch.items[node].blocked_by:
            if dep not in colour:
                continue
            if colour[dep] == GREY:
                return stack[stack.index(dep) :] + [dep]
            if colour[dep] == WHITE:
                found = visit(dep)
                if found:
                    return found
        stack.pop()
        colour[node] = BLACK
        return None

    for node in sorted(batch.items):
        if colour[node] == WHITE:
            found = visit(node)
            if found:
                return found
    return []


def require_clean(batch: Batch) -> None:
    found = problems(batch)
    if found:
        raise WorkItemError("the batch has structural problems:\n  " + "\n  ".join(found))


def open_blockers(batch: Batch, item: Item) -> list:
    return [d for d in item.blocked_by if batch.items[d].status != "closed"]


def is_deferred(item: Item, today: _dt.date | None = None) -> bool:
    wake = item.fields.get("wake")
    return wake is not None and _parse_date(wake, item.id) > (today or _today())


def ready(batch: Batch, include_discovered: bool = False, today: _dt.date | None = None) -> list:
    require_clean(batch)
    out = []
    for item in batch.items.values():
        if item.status != "open" or open_blockers(batch, item) or is_deferred(item, today):
            continue
        if item.fields.get("discovered_from") and not include_discovered:
            continue
        out.append(item)
    return sorted(out, key=lambda i: (i.priority, i.id))


def blocked(batch: Batch) -> list:
    require_clean(batch)
    return [
        (item, open_blockers(batch, item))
        for item in sorted(batch.items.values(), key=lambda i: (i.priority, i.id))
        if item.status == "open" and open_blockers(batch, item)
    ]


# --------------------------------------------------------------------------
# Mutations (each under a lock file, each logged as an event)
# --------------------------------------------------------------------------


class _Lock:
    def __init__(self, root: Path):
        self.path = root / ".work_items.lock"

    def __enter__(self):
        deadline = time.monotonic() + LOCK_WAIT_S
        while True:
            try:
                fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                os.write(fd, f"{os.getpid()} {_now()}".encode())
                os.close(fd)
                return self
            except FileExistsError:
                if time.monotonic() > deadline:
                    raise WorkItemError(
                        f"{self.path} is held. If no work_items process is running, delete it."
                    ) from None
                time.sleep(0.1)

    def __exit__(self, *exc):
        try:
            self.path.unlink()
        except FileNotFoundError:
            pass
        return False


def _event(
    batch: Batch,
    kind: str,
    item_id: str,
    by: str | None = None,
    text: str | None = None,
) -> None:
    if kind not in EVENT_KINDS:
        raise WorkItemError(f"unknown event kind {kind!r}")
    row = {"at": _now(), "event": kind, "id": item_id}
    if by:
        row["by"] = by
    if text:
        row["text"] = text
    with batch.events_path.open("a", encoding="utf-8", newline="\n") as fh:
        fh.write(json.dumps(row, ensure_ascii=False) + "\n")


def _get(batch: Batch, item_id: str) -> Item:
    if item_id not in batch.items:
        raise WorkItemError(f"no item {item_id!r} in {batch.root}")
    return batch.items[item_id]


def claim(root: Path | str, item_id: str, by: str, today: _dt.date | None = None) -> Item:
    if not by:
        raise WorkItemError("claim needs --by (who is taking it)")
    root = Path(root)
    with _Lock(root):
        batch = load(root)
        item = _get(batch, item_id)
        if item.status != "open":
            raise WorkItemError(f"{item_id} is {item.status}, not open")
        if item_id not in {i.id for i in ready(batch, include_discovered=True, today=today)}:
            why = open_blockers(batch, item) or [f"wake {item.fields.get('wake')}"]
            raise WorkItemError(f"{item_id} is not ready: waiting on {', '.join(why)}")
        item.fields.update(status="in_progress", claimed_by=by, claimed_at=_now())
        _write_atomic(item.path, render_item(item))
        _event(batch, "claim", item_id, by=by)
        return item


def release(root: Path | str, item_id: str, reason: str) -> Item:
    if not reason:
        raise WorkItemError("release needs --reason")
    root = Path(root)
    with _Lock(root):
        batch = load(root)
        item = _get(batch, item_id)
        if item.status != "in_progress":
            raise WorkItemError(f"{item_id} is {item.status}; only an in_progress item can be released")
        item.fields.update(status="open", claimed_by=None, claimed_at=None)
        item.body = item.body.rstrip("\n") + f"\n\n- {_now()} released: {reason}\n"
        _write_atomic(item.path, render_item(item))
        _event(batch, "release", item_id, text=reason)
        return item


def close(root: Path | str, item_id: str, note: str, sha: str | None = None) -> Item:
    if not note or not note.strip():
        raise WorkItemError("close needs --note: a close without a note is the silent-close class")
    root = Path(root)
    with _Lock(root):
        batch = load(root)
        item = _get(batch, item_id)
        if item.status == "closed":
            raise WorkItemError(f"{item_id} is already closed")
        if open_blockers(batch, item):
            raise WorkItemError(f"{item_id} still has open blockers: {', '.join(open_blockers(batch, item))}")
        item.fields.update(status="closed", closed_at=_now(), close_note=note.strip(), close_sha=sha)
        _write_atomic(item.path, render_item(item))
        _event(batch, "close", item_id, text=note.strip())
        return item


def note(root: Path | str, item_id: str, text: str) -> Item:
    if not text:
        raise WorkItemError("note needs --text")
    root = Path(root)
    with _Lock(root):
        batch = load(root)
        item = _get(batch, item_id)
        item.body = item.body.rstrip("\n") + f"\n\n- {_now()} note: {text}\n"
        _write_atomic(item.path, render_item(item))
        _event(batch, "note", item_id, text=text)
        return item


def file_item(
    root: Path | str,
    title: str,
    goal: str,
    item_id: str | None = None,
    discovered_from: str | None = None,
    blocked_by: list | None = None,
    priority: int = DEFAULT_PRIORITY,
) -> Item:
    if not title or not goal:
        raise WorkItemError("file needs --title and --goal")
    root = Path(root)
    with _Lock(root):
        batch = load(root)
        if discovered_from:
            _get(batch, discovered_from)
        if item_id is None:
            if not discovered_from:
                raise WorkItemError("file needs --id unless --discovered-from names the parent")
            prefix = discovered_from.rsplit("-", 1)[0]
            item_id = f"{prefix}-D{_next_number(batch, prefix + '-D'):02d}"
        if item_id in batch.items:
            raise WorkItemError(f"{item_id} already exists")
        fields = {
            "id": item_id,
            "title": title,
            "status": "open",
            "priority": priority,
            "blocked_by": list(blocked_by or []),
            "discovered_from": discovered_from,
            "created": _today().isoformat(),
        }
        item = Item(path=batch.items_dir / f"{item_id}.md", fields=fields, body=f"\n## Goal\n\n{goal}\n")
        batch.items[item_id] = item
        require_clean(batch)
        _write_atomic(item.path, render_item(item))
        _event(batch, "file", item_id, text=f"discovered_from={discovered_from}" if discovered_from else None)
        return item


def _next_number(batch: Batch, prefix: str) -> int:
    nums = [int(i[len(prefix) :]) for i in batch.items if i.startswith(prefix) and i[len(prefix) :].isdigit()]
    return max(nums, default=0) + 1


# --------------------------------------------------------------------------
# Renders: prime (the next session's bounded context) and report
# --------------------------------------------------------------------------


def _line(item: Item, extra: str = "") -> str:
    return f"- {item.id} · P{item.priority} · {item.title}{extra}"


def prime(root: Path | str, max_chars: int = 3000, show: int = 5) -> str:
    """Bounded context render a fresh session reads instead of a handoff doc.

    Cuts at whole lines; every truncated section states how many lines were
    omitted and the exact command to inspect them, so the cap stays a promise.
    """
    batch = load(root)
    require_clean(batch)
    items = sorted(batch.items.values(), key=lambda i: (i.priority, i.id))
    closed = sorted(
        (i for i in items if i.status == "closed"),
        key=lambda i: i.fields.get("closed_at") or "",
        reverse=True,
    )
    discovered = [i for i in items if i.status == "open" and i.fields.get("discovered_from")]
    deferred = [i for i in items if i.status == "open" and is_deferred(i) and not i.fields.get("discovered_from")]
    sections = [
        (
            "In progress",
            [
                _line(i, f" · claimed by {i.fields.get('claimed_by')} at {i.fields.get('claimed_at')}")
                for i in items
                if i.status == "in_progress"
            ],
            "list",
        ),
        ("Ready", [_line(i) for i in ready(batch)], "ready"),
        (
            "Blocked",
            [
                _line(i, f" · waits on {', '.join(b)}")
                for i, b in blocked(batch)
                if not i.fields.get("discovered_from")
            ],
            "blocked",
        ),
        ("Deferred", [_line(i, f" · wakes {i.fields.get('wake')}") for i in deferred], "list"),
        (
            "Discovered, awaiting triage",
            [_line(i, f" · from {i.fields.get('discovered_from')}") for i in discovered],
            "list",
        ),
        ("Recently closed", [_line(i, f" · {i.fields.get('close_note')}") for i in closed], "list"),
    ]
    counts = {s: sum(1 for i in items if i.status == s) for s in STATUSES}
    out = [
        f"# Batch {Path(root).name}",
        f"{len(items)} items: {counts['open']} open · {counts['in_progress']} in progress · {counts['closed']} closed",
    ]
    reserve = 320  # room for the "not shown" line, so the cap is a promise

    def size(lines: list) -> int:
        return sum(len(x) + 1 for x in lines)

    not_shown = []
    for name, lines, cmd in sections:
        if not lines:
            continue
        header = f"\n## {name} ({len(lines)})"
        banner_len = 120
        if size(out + [header]) + banner_len + reserve > max_chars:
            not_shown.append(f"{name} ({len(lines)})")
            continue
        kept = []
        for line in lines[:show]:
            if size(out + [header] + kept + [line]) + banner_len + reserve > max_chars:
                break
            kept.append(line)
        out += [header] + kept
        cut = len(lines) - len(kept)
        if cut:
            out.append(f"  ({cut} more: {CLI_HINT} {cmd} --batch <batch>)")
    if not_shown:
        out.append(
            "\n(not shown, over the cap: "
            + ", ".join(not_shown)
            + f" — {CLI_HINT} list --batch <batch>)"
        )
    return "\n".join(out) + "\n"


def report(root: Path | str) -> str:
    """Generated summary: full batch state plus optional session rows from metrics.jsonl."""
    batch = load(root)
    root = Path(root)
    metrics_path = root / "metrics.jsonl"
    rows = []
    if metrics_path.exists():
        for n, line in enumerate(metrics_path.read_text(encoding="utf-8").splitlines(), start=1):
            if not line.strip():
                continue
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError:
                raise WorkItemError(f"{metrics_path}:{n}: not JSON") from None
    out = [prime(root, max_chars=10**9, show=10**6).rstrip(), "", "## Sessions (from metrics.jsonl)"]
    if not rows:
        out.append("- none recorded")
    total_cost, total_wall = 0.0, 0.0
    for r in rows:
        cost = r.get("cost_usd")
        total_cost += cost or 0.0
        total_wall += r.get("wall_s") or 0.0
        out.append(
            f"- {r.get('id')} attempt {r.get('attempt')} · {'closed' if r.get('closed') else 'NOT closed'}"
            f" · commits {r.get('commits')} · {round((r.get('wall_s') or 0) / 60, 1)} min"
            f" · turns {r.get('num_turns')} · cost {'n/a' if cost is None else f'${cost:.2f}'}"
            + (f" · {r.get('failure')}" if r.get("failure") else "")
        )
    if rows:
        out.append(
            f"- total: {len(rows)} sessions · {round(total_wall / 60, 1)} min"
            f" · ${total_cost:.2f} (as reported by the runner)"
        )
    return "\n".join(out) + "\n"


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------


def main(argv: list | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)

    def p(name, help_):
        sp = sub.add_parser(name, help=help_)
        sp.add_argument("--batch", required=True, help="the batch directory (holds items/)")
        return sp

    p_ready = p("ready", "open items whose blockers are all closed")
    p_ready.add_argument("--all", action="store_true", help="include discovered items awaiting triage")
    p_ready.add_argument("--json", action="store_true")
    p("blocked", "open items and what they wait on")
    p("list", "every item, one line each")
    p_show = p("show", "one item in full")
    p_show.add_argument("id")
    p_claim = p("claim", "take a ready item (status in_progress)")
    p_claim.add_argument("id")
    p_claim.add_argument("--by", required=True)
    p_rel = p("release", "give an in_progress item back (status open)")
    p_rel.add_argument("id")
    p_rel.add_argument("--reason", required=True)
    p_close = p("close", "close an item with a one-line note")
    p_close.add_argument("id")
    p_close.add_argument("--note", required=True)
    p_close.add_argument("--sha", default=None)
    p_note = p("note", "append a dated note to an item")
    p_note.add_argument("id")
    p_note.add_argument("--text", required=True)
    p_file = p("file", "file a new item (discovered work names its parent)")
    p_file.add_argument("--title", required=True)
    p_file.add_argument("--goal", required=True)
    p_file.add_argument("--id", default=None)
    p_file.add_argument("--discovered-from", default=None)
    p_file.add_argument("--blocked-by", default="", help="comma-separated ids")
    p_file.add_argument("--priority", type=int, default=DEFAULT_PRIORITY)
    p_prime = p("prime", "bounded render a fresh session reads first")
    p_prime.add_argument("--max-chars", type=int, default=3000)
    p("check", "structural check: exit 1 on any problem")
    p("report", "generated summary with optional session metrics")

    args = ap.parse_args(argv)
    try:
        if args.cmd == "ready":
            items = ready(load(args.batch), include_discovered=args.all)
            if args.json:
                print(
                    json.dumps(
                        [
                            {
                                "id": i.id,
                                "title": i.title,
                                "priority": i.priority,
                                "model": i.fields.get("model"),
                            }
                            for i in items
                        ]
                    )
                )
            else:
                print("\n".join(_line(i) for i in items) if items else "(nothing ready)")
        elif args.cmd == "blocked":
            rows = blocked(load(args.batch))
            print("\n".join(_line(i, f" · waits on {', '.join(b)}") for i, b in rows) if rows else "(nothing blocked)")
        elif args.cmd == "list":
            batch = load(args.batch)
            for i in sorted(batch.items.values(), key=lambda i: (i.priority, i.id)):
                print(_line(i, f" · {i.status}"))
        elif args.cmd == "show":
            item = _get(load(args.batch), args.id)
            print(render_item(item))
        elif args.cmd == "claim":
            print(f"claimed {claim(args.batch, args.id, args.by).id}")
        elif args.cmd == "release":
            print(f"released {release(args.batch, args.id, args.reason).id}")
        elif args.cmd == "close":
            print(f"closed {close(args.batch, args.id, args.note, args.sha).id}")
        elif args.cmd == "note":
            print(f"noted {note(args.batch, args.id, args.text).id}")
        elif args.cmd == "file":
            deps = [d.strip() for d in args.blocked_by.split(",") if d.strip()]
            item = file_item(args.batch, args.title, args.goal, args.id, args.discovered_from, deps, args.priority)
            print(f"filed {item.id}")
        elif args.cmd == "prime":
            print(prime(args.batch, max_chars=args.max_chars), end="")
        elif args.cmd == "check":
            found = problems(load(args.batch))
            if found:
                print("\n".join(found))
                return 1
            print("clean")
        elif args.cmd == "report":
            print(report(args.batch), end="")
    except WorkItemError as exc:
        print(f"work_items: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

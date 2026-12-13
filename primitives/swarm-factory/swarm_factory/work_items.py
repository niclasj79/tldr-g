"""Markdown work items: scopes, blockers, and read-only holdouts."""
from __future__ import annotations

from pathlib import Path


class WorkItemError(Exception):
    pass


def _list_field(raw: str) -> list[str]:
    inner = raw.strip()
    if inner.startswith("[") and inner.endswith("]"):
        inner = inner[1:-1]
    return [part.strip() for part in inner.split(",") if part.strip()]


def parse_item(path: Path) -> dict:
    lines = path.read_text(encoding="utf-8").splitlines()
    if not lines or lines[0].strip() != "---":
        raise WorkItemError(f"{path}: missing frontmatter")
    try:
        end = lines.index("---", 1)
    except ValueError as exc:
        raise WorkItemError(f"{path}: frontmatter is not closed") from exc
    fields: dict = {}
    for line in lines[1:end]:
        if not line.strip():
            continue
        key, _, raw = line.partition(":")
        key = key.strip()
        raw = raw.strip()
        if key in ("blocked_by", "scopes", "holdout_tests"):
            fields[key] = _list_field(raw)
        else:
            fields[key] = raw.strip("\"")
    if fields.get("id") != path.stem:
        raise WorkItemError(f"{path}: id does not match the file name")
    return {"id": fields["id"], "fields": fields, "body": "\n".join(lines[end + 1:])}


def load(root) -> dict:
    items_dir = Path(root) / "items"
    items = {}
    for path in sorted(items_dir.glob("*.md")):
        item = parse_item(path)
        items[item["id"]] = item
    if not items:
        raise WorkItemError(f"{items_dir}: empty batch")
    return {"root": Path(root), "items": items}


def _prefix(scope: str) -> str:
    return scope.split("*", 1)[0].rstrip("/")


def overlaps(left: str, right: str) -> bool:
    a, b = _prefix(left), _prefix(right)
    if not a or not b:
        return True
    return a == b or a.startswith(b + "/") or b.startswith(a + "/")


def _cycle(items: dict):
    color = {item_id: 0 for item_id in items}
    stack: list[str] = []

    def visit(node: str):
        color[node] = 1
        stack.append(node)
        for dep in items[node]["fields"].get("blocked_by") or []:
            if dep not in items:
                continue
            if color[dep] == 1:
                return stack[stack.index(dep):] + [dep]
            if color[dep] == 0:
                found = visit(dep)
                if found:
                    return found
        stack.pop()
        color[node] = 2
        return None

    for node in items:
        if color[node] == 0:
            found = visit(node)
            if found:
                return found
    return None


def _ancestors(items: dict, item_id: str) -> set[str]:
    visited: set[str] = set()
    stack = list(items[item_id]["fields"].get("blocked_by") or [])
    while stack:
        dep = stack.pop()
        if dep in items and dep not in visited:
            visited.add(dep)
            stack.extend(items[dep]["fields"].get("blocked_by") or [])
    return visited


def problems(batch: dict) -> list[str]:
    found = []
    seen: list[tuple[str, str]] = []
    items = batch["items"]
    ancestors = {item_id: _ancestors(items, item_id) for item_id in items}
    for item in items.values():
        item_id = item["id"]
        for dep in item["fields"].get("blocked_by") or []:
            if dep not in items:
                found.append(f"{item_id}: unknown blocker {dep}")
        for hold in item["fields"].get("holdout_tests") or []:
            for scope in item["fields"].get("scopes") or []:
                if overlaps(hold, scope):
                    found.append(f"{item_id}: holdout {hold} overlaps scope {scope}")
        for scope in item["fields"].get("scopes") or []:
            for other_id, other_scope in seen:
                if item_id in ancestors.get(other_id, ()) or other_id in ancestors.get(item_id, ()):
                    continue
                if overlaps(scope, other_scope):
                    found.append(f"{item_id}: scope {scope} overlaps {other_id} {other_scope}")
            seen.append((item_id, scope))
    cycle = _cycle(items)
    if cycle:
        found.append("cycle in blocked_by: " + " -> ".join(cycle))
    return found


def ready(batch: dict) -> list[str]:
    bad = problems(batch)
    if bad:
        raise WorkItemError("batch is not clean: " + "; ".join(bad))
    out = []
    for item in batch["items"].values():
        if item["fields"].get("status", "open") != "open":
            continue
        blockers = [
            dep for dep in item["fields"].get("blocked_by") or []
            if batch["items"][dep]["fields"].get("status") != "closed"
        ]
        if not blockers:
            out.append(item["id"])
    return sorted(out)

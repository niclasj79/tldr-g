"""File-backed claims and cross-family review."""
from __future__ import annotations

import json
from pathlib import Path


class AuthorityError(Exception):
    pass


class Authority:
    def __init__(self, path):
        self.path = Path(path)
        if self.path.is_file():
            self.doc = json.loads(self.path.read_text(encoding="utf-8"))
        else:
            self.doc = {"claims": {}, "reviews": {}}
            self._save()

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(self.doc, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    def claim(self, item: str, owner: str, family: str) -> dict:
        current = self.doc["claims"].get(item)
        if current and current["status"] == "active":
            raise AuthorityError("item_claimed")
        record = {"item": item, "owner": owner, "family": family, "status": "active", "sha": None}
        self.doc["claims"][item] = record
        self._save()
        return record

    def complete(self, item: str, owner: str, sha: str) -> dict:
        claim = self.doc["claims"].get(item)
        if not claim or claim["owner"] != owner or claim["status"] not in ("active", "rework"):
            raise AuthorityError("stale_attempt")
        claim["status"] = "complete"
        claim["sha"] = sha
        self._save()
        return claim

    def request_review(self, item: str, sha: str) -> str:
        claim = self.doc["claims"].get(item)
        if not claim or claim.get("sha") != sha or claim["status"] != "complete":
            raise AuthorityError("review_requires_complete")
        cycle = 1 + sum(1 for review in self.doc["reviews"].values() if review["item"] == item)
        key = f"{item}:{sha}:c{cycle}"
        self.doc["reviews"][key] = {
            "item": item,
            "sha": sha,
            "status": "requested",
            "cycle": cycle,
            "author_family": claim["family"],
            "verdict": None,
            "findings": [],
        }
        self._save()
        return key

    def finish_review(self, key: str, reviewer: str, family: str, verdict: str, findings: list) -> dict:
        review = self.doc["reviews"].get(key)
        if not review or review["status"] != "requested":
            raise AuthorityError("unknown_review")
        if family == review["author_family"]:
            raise AuthorityError("self_family")
        if verdict not in ("accept", "changes_requested"):
            raise AuthorityError("invalid_verdict")
        severities = [finding.get("severity") for finding in findings]
        if verdict == "changes_requested" and "Important" not in severities:
            raise AuthorityError("important_required")
        review.update(status="complete", reviewer=reviewer, reviewer_family=family, verdict=verdict, findings=findings)
        if verdict == "changes_requested":
            self.doc["claims"][review["item"]]["status"] = "rework"
        self._save()
        return review

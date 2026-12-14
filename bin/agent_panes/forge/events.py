"""Convert watched review transitions into short, local Inbox messages."""
from dataclasses import dataclass
from typing import Optional


@dataclass(frozen=True)
class Source:
    provider: str
    host: str
    project: str
    jobs: list
    branch: str
    remote: str
    number: int
    sha: Optional[str] = None
    failed: bool = False


@dataclass(frozen=True)
class Event:
    kind: str
    message: str
    ref: str
    url: str
    source: Optional[Source] = None


@dataclass(frozen=True)
class Observation:
    state: str
    revision: Optional[str]
    decision: Optional[str]
    approvals: Optional[int]
    failed: bool

    @classmethod
    def read(cls, row, old):
        ci = row["ci"]
        state, revision = ci["state"], ci.get("revision")
        review = row.get("review") or {}
        decision, count = review.get("decision"), review.get("approvals")
        if old:
            # Partial provider responses are not evidence of a change.
            if state == "unknown":
                state, revision = old.state, old.revision
            if decision is None:
                decision = old.decision
            if count is None:
                count = old.approvals
        failed = state == "failed" or bool(old and old.failed and state == "running")
        return cls(state, revision, decision, count, failed)

    def changes(self, old):
        new_run = self.revision and old.revision and self.revision != old.revision
        if self.state == "failed" and old.state != "unknown" and (old.state != "failed" or new_run):
            yield "ci", "CI failed"
        elif self.state == "passed" and old.failed:
            yield "ci", "CI recovered"
        if self.decision and old.decision and self.decision != old.decision:
            if self.decision in ("approved", "approval received"):
                yield "approval", self.decision
            else:
                yield "review", "review pending" if self.decision == "pending" else self.decision
        elif self.approvals is not None and old.approvals is not None and self.approvals != old.approvals:
            yield "approval", f"{self.approvals} approval{'s' if self.approvals != 1 else ''}"


class Changes:
    def __init__(self):
        self.previous = {}
        self.open_numbers = None

    def observe(self, result, remote="origin"):
        events = []
        prefix = "#" if result["provider"] == "github" else "!"
        live = set()
        for row in result["reviews"]:
            number = row["number"]
            ref = prefix + str(number)
            live.add(number)
            ci = row.get("ci", {})
            jobs = ci.get("jobs", [])
            sha = ci.get("revision") if result["provider"] == "github" else ci.get("sha")
            source = Source(result["provider"], result["host"], result["project"], jobs,
                            result["branch"], remote, number, sha, ci.get("state") == "failed")
            new = self.open_numbers is not None and number not in self.open_numbers
            if new:
                events.append(Event("review", f"{ref} opened", ref, row["url"], source))
            if row.get("ci", {}).get("state") in (None, "unavailable"):
                continue
            before = self.previous.get(number)
            current = Observation.read(row, before)
            if before:
                for kind, text in current.changes(before):
                    events.append(Event(kind, f"{ref} {text}", ref, row["url"], source))
            elif new and current.state == "failed":
                events.append(Event("ci", f"{ref} CI failed", ref, row["url"], source))
            self.previous[number] = current
        for number in self.previous.keys() - live:
            del self.previous[number]
        self.open_numbers = live
        return events

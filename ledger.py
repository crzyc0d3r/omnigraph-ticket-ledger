"""Local ticket coordination backed by a typed Omnigraph database."""
from __future__ import annotations

import hashlib
import json
import re
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4

from filelock import FileLock

HERE = Path(__file__).resolve().parent
TICKET = "T-010"


class Refused(RuntimeError):
    """A gate failed, a lease expired, or a concurrent operation won."""


@dataclass(frozen=True)
class Lease:
    runner: str
    attempt: int

    @property
    def branch(self):
        # Preserve a crashed attempt for inspection, never adopt its evidence.
        suffix = "" if self.attempt == 1 else f"-retry-{self.attempt}"
        return f"ticket/{TICKET}{suffix}"


class Graph:
    """Small CLI boundary. Only the seed loader runs without a head precondition."""

    def __init__(self, root: Path):
        self.root = root.resolve()
        self.target = self.root / "ledger.omni"

    @staticmethod
    def _call(*args):
        result = subprocess.run(["omnigraph", *args], capture_output=True, text=True,
                                encoding="utf-8", timeout=90)
        if result.returncode:
            try:
                detail = json.loads(result.stdout)
            except ValueError:
                detail = {}
            if "precondition_failure" in detail:
                raise Refused("lost the graph head race")
            raise RuntimeError(detail.get("error") or result.stderr or result.stdout)
        return result.stdout

    def cli(self, *args):
        return json.loads(self._call(*args, "--target", self.target, "--json"))

    def initialize(self):
        self.root.mkdir(parents=True, exist_ok=True)
        if self.target.exists():
            raise FileExistsError(self.target)
        self._call("init", "--schema", HERE / "schema.pg", self.target)
        self.cli("load", "--data", HERE / "seed.jsonl", "--mode", "append", "--as", "supervisor")

    def query(self, name, branch="main"):
        return self.cli("query", name, "--query", HERE / "ledger.gq", "--branch", branch,
                        "--params", json.dumps({"id": TICKET}))

    def rows(self, name, branch="main"):
        return self.query(name, branch)["rows"]

    def read(self, branch="main"):
        view = self.query("ticket", branch)
        row, = view["rows"]
        return row, view["graph_commit_id"]

    def write(self, name, writer, head, *, branch="main", **values):
        result = self.cli("mutate", name, "--query", HERE / "ledger.gq", "--branch", branch,
                          "--params", json.dumps({"id": TICKET, **values}),
                          "--if-commit", head, "--as", writer)
        if not result["commit"] or result["commit"]["actor_id"] != writer:
            raise RuntimeError(f"missing commit receipt for {name}")
        return result["commit"]["graph_commit_id"]


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


class Ledger:
    """The local queue lock spans commands that touch more than one branch."""

    def __init__(self, root, clock=time.time):
        self.graph = Graph(root)
        self.clock = clock
        self.lock = FileLock(str(root / "queue.lock"), timeout=60)

    def _transition(self, head, lease, stage, expiry, action, actor, candidate=""):
        return self.graph.write("transition", actor, head, runner=lease.runner, stage=stage,
                                expiry=expiry, attempt=lease.attempt, candidate=candidate,
                                event=uuid4().hex, action=action, actor=actor,
                                now=int(self.clock() * 1000))

    def claim(self, runner, *, seconds=300, rendezvous=None):
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,47}", runner) or seconds <= 0:
            raise ValueError("invalid runner or lease duration")
        # Both contenders can observe the very same open ticket. The conditional
        # mutation checks the exact commit returned with that read, inside the DB.
        row, head = self.graph.read()
        if rendezvous:
            rendezvous.wait(timeout=20)
        with self.lock:
            now = int(self.clock() * 1000)
            if row["stage"] not in {"ready", "specced", "building", "approved"}:
                raise Refused("ticket closed for claims")
            if row["owner"] and row["expires"] > now:
                raise Refused("lease still active")
            lease = Lease(runner, row["attempt"] + 1)
            self._transition(head, lease, "ready", now + seconds * 1000,
                             "reclaim" if row["owner"] else "claim", runner)
            return lease

    def _require(self, lease, *allowed):
        row, head = self.graph.read()
        if (row["owner"], row["attempt"]) != (lease.runner, lease.attempt):
            raise Refused("stale lease")
        if row["stage"] not in allowed:
            raise Refused("unexpected stage: " + row["stage"])
        if row["stage"] != "landing" and row["expires"] <= int(self.clock() * 1000):
            raise Refused("expired lease")
        return row, head

    def start(self, lease):
        with self.lock:
            row, head = self._require(lease, "ready")
            spec, = self.graph.rows("specification")
            if spec["stage"] != "merged":
                raise Refused("unmerged dependency")
            self._transition(head, lease, "specced", row["expires"], "specced", "supervisor")
            row, head = self._require(lease, "specced")
            self._transition(head, lease, "building", row["expires"], "building", "supervisor")
            self.graph.cli("branch", "create", lease.branch, "--as", "supervisor")
            return spec

    def _record(self, lease, query, actor, **data):
        with self.lock:
            self._require(lease, "building")
            _, head = self.graph.read(lease.branch)
            return self.graph.write(query, actor, head, branch=lease.branch, **data)

    def note(self, lease, kind, body):
        if kind not in {"note", "issue"} or not body.strip():
            raise ValueError("expected a note or issue")
        return self._record(lease, "annotate", "builder", slug=kind, kind=kind, body=body)

    def evidence(self, lease, candidate, path, *, passed):
        if not re.fullmatch("[a-f0-9]{40}", candidate) or type(passed) is not bool:
            raise ValueError("expected a full revision and a boolean verdict")
        relative = path.resolve().relative_to(self.graph.root)
        if relative.as_posix() != "evidence/slash.png":
            raise ValueError("unexpected evidence path")
        return self._record(lease, "evaluate", "evaluator", slug="keyboard", path=relative.as_posix(),
                            digest=digest(path), candidate=candidate, passed=passed)

    def _verify(self, lease, candidate):
        checks = self.graph.rows("checks", lease.branch)
        if len(checks) != 1 or not checks[0]["passed"] or checks[0]["candidate"] != candidate:
            raise Refused("no passing check for this revision")
        path = self.graph.root / "evidence/slash.png"
        if checks[0]["path"] != "evidence/slash.png" or digest(path) != checks[0]["digest"]:
            raise Refused("changed evidence")
        commits = self.graph.cli("commit", "list", "--branch", lease.branch)["commits"]
        credits = [{"actor": c["actor_id"], "commit": c["graph_commit_id"]}
                   for c in reversed(commits) if c["graph_branch"] == lease.branch]
        if [entry["actor"] for entry in credits] != ["builder", "builder", "evaluator"]:
            raise Refused("unexpected branch history")
        return credits

    def approve(self, lease, candidate):
        with self.lock:
            row, head = self._require(lease, "building")
            self._verify(lease, candidate)
            self._transition(head, lease, "approved", row["expires"], "approved",
                             "supervisor", candidate)

    def _check_merge(self, lease, credits):
        row, head = self._require(lease, "landing")
        tip = self.graph.cli("commit", "list", "--limit", "1")["commits"][0]
        if (head != tip["graph_commit_id"] or tip["merged_parent_commit_id"] != credits[-1]["commit"]
                or tip["actor_id"] != "approver"
                or self.graph.rows("checks") != self.graph.rows("checks", lease.branch)):
            raise Refused("verify graph merge receipt manually")
        return head

    def land(self, lease, code):
        """Check graph conflicts first. Resume a partially landed pair with the same lease."""
        with self.lock:
            row, head = self._require(lease, "approved", "landing")
            candidate = row["candidate"]
            credits = self._verify(lease, candidate)
            args = ("branch", "merge", lease.branch, "--into", "main", "--as", "approver")
            already_merged = bool(self.graph.rows("checks"))
            if already_merged:
                if row["stage"] != "landing":
                    raise Refused("unexpected evidence on main")
                self._check_merge(lease, credits)
            else:
                self.graph.cli(*args, "--dry-run")
            base, current = code.preflight(self.graph.root, candidate)
            if already_merged and base == current:
                raise Refused("graph advanced before code")
            if row["stage"] == "approved":
                # A durable reservation prevents a lease takeover after Git advances.
                self._require(lease, "approved")
                self._transition(head, lease, "landing", 0, "landing", "approver", candidate)
                self.graph.cli(*args, "--dry-run")
            git_sha = code.merge(self.graph.root, candidate)
            if not already_merged:
                receipt = self.graph.cli(*args)
                if not receipt["commit"]:
                    raise Refused("graph did not advance")
            # A crash after the graph merge can be resumed without merging again.
            head = self._check_merge(lease, credits)
            self.graph.write("finish", "approver", head, runner=lease.runner, attempt=lease.attempt,
                             now=int(self.clock() * 1000), event=uuid4().hex, git=git_sha,
                             graph=head, credits=json.dumps(credits))
            return {"git": git_sha, "graph": head, "credits": credits}

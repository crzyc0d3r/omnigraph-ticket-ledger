"""Integration tests against fresh local graphs, without a server."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from demo import race, run
from ledger import Ledger, Refused

SHA = "a" * 40


class GraphTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.now = 100
        self.queue = Ledger(self.root, clock=lambda: self.now)
        self.graph = self.queue.graph
        self.graph.initialize()

    def build(self, passed=True):
        lease = self.queue.claim("test")
        self.queue.start(lease)
        self.queue.note(lease, "note", "Add shortcut")
        self.queue.note(lease, "issue", "Restore focus")
        self.path = self.root / "evidence" / "slash.png"
        self.path.parent.mkdir()
        self.path.write_bytes(b"fixture")
        self.queue.evidence(lease, SHA, self.path, passed=passed)
        return lease

    def test_one_claim_only_and_no_reinitialization(self):
        with self.assertRaises(FileExistsError):
            self.graph.initialize()
        lease = race(self.queue)
        self.assertEqual(self.graph.read()[0]["owner"], lease.runner)
        self.assertEqual(len(self.graph.rows("events")), 1)
        with self.assertRaisesRegex(Refused, "active"):
            self.queue.claim("third")

    def test_expiry_reuses_runner_name_but_fences_old_attempt(self):
        first = self.queue.claim("job", seconds=2)
        self.queue.start(first)
        self.queue.note(first, "note", "partial")
        self.now += 2
        with self.assertRaisesRegex(Refused, "expired"):
            self.queue.note(first, "issue", "late")
        next_lease = self.queue.claim("job")
        self.queue.start(next_lease)
        with self.assertRaisesRegex(Refused, "stale"):
            self.queue.note(first, "issue", "old attempt")
        self.assertNotEqual(first.branch, next_lease.branch)
        self.assertEqual(self.graph.rows("notes", next_lease.branch), [])
        self.assertEqual(self.graph.rows("notes", first.branch)[0]["body"], "partial")
        self.assertEqual(self.graph.rows("notes"), [])

    def test_failed_verdict_cannot_approve(self):
        lease = self.build(False)
        with self.assertRaisesRegex(Refused, "no passing"):
            self.queue.approve(lease, SHA)
        self.assertEqual(self.graph.read()[0]["stage"], "building")

    def test_changed_candidate_or_screenshot_cannot_land(self):
        lease = self.build()
        with self.assertRaisesRegex(Refused, "no passing"):
            self.queue.approve(lease, "b" * 40)
        self.queue.approve(lease, SHA)
        with self.assertRaises(Refused):
            self.queue.note(lease, "note", "unreviewed")
        self.path.write_bytes(b"changed")
        merge = Mock()
        with self.assertRaisesRegex(Refused, "changed evidence"):
            self.queue.land(lease, merge)
        merge.merge.assert_not_called()

    def test_divergent_graph_write_stops_before_git(self):
        lease = self.build()
        self.queue.approve(lease, SHA)
        # Simulate a competing direct writer touching the same keyed note.
        _, head = self.graph.read()
        self.graph.write("annotate", "other", head, slug="note", kind="note", body="divergent")
        merge = Mock()
        with self.assertRaisesRegex(RuntimeError, "conflict|divergent"):
            self.queue.land(lease, merge)
        merge.merge.assert_not_called()
        self.assertEqual(self.graph.read()[0]["stage"], "approved")
        self.assertEqual(self.graph.rows("checks"), [])

    def test_preflight_failure_keeps_ticket_reclaimable(self):
        lease = self.build()
        self.queue.approve(lease, SHA)
        code = Mock()
        code.preflight.side_effect = RuntimeError("stale branch")
        with self.assertRaisesRegex(RuntimeError, "stale branch"):
            self.queue.land(lease, code)
        code.merge.assert_not_called()
        self.assertEqual(self.graph.read()[0]["stage"], "approved")
        self.now += 600
        self.assertEqual(self.queue.claim("retry").attempt, 2)

    def test_unrelated_main_evidence_is_not_a_merge(self):
        lease = self.build()
        self.queue.approve(lease, SHA)
        _, head = self.graph.read()
        self.graph.write("evaluate", "other", head, slug="other", path="other.png",
                         digest="different", candidate=SHA, passed=True)
        code = Mock()
        with self.assertRaisesRegex(Refused, "unexpected evidence"):
            self.queue.land(lease, code)
        code.merge.assert_not_called()
        self.assertEqual(self.graph.read()[0]["stage"], "approved")

    def test_interrupted_git_and_interrupted_completion_are_resumable(self):
        lease = self.build()
        self.queue.approve(lease, SHA)
        code = Mock()
        code.preflight.return_value = ("base", "base")
        code.merge.side_effect = RuntimeError("Git interrupted")
        with self.assertRaisesRegex(RuntimeError, "Git interrupted"):
            self.queue.land(lease, code)
        self.assertEqual(self.graph.rows("checks"), [])
        self.now += 600
        with self.assertRaises(Refused):
            self.queue.claim("takeover")
        code.merge.side_effect = None
        code.merge.return_value = "b" * 40
        with patch.object(self.graph, "write", side_effect=RuntimeError("receipt interrupted")):
            with self.assertRaisesRegex(RuntimeError, "receipt interrupted"):
                self.queue.land(lease, code)
        self.assertEqual(len(self.graph.rows("checks")), 1)
        graph_head = self.graph.read()[1]
        code.preflight.return_value = ("base", "b" * 40)
        receipt = self.queue.land(lease, code)
        self.assertEqual(receipt["graph"], graph_head)
        self.assertEqual(len(self.graph.rows("landing")), 1)
        with self.assertRaises(Refused):
            self.queue.claim("third")


class WalkthroughTests(unittest.TestCase):
    def test_real_git_browser_and_omnigraph(self):
        with TemporaryDirectory() as folder:
            result = run(Path(folder) / "trial")
            self.assertEqual(result["stage"], "merged")
            self.assertEqual(result["before_merge_main_vs_branch"], {"notes": [0, 2], "checks": [0, 1]})
            credits = json.loads(result["landing"][0]["credits"])
            self.assertEqual([c["actor"] for c in credits], ["builder", "builder", "evaluator"])
            self.assertEqual(result["checks"][0]["candidate"], result["candidate"])
            self.assertEqual([e["action"] for e in result["events"]],
                             ["claim", "specced", "building", "approved", "landing", "merged"])


if __name__ == "__main__":
    unittest.main()

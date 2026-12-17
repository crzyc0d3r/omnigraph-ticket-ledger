"""Run one complete ticket or read back a previous result."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
from threading import Barrier

from ledger import Graph, Lease, Ledger, Refused, TICKET
import workpiece


def race(queue):
    gate = Barrier(2)

    def attempt(runner):
        try:
            return queue.claim(runner, rendezvous=gate)
        except Refused as exc:
            if str(exc) != "lost the graph head race":
                raise
            return None

    with ThreadPoolExecutor(2) as workers:
        results = list(workers.map(attempt, ["run-A", "run-B"]))
    winner, = [lease for lease in results if lease]
    return winner


def inspect(root):
    graph = Graph(root)
    ticket, head = graph.read()
    return {"ticket": TICKET, **ticket, "head": head,
            **{key: graph.rows(key) for key in ("specification", "events", "notes", "checks", "landing")}}


def run(root):
    root.mkdir(parents=True, exist_ok=False)
    queue = Ledger(root)
    graph = queue.graph
    graph.initialize()
    lease = race(queue)
    queue.start(lease)
    candidate = workpiece.prepare(root)
    queue.note(lease, "note", "Added the / shortcut outside editable controls.")
    queue.note(lease, "issue", "Escape in an empty search field should restore the previous focus.")
    screenshot = workpiece.evaluate(root, candidate)
    queue.evidence(lease, candidate, screenshot, passed=True)
    isolated = {name: [len(graph.rows(name)), len(graph.rows(name, lease.branch))]
                for name in ("notes", "checks")}
    if isolated != {"notes": [0, 2], "checks": [0, 1]}:
        raise RuntimeError(f"unexpected main/branch counts: {isolated}")
    queue.approve(lease, candidate)
    receipt = queue.land(lease, workpiece)
    result = inspect(root)
    if (result["stage"] != "merged" or len(result["notes"]) != 2 or len(result["checks"]) != 1
            or json.loads(result["landing"][0]["credits"]) != receipt["credits"]):
        raise RuntimeError("merged history did not match the reviewed branch")
    result["race"] = {"contenders": 2, "winner": lease.runner}
    result["before_merge_main_vs_branch"] = isolated
    result["branch"] = lease.branch
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["run", "show", "resume"])
    parser.add_argument("root", type=Path, help="new directory for run, existing one for show or resume")
    args = parser.parse_args()
    root = args.root.resolve()
    if args.command == "run":
        result = run(root)
    else:
        if not (root / "ledger.omni").is_dir():
            parser.error("no ledger at this location")
        if args.command == "resume":
            queue = Ledger(root)
            ticket, _ = queue.graph.read()
            if ticket["stage"] != "landing":
                parser.error("only an interrupted landing can be resumed")
            queue.land(Lease(ticket["owner"], ticket["attempt"]), workpiece)
        result = inspect(root)
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()

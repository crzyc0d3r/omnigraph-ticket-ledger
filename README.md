# Omnigraph ticket ledger

Two workers try to claim the same ticket. The winner adds a **/** shortcut to
a searchable paper library. A browser tests the exact Git revision, and a merge
queue checks for graph conflicts before it lands the code and its evidence.

A Git worktree isolates files. The corresponding [Omnigraph](https://github.com/ModernRelay/omnigraph)
branch isolates the builder's notes and the evaluator's screenshot record.
Supervisors can still query ownership, leases and progress on main. The final
receipt links a real Git merge to three attributed graph commits.

## Run locally

Use Python 3.11+, Git 2.31+, a local Chrome installation and the
[Omnigraph 0.18.1 CLI](https://github.com/ModernRelay/omnigraph/releases/tag/v0.18.1)
on PATH. The example uses the local file engine. It requires no server, cloud
account, model or API key. In PowerShell, from the project directory, run

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
omnigraph version
python -B demo.py run runs/first
python -B demo.py show runs/first
python -B -m unittest discover -v
```

On Linux or macOS activate with `source .venv/bin/activate`. To use Edge,
set `$env:LEDGER_BROWSER = "msedge"` in PowerShell. For Playwright's own
Chromium, run `python -m playwright install chromium` and set
`LEDGER_BROWSER=chromium` in the process environment.

Choose a fresh directory for each run. Open `runs/first/code/index.html`,
focus a paper title and press **/**. Type **graph** to see one match.
**Escape** clears the query. Press it again to return to the title.
The screenshot lives at `runs/first/evidence/slash.png`. The JSON output
should show one winner, zero notes and checks on main before merging,
two notes and one check on the ticket branch, and a final stage of `merged`.

## What gets committed

```mermaid
flowchart TD
    A[Two workers read T-010] --> B{Conditional claim}
    B -->|Stale head| C[Refuse second worker]
    B -->|Lease| D[Supervisor checks T-002 and spec]
    D --> E[Graph branch ticket/T-010]
    D --> F[Git worktree factory/T-010]
    F --> G[Browser tests pinned revision]
    G --> E
    E --> H[Verify evidence and preview graph merge]
    H --> I[Reserve landing on main]
    I --> J[Merge tested Git revision]
    J --> K[Merge graph branch]
    K --> L[Record both revisions and actor history]
```

Both workers read the same open ticket before attempting a conditional
mutation. Each supplies the graph commit returned with its read. The
database refuses a stale head. A local file lock serializes operations that
span branches and the Git repository. The default lease is five minutes.
An expired build can be claimed again. Each attempt has a distinct number
and branch, so even a worker with the same name cannot publish stale work.

The builder writes a note and an issue. The evaluator stores a check result,
candidate revision, relative screenshot path and SHA-256 digest. The actual
PNG stays on disk. Approval rechecks the digest and reads the actors from
Omnigraph history. The queue previews the graph merge, validates the Git
branch and browser receipt, reserves the ticket and rechecks before merging.
Inspect the retained history directly with

```powershell
git -C runs/first/code log --graph --oneline --all
omnigraph commit list --target ./runs/first/ledger.omni --branch ticket/T-010 --json
omnigraph query notes --query ledger.gq --target ./runs/first/ledger.omni --params '{"id":"T-010"}' --json
```

## Recovery and boundaries

Git and the graph commit separately. Once a ticket reaches `landing`, it
cannot be taken over on a timeout. Inspect both histories and correct any
local obstruction, then run `python -B demo.py resume runs/first`. A retry
recognizes an exact two-parent Git merge with the tested tree. A completed
graph merge must have the expected source commit, actor and evidence. A
discrepancy stops the run for inspection. The CLI demonstrates one ticket.
The lease recovery test exercises the Python API with a controlled clock.
Reclaiming a build does not destroy the old branch or replace its Git worktree.

All roles are scripted and use local actor labels. These labels and the local
checks assume trusted operators. They provide no authentication or defense
against someone rewriting the files directly. There is no hosted issue
listener or external push. The local example uses four fictional papers.

## Code map

| File | Responsibility |
| --- | --- |
| `demo.py` | Races the two workers, coordinates the walkthrough and reads or resumes a saved run. |
| `schema.pg` | Declares ticket, spec, event, note, evidence and landing nodes and their typed relationships. |
| `seed.jsonl` | Seeds the completed dependency T-002 and the open T-010 with acceptance criteria. |
| `ledger.gq` | Defines parameterized reads and atomic graph writes for the workflow. |
| `ledger.py` | Calls the native CLI, checks leases, records branch writes and orders the two merges. |
| `workpiece.py` | Builds a local repo and worktree, tests an archived commit in a browser and verifies the resulting merge. |
| `paper.html` | Provides the baseline title and author search for the Git fixture. |
| `shortcuts.js` | Adds focus, clear and return behavior to the candidate. |
| `test_ledger.py` | Exercises real graph races, expiry, conflict, evidence failures, crash recovery and the full browser run. |
| `test_workpiece.py` | Checks browser behavior, branch changes, evidence integrity and repeated Git merges. |
| `requirements.txt` | Installs Playwright and the local lock library. |
| `.gitignore` | Excludes generated runs, local graph data, environments and caches. |

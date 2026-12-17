"""A tiny, local Git workpiece for a ticket that adds keyboard search."""

import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import zipfile


SOURCE = Path(__file__).resolve().parent
BRANCH = "factory/T-010"


def _git(directory: Path, *args: str) -> str:
    # Keep the demonstration independent of the caller's repository and identity.
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull)
    command = [
        "git", "-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid",
        "-c", "core.autocrlf=false", *args,
    ]
    result = subprocess.run(command, cwd=directory, env=env, capture_output=True,
                            text=True, encoding="utf-8", errors="replace", timeout=30)
    if result.returncode:
        raise RuntimeError(f"git {args[0]} failed: {result.stderr.strip()}")
    return result.stdout.strip()


def prepare(root: Path) -> str:
    """Create the T-002 baseline, then build T-010 in a separate worktree."""
    code, builder = root / "code", root / "builder"
    if builder.exists():
        raise FileExistsError(builder)
    code.mkdir(parents=True)
    _git(code, "init", "-b", "main")
    page = (SOURCE / "paper.html").read_text(encoding="utf-8")
    (code / "index.html").write_text(page, encoding="utf-8", newline="\n")
    _git(code, "add", "index.html")
    _git(code, "commit", "-m", "T-002 Search papers by title or author")
    _git(code, "worktree", "add", "-b", BRANCH, str(builder.resolve()), "main")
    page = page.replace("</body>", '<script src="shortcuts.js"></script>\n</body>')
    (builder / "index.html").write_text(page, encoding="utf-8", newline="\n")
    (builder / "shortcuts.js").write_bytes((SOURCE / "shortcuts.js").read_bytes())
    _git(builder, "add", "index.html", "shortcuts.js")
    _git(builder, "commit", "-m", "T-010 Focus search with slash and return with Escape")
    return _git(builder, "rev-parse", "HEAD")


def _check_candidate(root: Path, candidate: str) -> str:
    code = root / "code"
    if not re.fullmatch(r"[0-9a-f]{40}", candidate):
        raise ValueError("Expected a full commit id")
    if _git(code, "rev-parse", f"refs/heads/{BRANCH}") != candidate:
        raise RuntimeError("Candidate branch changed")
    if _git(code, "symbolic-ref", "HEAD") != "refs/heads/main" or _git(code, "status", "--porcelain"):
        raise RuntimeError("Expected a clean main checkout")
    return _git(code, "rev-parse", candidate + "^")


def _accept(index: Path, screenshot: Path) -> None:
    from playwright.sync_api import expect, sync_playwright

    errors = []
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel=os.environ.get("LEDGER_BROWSER", "chrome"))
        try:
            page = browser.new_page(viewport={"width": 960, "height": 760})
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.on("console", lambda msg: errors.append(msg.text) if msg.type == "error" else None)
            page.route("**/*", lambda route: route.continue_() if route.request.url.startswith("file:")
                       else route.abort())
            page.goto(index.as_uri())
            search = page.get_by_role("searchbox")
            summary = page.locator("summary").first
            results = page.locator("details:visible")
            expect(results).to_have_count(4)
            summary.focus()
            page.keyboard.press("/")
            expect(search).to_be_focused()
            expect(search).to_have_value("")
            page.screenshot(path=screenshot, full_page=True)
            page.keyboard.type("GrApH")
            expect(results).to_have_count(1)
            expect(results).to_contain_text(["sparse graphs"])
            page.keyboard.press("/")
            expect(search).to_have_value("GrApH/")
            expect(results).to_have_count(0)
            search.fill(" delta LAB ")
            expect(results).to_have_count(2)
            expect(results).to_contain_text(["Delta Lab", "Delta Lab"])
            page.keyboard.press("Escape")
            expect(search).to_have_value("")
            expect(search).to_be_focused()
            expect(results).to_have_count(4)
            page.keyboard.press("Escape")
            expect(summary).to_be_focused()
            page.set_viewport_size({"width": 390, "height": 844})
            page.keyboard.press("Control+/")
            expect(summary).to_be_focused()
            page.keyboard.press("/")
            expect(search).to_be_focused()
            if page.evaluate("document.documentElement.scrollWidth > innerWidth"):
                raise RuntimeError("Horizontal overflow at phone width")
            if errors:
                raise RuntimeError(f"Browser reported errors: {errors}")
        finally:
            browser.close()


def _receipt(candidate: str, screenshot: Path) -> dict:
    return {"candidate": candidate, "sha256": hashlib.sha256(screenshot.read_bytes()).hexdigest()}


def evaluate(root: Path, candidate: str) -> Path:
    """Run a real browser against the two files from the pinned Git commit."""
    code = root / "code"
    base = _check_candidate(root, candidate)
    if _git(code, "rev-parse", "HEAD") != base:
        raise RuntimeError("Candidate is not based on current main")
    evidence = root / "evidence"
    evidence.mkdir(exist_ok=True)
    screenshot = evidence / "slash.png"
    with tempfile.TemporaryDirectory(dir=evidence) as temp:
        checkout = Path(temp).resolve()
        archive = checkout / "candidate.zip"
        _git(code, "archive", "--format=zip", "--output", str(archive), candidate)
        with zipfile.ZipFile(archive) as files:
            if set(files.namelist()) != {"index.html", "shortcuts.js"}:
                raise RuntimeError("Unexpected candidate files")
            for name in files.namelist():
                (checkout / name).write_bytes(files.read(name))
        _accept(checkout / "index.html", checkout / "slash.png")
        (checkout / "slash.png").replace(screenshot)
    (evidence / "check.json").write_text(json.dumps(_receipt(candidate, screenshot)), encoding="utf-8")
    return screenshot


def preflight(root: Path, candidate: str) -> tuple[str, str]:
    """Check every local gate before the queue reserves a landing."""
    code, evidence = root / "code", root / "evidence"
    base = _check_candidate(root, candidate)
    check = evidence / "check.json"
    screenshot = evidence / "slash.png"
    if not check.is_file() or not screenshot.is_file() or (
        json.loads(check.read_text(encoding="utf-8")) != _receipt(candidate, screenshot)
    ):
        raise RuntimeError("Missing or stale browser evidence")
    head = _git(code, "rev-parse", "HEAD")
    if head != base:
        parents = _git(code, "show", "-s", "--format=%P", head)
        if (parents != f"{base} {candidate}" or
                _git(code, "rev-parse", head + "^{tree}") != _git(code, "rev-parse", candidate + "^{tree}")):
            raise RuntimeError("Unexpected main revision")
    return base, head


def merge(root: Path, candidate: str) -> str:
    """Merge the tested SHA. A retry after a successful Git merge is a read."""
    base, head = preflight(root, candidate)
    if head == base:
        _git(root / "code", "merge", "--no-ff", "-m", "Merge T-010", candidate)
        _, head = preflight(root, candidate)
        if head == base:
            raise RuntimeError("Merge did not advance main")
    return head

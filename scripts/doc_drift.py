"""Stop hook: find numbers in the docs that no longer match the repo.

Claude Code runs this when Claude stops (.claude/settings.json). It measures a
few facts, compares them with what README.md and CLAUDE.md state, and if they
disagree it blocks the stop with a reason: update the docs, then give Kyle a
short briefing. That is the "keep the docs current" step done by hand on
2026-12-16, made automatic.

Guards, so it does not nag:
- `stop_hook_active` -- Claude is already answering a block; never block twice.
- Nothing changed in the working tree -> nothing to check.
- The same drift as the last block -> stay quiet (Claude chose not to fix it,
  or Kyle said so). The fingerprint lives in .claude/doc-drift-state.

Run by hand: `echo '{}' | uv run python scripts/doc_drift.py` prints the JSON.
"""

import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STATE = ROOT / ".claude" / "doc-drift-state"
WATCHED = ("src/", "tests/", "dbt/", "lessons/", "sql/", "scripts/", "evals/")


def sh(*cmd: str) -> str:
    return subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True).stdout


def changed_files() -> list[str]:
    lines = sh("git", "status", "--porcelain").splitlines()
    return [ln[3:] for ln in lines if ln[3:].startswith(WATCHED)]


def measured() -> dict[str, int | str]:
    facts: dict[str, int | str] = {}
    m = re.search(r"(\d+) tests? collected", sh("uv", "run", "pytest", "--collect-only", "-q"))
    if m:
        facts["pytest"] = int(m.group(1))
    # The manifest is as fresh as the last dbt command; it matched `dbt ls`
    # when this was written. Parsing again would cost ~10 s per stop.
    manifest = ROOT / "dbt" / "target" / "manifest.json"
    if manifest.exists():
        nodes = json.loads(manifest.read_text())["nodes"].values()
        facts["dbt models"] = sum(n["resource_type"] == "model" for n in nodes)
        facts["dbt tests"] = sum(n["resource_type"] == "test" for n in nodes)
    for key, path, prefix in (
        ("latest decision", "lessons/decisions.md", "D"),
        ("latest error", "lessons/errors.md", "E"),
    ):
        ids = re.findall(rf"^## {prefix}(\d+)\b", (ROOT / path).read_text(), re.M)
        if ids:
            facts[key] = f"{prefix}{max(map(int, ids))}"
    return facts


def drift(facts: dict[str, int | str]) -> list[str]:
    readme = (ROOT / "README.md").read_text()
    claude = (ROOT / "CLAUDE.md").read_text()
    found: list[str] = []

    def stated(label: str, doc: str, text: str, pattern: str, actual: int) -> None:
        for m in re.finditer(pattern, text):
            if int(m.group(1)) != actual:
                found.append(f"{doc} says {label} {m.group(1)}; the repo has {actual}")

    if "pytest" in facts:
        n = int(facts["pytest"])
        stated("pytest", "README.md", readme, r"`pytest` (\d+)", n)
        stated("pytest", "CLAUDE.md", claude, r"pytest (\d+)\b", n)
    if "dbt models" in facts:
        stated("models", "README.md", readme, r"(\d+) models", int(facts["dbt models"]))
        stated("tests", "README.md", readme, r"models,? and (\d+)\s+tests", int(facts["dbt tests"]))
        stated("tests", "README.md", readme, r"models, (\d+) tests", int(facts["dbt tests"]))
    for key in ("latest decision", "latest error"):
        if key in facts and not re.search(rf"\b{facts[key]}\b", claude):
            found.append(f"CLAUDE.md does not mention {facts[key]}, the {key}")
    return found


def main() -> None:
    event = json.loads(sys.stdin.read() or "{}")
    if event.get("stop_hook_active"):
        return
    changed = changed_files()
    if not changed:
        return
    problems = drift(measured())
    if not problems:
        return
    fingerprint = hashlib.sha256("\n".join(problems).encode()).hexdigest()
    if STATE.exists() and STATE.read_text().strip() == fingerprint:
        return
    STATE.parent.mkdir(exist_ok=True)
    STATE.write_text(fingerprint)
    reason = (
        "The docs no longer match the repo:\n- "
        + "\n- ".join(problems)
        + "\n\nUpdate README.md and CLAUDE.md (numbers, and the 'Where we left off' "
        "handoff if the work moved). Change only what is stale. Then end with a "
        "briefing for Kyle of 3 to 5 lines in STE: what changed, the state now, "
        "and the next step. If a number is stale on purpose, say why and leave it."
    )
    print(json.dumps({"decision": "block", "reason": reason}))


if __name__ == "__main__":
    main()

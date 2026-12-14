"""Score the routing decision alone: expected route vs the model's route.

    uv run python -u scripts/eval_routes.py [MODEL] [--routing-file PATH] [--heldout]

--routing-file scores a variant <routing> text (evals/routing_variants/)
instead of the one in prompts.py, so a change is measured before it is kept.
--heldout scores evals/heldout_routing.yml instead: questions never used to
write <routing>, so that score is the honest estimate.

Expands every question into its cases first (templates x fillers, D12; see
src/deuce/evals/templates.py), then scores each case that has an expected
route. Sends <routing> plus the schema -- the sections written so far -- through the
agent's structured decision step. No SQL runs. Labels come from
evals/route_labels.yml (Kyle's decisions, D8); question text from questions.yml.

WARNING: the <routing> rules were written from decisions about these same 16
questions. The score is an UPPER BOUND, not an unbiased estimate. A held-out
question set is the real test.
"""

from __future__ import annotations

import sys
import time

import yaml

from deuce.agent.graph import structured_decider
from deuce.agent.llm import get_chat_model
from deuce.agent.prompts import ROUTING, SCHEMA_CONTEXT_PLACEHOLDER, assemble
from deuce.agent.schema_context import build_schema_context
from deuce.config import REPO_ROOT
from deuce.evals.templates import Case, expand_all

PAUSE_SECONDS = 5
# 503 "high demand" is temporary: retry it a few times. Any other failure is
# reported as an ERROR and kept out of the accuracy, never counted as a miss --
# a provider outage is not a routing mistake.
RETRIES_ON_503 = 3
RETRY_WAIT_SECONDS = 15


def decide_with_retry(decide, messages):
    for attempt in range(RETRIES_ON_503 + 1):
        try:
            return decide(messages)
        except Exception as e:  # noqa: BLE001
            if "503" not in str(e) or attempt == RETRIES_ON_503:
                raise
            time.sleep(RETRY_WAIT_SECONDS)


def heldout_cases() -> list[Case]:
    questions = yaml.safe_load((REPO_ROOT / "evals" / "heldout_routing.yml").read_text())
    return [
        Case(q["id"], q["id"], q["question"], None, q["route"], None)
        for q in questions["questions"]
    ]


def main(model: str | None, routing: str = ROUTING, heldout: bool = False) -> None:
    if heldout:
        cases = heldout_cases()
    else:
        labels = yaml.safe_load((REPO_ROOT / "evals" / "route_labels.yml").read_text())
        questions = yaml.safe_load((REPO_ROOT / "questions.yml").read_text())["questions"]
        cases = [c for c in expand_all(questions, labels) if c.route]
    system = assemble({"routing": routing}).replace(
        SCHEMA_CONTEXT_PLACEHOLDER, build_schema_context()
    )
    decide = structured_decider(get_chat_model(model, timeout=60, max_retries=0))

    right = errors = 0
    for case in cases:
        try:
            step = decide_with_retry(decide, [("system", system), ("human", case.text)])
            got = step.route.value
        except Exception as e:  # noqa: BLE001 -- a failed call is reported, not scored
            got, step = f"ERROR {str(e).splitlines()[0][:40]}", None
        if step is None:
            errors += 1
            print(f"ERR  {case.case_id:<26} {got}")
            time.sleep(PAUSE_SECONDS)
            continue
        ok = got == case.route
        right += ok
        mark = "ok  " if ok else "MISS"
        reason = (step.reason or "")[:90] if step else ""
        print(f"{mark} {case.case_id:<26} expected {case.route:<7} got {got:<7} {reason}")
        time.sleep(PAUSE_SECONDS)
    scored = len(cases) - errors
    bound = (
        "held out from rule-writing"
        if heldout
        else "upper bound: rules written from these questions"
    )
    print(f"\naccuracy {right}/{scored} scored, {errors} errors not scored  ({bound})")


if __name__ == "__main__":
    args = sys.argv[1:]
    routing = ROUTING
    heldout = "--heldout" in args
    args = [a for a in args if a != "--heldout"]
    if "--routing-file" in args:
        i = args.index("--routing-file")
        routing = (REPO_ROOT / args[i + 1]).read_text()
        args = args[:i] + args[i + 2 :]
    main(args[0] if args else None, routing, heldout)

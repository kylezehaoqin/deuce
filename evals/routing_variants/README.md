# Routing variants -- one change per step

Each file is a full `<routing>` text. Each changes ONE thing from the one
before, so a score change can be attributed (the sql/investigations rule).
Score one with:

    uv run python -u scripts/eval_routes.py --routing-file evals/routing_variants/v1.txt

| File | Change from the previous |
|---|---|
| v0.txt | the `<routing>` in prompts.py on 2026-11-25 (D8) |
| v1.txt | rule 2: answer the literal part even when the missing part is the main point |
| v2.txt | rule 4: only questions that need the ORDER of shots refuse; "how often / where" is sql |
| v3.txt | rule 8: the data covers 1960 to September 2026, so a year in that range is not the future |
| v4.txt | v0 + rule 8 only (v1 and v2 dropped: no measurable gain) |
| v5.txt | v4 + rule 4: "Points ARE ordered: a question about the next or previous POINT is not shot-by-shot." |
| v6.txt | v4 + rule 9: advice questions (beat / play against / exploit) are sql when the tables hold the patterns |

## Results (2026-11-25, two runs each, of 37)

| v0 | v1 | v2 | v3 |
|---|---|---|---|
| 26, 25 | 25, 24 | 24, 26 | 25, 25 |

No variant beats v0; all within noise. The stable misses fail in all 8 runs
whatever the wording: absent players (need name resolution), matchup-01 (its
"exploit" clause reads as tactical advice), pressure-02 and direction-02 (need
column descriptions). v3 made trap-03[absent] fail in both runs, as predicted:
fixing the 'future' reason removed a lucky refusal.

Examples inside a variant must not be eval questions -- the eval would then
grade its own examples.


v4, two runs: 25, 25 -- v0's level. Adopted into prompts.py ROUTING on
2026-11-25: the date rule fixes a real failure at no measurable cost.

## v5 (2026-11-28, two runs each, of 37, with the new fct_points descriptions)

| v4 + descriptions | v5 + descriptions |
|---|---|
| 25, 25 | 26, 26 |

Target: pressure-02. It failed in all 4 runs, so the +1 is noise from other
cases, not the fix. The descriptions alone did not move it either (2 of 2
refused). With v5 the reason changed from "points are not ordered" to "points
are ordered, but the rally outcome needs shot data": the model does not join
rally_length with server_won_point. Not adopted.

## v6 (2026-12-04, two runs each)

| | v4 | v6 |
|---|---|---|
| Full eval, of 37 | 25, 25, 26, 24 | 31, 28 |
| matchup-01, 4 player fillers | 1 of 24 | 8 of 8 (+ 8 of 8 alone) |
| Held-out, of 8 | 5, 6 | 6, 6 |

Rewording matchup-01 instead ("do opponents win more points when {player}
uses them?") scored 3 of 8. v6 adopted into prompts.py ROUTING (D17).

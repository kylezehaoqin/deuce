# Deuce — working notes

Natural-language analytics agent over Jeff Sackmann's Match Charting Project data.
The Python package, dbt project and CLI are all `deuce`. The Postgres database
stays `tennis` -- it is named for the data, not the project, and renaming it
would mean re-ingesting 1.9M points for nothing.
Two stacked layers in one repo: a dbt/Dagster/Postgres warehouse, and a LangGraph
text-to-SQL agent on top of it. See README.md for the vision and the increment plan.

## Working agreement

**Kyle decides. Claude writes all the code** -- SQL and Python included. Kyle does
not write code by hand. His job is to make the judgment calls and to be able to
defend them out loud.

**Stop at every decision point.** A decision is a judgment call: grain, parser
rules, statistical controls, which features or metrics, anything shaping the
agent's behavior, and any tennis hypothesis (`lessons/hypotheses-tennis.md`).
For each one, present:

1. The question, in one sentence.
2. Two to four options, each with its cost.
3. **Evidence that was measured**, not reasoned. Run the query that makes the
   trade-off concrete (e.g. "77% of pairs have one match").
4. A recommendation, with the reason.

Then ask (AskUserQuestion), and build what he picks. Do not build past an open
decision. If he says "you decide", decide, and mark it `decided by Claude` in
the log so it is visible for review.

Not decisions, so just do them: ingest plumbing, boilerplate, staging models,
config, test harnesses, docs upkeep.

**Every decision goes in `lessons/decisions.md`**: the question, the options
rejected and why, who decided, the evidence, and one "say it out loud"
sentence. The rejected option is the content of an interview answer.

**Review still means pushback.** If a choice Kyle makes is wrong, say so with
the evidence before building it.

Two honesty rules on top:

- If a decision has no known answer, **say so explicitly** rather than dressing
  a gap up as a choice. `fct_shots` and `lessons/005` are both genuinely open.
- Never claim something works without running it. Prefer breaking a guard on
  purpose to confirm it fires — that's how `assert_rally_length_matches_oracle`
  was shown to have teeth.

## Commands

    make help              every target
    make up / down         Postgres + pgvector on :5434
    make db-init           apply sql/*.sql (idempotent)
    make ingest            matches + serve-direction stats (fast)
    make ingest-points     point-by-point files (178 MB, ~1.9M points, ~60s)
    make ingest-oracles    Sackmann's own aggregations — ground truth for our parser
    make status            ingest funnel + dead-letter count
    make demo PLAYER="…"   Increment 0 proof-of-life query
    make dbt-build         run + test all dbt models
    make investigate FILE=…  run a measurement harness from sql/investigations/
    make dagster           asset graph + run history at :3000
    make refresh           materialize the daily job (small sources + dbt)
    make backfill PARTITION=…  reload ONE points file; `make partitions` lists them
    make lint test         ruff + pytest
    uv run deuce prompt [--summary]  SYSTEM_PROMPT draft, section sizes, unwritten sections

A **Stop hook** (`.claude/settings.json` -> `scripts/doc_drift.py`) compares
the pytest count, dbt model/test counts and the latest D/E ids with README.md
and CLAUDE.md. On drift it blocks once: update the stale docs, then brief Kyle
in 3-5 lines. Retros: `docs/retro/` (public, GRAI) and `/0-retro-*.md` (private).

Ad-hoc SQL: `docker compose exec -T postgres psql -U tennis -d tennis -c "…"`
(Postgres down -> `make up`). Every dbt model -- stg_, int_ and marts -- lives in
schema `analytics_analytics`. One model plus downstream:
`uv run dbt build --profiles-dir dbt --project-dir dbt --select X+` -- the flags go
AFTER the subcommand (dbt 1.12).

Python is pinned to 3.12 (`.python-version`) — dbt-core and Dagster do not support
3.13+. Do not bump it to match a newer system Python.

## Conventions

- **Raw is TEXT.** `raw.*` mirrors the upstream CSVs with no casting. Casting,
  renaming and business rules belong in dbt. Never "fix" data in the loader.
- **Layers:** `stg_` = 1:1 with raw, clean/cast/rename only. `int_` = joins and
  logic, no aggregation. `fct_`/`mart_` = what the agent queries.
- **Migrations are forward-only.** A new table goes in a NEW numbered file in
  `sql/`, never appended to one already applied. Everything is
  `CREATE … IF NOT EXISTS` so Docker's init and `make db-init` run the same files.
  Comments in an old migration may be corrected; statements may not. (lesson 008)
- **Adding a source:** one `SourceSpec` in `src/deuce/ingest/sources.py`
  + one table in a new `sql/00N_*.sql`. `tests/test_sources.py` enforces that the
  two agree, across every migration file.
- **Oracle sources** (`stats_rally`, `stats_shot_types`, `stats_shot_direction`)
  are Sackmann's own aggregations, ingested like any source. The rule is not
  "no mart may read them" — it is **an oracle may not feed the mart whose parser
  it validates**. Reading `ShotTypes` for style features is fine until
  `fct_shots` exists; after that it is circular. Decide per mart and say so in
  the mart's description. (`docs/marts.md` §6)
- Column naming: `_at` timestamps, `is_` booleans, `_id` keys, snake_case.
- Ingest metadata columns are underscore-prefixed (`_run_id`, `_loaded_at`) so they
  never collide with an upstream column name.

## Verification discipline

- **Every parser claim gets diffed against an oracle**, and the agreement rate
  goes in a dbt test whose threshold sits just *under* the measured baseline — not
  at perfection. A test that fails on upstream noise gets muted, and a muted test
  is a green checkmark that means nothing. (lesson 004)
- **Parsed numbers carry provenance.** `parse_confidence` (high/medium/low by
  charting era) rides on every parsed row; the agent must disclose it rather than
  compare across eras silently.
- **Investigations change one thing at a time.** Use
  `sql/investigations/` — the harness is fixed, one CTE is the hypothesis. Testing
  two at once means you can't attribute the improvement (this already happened —
  `lessons/hypotheses-data.md` H10).
- **Write the prediction before running the query.** The gap between prediction
  and result is the signal; without it a surprising result just looks like a result.
- **Indexes are model config, never manual DDL.** `materialized='table'` drops and
  recreates on every build, so a hand-made index vanishes silently. Plain indexes
  go in the `indexes=[...]` config; partial indexes need a `post_hook` because
  that config has no WHERE clause. Both are asserted by
  `assert_indexes_exist.sql` -- an index is state dbt does not consider part of
  the model contract. (lesson 010, errors E11)
- **Measure an index, don't reason about it.** Selectivity says how many rows come
  back, not how much work it is. A partial index on a ~10% boolean beat a plain
  index on a 0.9%-selective column by 150x here, because heap fetches dominate.
  (errors E12)
- **Testing a disabled model's plumbing:** copy it to
  `dbt/models/marts/zz_tmp_<name>.sql` with `enabled=true` and a throwaway stub,
  `dbt run --select` it, query it, then delete the file AND
  `drop table analytics_analytics.zz_tmp_<name>`. Never commit it.

## Orchestration

`src/deuce/orchestration/` holds the Dagster layer: one asset per
ingest source, dbt models as assets via `dagster-dbt`, a stopped-by-default daily
schedule, and a volume-anomaly asset check per source. 25 assets, 83 checks.

**The seam is fragile by nature and guarded by tests.** The graph joins up only
because the asset key we derive (`raw/<table>`) equals the key dagster-dbt derives
for the matching dbt source. If that drifts, dbt models become graph roots, every
staleness signal silently lies, and `dbt build` still passes. See
`tests/test_orchestration.py`.

**Never put `from __future__ import annotations` in a module defining an asset
that takes `context`.** PEP 563 stringifies the annotation and Dagster inspects it
at runtime, producing an error that names the exact type you used. (errors E13)

Only the points source is partitioned -- by filename, because the six era files
are the real unit of independent reload. A partition key that is a fake date would
give the same UI affordance while reprocessing everything.

## Schema

`docs/schema.md` is the current *state*: physical layout with row counts, ER
diagrams for raw and marts, a layer flow diagram, grain statements for every
table, and the normalisation reasoning (raw breaks 1NF deliberately, marts break
3NF deliberately). `docs/marts.md` is the *plan*; this is what exists.

Both findings recorded there are now **fixed**: the `fct_serve_points` orphan is
dropped, and the fact tables are indexed via model config with
`assert_indexes_exist.sql` asserting they stay that way. The cited agent query
went from 384 ms / 90,482 buffers to 28 ms / 1,026. (lesson 010)

## What to trust

`docs/data-trust.md` tiers every fact in the warehouse: verified against an
external oracle (A), deductively exact (B), usable with a stated caveat (C), not
yet trustworthy (D), and absent from the source entirely. It also lists the
deductions that are defensible and the ones that are not.

**Read it before answering any analytical question**, and before writing the
agent's system prompt -- it is the grounding contract in prose form. An answer
inherits the lowest tier of its inputs.

## Mart design

`docs/marts.md` is the map: the grain ladder, every proposed mart with its grain
and what it unlocks, what is buildable today vs gated on the tokenizer, the build
order, and the open questions. Update it when a mart lands or an assumption
changes — a stale map is worse than none.

## Notes (personal reference + writing backlog)

`notes/` is Kyle's, and distinct from `lessons/`: lessons hold what happened *in
this repo* and why (written for an interviewer); notes hold the **transferable
concept**, plainly (written for future him). Lesson 010 is "we lost every index
and here's the story"; `notes/concepts.md` is "how Postgres indexes work".

- `notes/concepts.md` — reference, appended as concepts come up
- `notes/blog-backlog.md` — post seeds, each with a hook and evidence in hand

When a session produces a genuinely transferable concept or a finding with a
number attached, offer to append it. **Do not draft blog prose** — the posts are
his words; these files are raw material only.

## Lessons folder

`lessons/` documents *why* decisions were made, plus a running hypothesis log and
an error log. **Append to it as work happens** — a refuted hypothesis or a
diagnosed error is a first-class artifact here, not noise. Entries follow the
template in `lessons/README.md` and always include a "saying it out loud" section:
a ~60-second first-person explanation of the trade-off.

Log errors by *class*, not by fix. The fix is local; the class recurs.

## Landmines

- No SQL `--` comments inside `{{ config(...) }}`: Jinja fails with "invalid
  syntax for function call expression". Put the comment above the block.
- Column-level `dbt_utils.expression_is_true` prepends the column name: write
  `expression: "= 1"`, not `"match_swing = 1"`.
- Upstream `Gm#` is `'X'` or `'X (Y)'` depending on charting era; `TbSet` is
  `'1'/'0'` or `'True'/'False'`. Both are handled in `stg_points` — assume more of
  this kind of variance exists.
- **Charting conventions drifted.** The same parser is ~90% accurate on 2020s
  matches and ~55% pre-2010. Never quote a parsed statistic without its era.
- **The codebook is authoritative now.** `docs/mcp-notation.md` is transcribed
  from the Instructions tab of `MatchChart 0.3.2.xlsm` (the upstream spec). Don't
  re-derive a code from the data — look it up, then verify the *implementation*
  against an oracle. (errors E10)
- **Counting questions don't need a parser; identity questions do.** Rally length
  is one regex and ties a real tokenizer. Anything naming a *specific* shot needs
  ordered records -- shots alternate, so ordering is the only attribution, and
  crosscourt/DTL depends on the previous shot. (lesson 009)
- **Shot direction is OPTIONAL in the spec**, as is return depth. `fbh` is a valid
  rally. Any rate over directions has "shots with a direction charted" as its
  denominator, not "shots". Missingness correlates with charter experience and
  era, so it is not random.
- `7`/`8`/`9` are **service-return depth only**, not general shot depth.
- **19,687 points in the 2020s start with `c` (a let).** Any regex anchored at
  `^[0-9]` on a rally string silently matches nothing on those and leaves the whole
  rally intact. Use `^c*[0-9]`. Generally: when a regex "works", check what it
  silently declines to match. (lesson 005)
- 11 rows in the upstream matches files are field-shifted (missing both player-name
  fields). The loader rejects them on field count; they land in
  `raw.error_records`. Re-loading does not delete rows that *became* invalid —
  truncate and reload if a validation rule tightens.
- **ShotTypes roll-up rows lie**: `Gs` = F+B (no slices), `Sl` falls short of
  R+S in 8.3% of matches. Sum leaf rows. Serve direction `'T'` is uppercase.
- **`'0'` is valid in both game and tiebreak scores**, so tiebreak-ness is
  decided per game, not per point (errors E19). Use `is_tiebreak_game`.
- **`best_of` lies in 8 matches** (labelled 3, played 4–5 sets). Check it against
  sets played before using it to decide whether a match is over.
- `CASE … ELSE` swallows NULL. Tiebreak scores aren't standard game scores; guard
  them explicitly or every tiebreak point silently becomes `'ad'`. (errors E6)
- Never commit match data or the private career docs (`/0*.md`,
  `/tennis-questions.yml`) — both gitignored, **anchored to the repo root** because
  an unanchored `0*.md` also matches `lessons/001-*.md`. (errors E9)
  This repo is public.

## Open work

**State:** Increments 0 and 1 complete; Increment 2 in progress. `dbt build`
112 pass / 1 warn, pytest 81. All marts in `docs/schema.md` §1. Everything on
`main`, pushed to `github.com/kylezehaoqin/deuce`; CI runs lint, tests and
`dbt compile` on every push.

**The agent so far** (`src/deuce/agent/`): `llm.py` (Gemini Flash-Lite, D6;
`GOOGLE_API_KEY`, `LLM_MODEL` in `.env`) -> `graph.py` (`decide` returns
`{route, sql, reason}` in one structured call, D7 -> `run_sql` -> retry on
error, max 3) -> `sql_tools.py` (sqlglot one-statement check; runs as
`deuce_agent` with a server-side cursor, 200-row cap, E20). The role
(`sql/005_agent_role.sql`) can SELECT the marts only, read-only, 10 s.
Then the answer node (D19: paragraph + fields, every number checked by
`grounding.py`, one retry, then a warning). Not built: retrieval for
`semantic`/`hybrid` (Increment 3).

**Evals:** read `docs/evals.md` first -- the target audience (D10), the five
tests a question must pass, and templates x fillers (D12, 30 questions -> 72
cases via `src/deuce/evals/templates.py`). `evals/route_labels.yml` (Kyle's labels, D8);
`uv run python -u scripts/eval_routes.py` scores routing alone -- 12/16 on two
runs, an upper bound, every miss a refusal where sql was expected.
`scripts/probe_models.py` is the D6 model comparison. Run each eval twice: two
questions flip between runs at temperature 0.

Roadmap after the answer node: Increment 2.5 (D11) -- verifier, name
resolution, statistics, charts, clarify. T11 (behavioural momentum) is logged,
untested; it needs the statistics step. dim_players hand is a majority vote;
is_hand_ambiguous is true only on a tie (D13), hand_agreement shows the share.

**Where we left off (2026-11-28) -- read this first after a context clear.**

0. *2026-11-28: the two "column description" misses, measured (D15, D16).*
   direction-02 was refused CORRECTLY: no column held the target wing. Kyle
   chose tested columns: `to_opp_backhand_rate` (both hands applied) in
   mart_player_style and mart_matchup, hand moved to `int_player_hand`. Now
   sql in 6 of 8 runs. pressure-02: descriptions on fct_points added, and v5
   (rule 4 + "points are ordered") tested -- still refused 0 of 6; v4 kept.
   Next lever for it is the model (D6 re-run), not more wording.
   2026-12-04 (D17): rule 9 (advice questions are sql when the patterns are
   in the tables) fixed matchup-01, 1 of 24 -> 8 of 8; full eval 31, 28;
   held-out 8 of 10 with two new advice questions. `--heldout` scores it.
   2026-12-16 (D18): D6 CLOSED -- Flash-Lite is the baseline. Free full Flash
   is capped at 20 calls/day; on the 22 cases it scored it differed from
   Lite only on pressure-02 (Flash 3/3 sql, Lite 0/11): a model-limited miss.
   2026-12-16 (D19): `<grounding>` written. An answer is a paragraph + fields
   (claim, numbers, n, filters, caveats); `grounding.py` checks every number
   against rows + SQL + the queried tables' descriptions; a failure retries
   once, then ships with a warning. The answer node is in graph.py
   (`answer=`, `tables=`). E21: psycopg's Decimal was invisible to the check.

1. *Routing wording is exhausted as a lever.* v1-v3 (`evals/routing_variants/`,
   results in its README) did not beat v0; all within noise (v0 scored 21-26
   of 37 on the SAME text). v4 = v0 + the data date range (1960 to Sept 2026)
   scored 25, 25 (v0's level) and is now `ROUTING` in prompts.py. The stable misses need
   other fixes: name resolution (absent players), reword matchup-01 (its
   "exploit" clause reads as tactical advice), column descriptions
   (pressure-02: points are ordered by point_number; direction-02: direction +
   handedness gives the target wing).
2. *D14 decided: the tokenizer is Python* (a Dagster asset), hitter and
   tactical direction in a dbt `int_` model, verified against Sackmann's
   per-match oracles plus one local diff against the Rust parser at
   `~/dev/projects/match-sequence-parser/code/tennis_parser` (builds now; its
   English tactical words are wrong, and it drops unknown codes silently).
   The tokenizer must raise on an unknown code. Not started.
3. *Session runs Claude Code 2.1.299 as a background daemon session.* `/exit`
   only detaches. Restart: `kill <pid>`, then `claude --resume <session-id>`.

Next, in order: the answer eval (must_state, on the new node); `<style>`
(number formatting) and `<data_contract>` (where caveats come from); then
build the D14 tokenizer -> `fct_shots`.

Decisions waiting for Kyle, in priority order (Claude builds once decided):

- **The SYSTEM_PROMPT sections** (`src/deuce/agent/prompts.py`). `<routing>`
  (D8, D17) and `<grounding>` (D19) are written. Next: `<style>`,
  `<data_contract>`, `<role>`, `<refusal>`.
  `docs/data-trust.md` is the grounding contract.
- **`dbt/models/marts/fct_shots.sql`** -- where the tokenizer lives (Python in
  `ingest/`, SQL in dbt, or the Rust parser as an oracle for one of those).
  Lesson 009. Unblocks the tactical direction mapping, serve+1, T6, T7, and
  three questions D8 routes to refuse or a partial answer.

Mine, queued:

- Column descriptions: 42% of mart columns have one (136 of 320), and the
  agent writes SQL from them. Measured on 2026-11-28: a description did not
  beat a routing rule (pressure-02), so expect them to help SQL more than
  routing.
- The pgvector leg (`emb_player_style`) and the T9 retrodiction eval over
  `mart_matchup` -- see `docs/marts.md`.

Done, for reference: all four queued marts are built (`mart_rally_shape`,
`mart_pressure_index` D1/D2, `mart_player_style` D3/D4, `mart_matchup` D5);
the three lesson 005 corrections are applied (errors E14, E15).

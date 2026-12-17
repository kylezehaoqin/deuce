"""The answer shape and the grounding check (D19).

An answer is a paragraph for the reader plus the fields behind it: the claim,
every number with its column, n, the filters, the caveats. The fields are what
make an answer checkable without a second model.

The check is code. A number passes if it rounds to a value in the evidence
the model saw, at the precision it was written with:

- a cell of the result rows (or that cell x 100, for a rate shown as a %),
- a number in the SQL (a filter, a limit),
- a number in the description of a table the SQL reads, or of its columns
  (a threshold such as "under 20 is thin").

Measured on 36 answers (D19): a rows-only check raised 13 flags and every one
came from the SQL (8) or a description (5) -- a check that cries wolf is
ignored, so those sources are evidence too. A paragraph number missing from
the fields is only a WARNING: it is still checked against the evidence, and
16 of 36 correct answers left a year or a threshold out of the fields.

What the check cannot see: a correct number from the wrong query, a thin cell
reported as a general claim, a missing caveat. It proves numbers come from the
evidence, not that the answer is right -- that is the verifier's job (D11).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from decimal import Decimal

import sqlglot
from pydantic import BaseModel, Field
from sqlglot import exp

from deuce.agent.schema_context import Table
from deuce.agent.sql_tools import QueryResult


class Number(BaseModel):
    written: str = Field(
        description="The number exactly as the paragraph writes it, e.g. '4.5%' or '10,321'."
    )
    column: str = Field(description="The result column it comes from.")
    meaning: str = Field(description="What it measures, in a few words.")


class Answer(BaseModel):
    claim: str = Field(description="The main finding, in one sentence.")
    numbers: list[Number] = Field(description="Every number the paragraph states.")
    n: int | None = Field(description="The sample size behind the main number.")
    filters: list[str] = Field(
        description="The scope the query used: players, surface, years, court side."
    )
    caveats: list[str] = Field(
        description="Limits a careful reader must know: era, thin sample, missing "
        "data, what the data cannot say."
    )
    paragraph: str = Field(
        description="2-4 sentences for a tennis-literate reader. Use only the "
        "numbers listed in `numbers`."
    )


# 10,321 | 4.5% | -0.025 | 2024 | the 3.6 of "3.6x". Not inside an identifier
# (r2, p1_games_won), and not the tail of another number.
_NUMBER = re.compile(r"(?<![\w.])-?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?%?")


def numbers_in(text: str) -> list[str]:
    return _NUMBER.findall(text)


def _value(written: str) -> float:
    return float(written.rstrip("%").replace(",", ""))


def _decimals(written: str) -> int:
    plain = written.rstrip("%").replace(",", "")
    return len(plain.split(".")[1]) if "." in plain else 0


def matches(written: str, values: list[float]) -> bool:
    """True if `written` rounds to some value, or to it x 100 or / 100."""
    v = _value(written)
    tolerance = 0.5 * 10 ** -_decimals(written) + 1e-9
    return any(abs(v - c) <= tolerance for x in values for c in (x, x * 100, x / 100))


def tables_in(sql: str, known: list[Table] | None = None) -> set[str]:
    """Bare names of the tables the SQL reads (CTE names excluded).

    The SQL already ran, so it is valid Postgres; if sqlglot still cannot parse
    it, fall back to the known table names that appear in the text. A parser
    gap must not block an answer.
    """
    try:
        tree = sqlglot.parse_one(sql, read="postgres")
    except sqlglot.errors.ParseError:
        return {t.name for t in known or [] if re.search(rf"\b{t.name}\b", sql)}
    ctes = {c.alias_or_name for c in tree.find_all(exp.CTE)}
    return {t.name for t in tree.find_all(exp.Table)} - ctes


def evidence(result: QueryResult, tables: list[Table]) -> list[float]:
    """Every number the model saw: result cells, the SQL, queried descriptions."""
    # Decimal too: Postgres numeric arrives as Decimal (every rate in the marts).
    values = [
        float(v)
        for row in result.rows
        for v in row
        if isinstance(v, int | float | Decimal) and not isinstance(v, bool)
    ]
    # Text cells carry numbers too: a bucket label like '10+'.
    texts = [v for row in result.rows for v in row if isinstance(v, str)]
    texts.append(result.sql)
    read = tables_in(result.sql, tables)
    for t in tables:
        if t.name in read:
            texts.append(t.description)
            texts.extend(c.description for c in t.columns)
    values.extend(_value(w) for text in texts for w in numbers_in(text))
    return values


@dataclass
class GroundingReport:
    unsupported_fields: list[str] = field(default_factory=list)
    unsupported_paragraph: list[str] = field(default_factory=list)
    paragraph_not_in_fields: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        """Every number traces to the evidence. Drift is a warning, not a failure."""
        return not (self.unsupported_fields or self.unsupported_paragraph)

    @property
    def unsupported(self) -> list[str]:
        return list(dict.fromkeys(self.unsupported_fields + self.unsupported_paragraph))


def check_answer(answer: Answer, result: QueryResult, tables: list[Table]) -> GroundingReport:
    known = evidence(result, tables)
    field_numbers = [w for n in answer.numbers for w in numbers_in(n.written)]
    paragraph = numbers_in(answer.paragraph)
    field_values = [_value(w) for w in field_numbers]
    return GroundingReport(
        unsupported_fields=[w for w in field_numbers if not matches(w, known)],
        unsupported_paragraph=[w for w in paragraph if not matches(w, known)],
        paragraph_not_in_fields=[w for w in paragraph if not matches(w, field_values)],
    )


def format_answer(answer: Answer, report: GroundingReport) -> str:
    """The paragraph a reader sees, with a visible warning if the check failed."""
    if report.ok:
        return answer.paragraph
    missing = ", ".join(report.unsupported)
    return f"{answer.paragraph}\n\nWarning -- not found in the evidence: {missing}"

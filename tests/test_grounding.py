"""The grounding check (D19): every number must come from the evidence the model saw."""

from __future__ import annotations

from deuce.agent.grounding import (
    Answer,
    Number,
    check_answer,
    format_answer,
    matches,
    numbers_in,
    tables_in,
)
from deuce.agent.schema_context import Column, Table
from deuce.agent.sql_tools import QueryResult

SQL = (
    "select server_name, serves_with_direction, body_share "
    "from analytics_analytics.mart_serve_patterns where serves_with_direction >= 50 limit 10"
)
RESULT = QueryResult(
    sql=SQL,
    columns=["server_name", "serves_with_direction", "body_share"],
    rows=[("Daniil Medvedev", 10321, 0.0452), ("Carlos Alcaraz", 8096, 0.1606)],
)
TABLES = [
    Table(
        "mart_serve_patterns",
        "analytics_analytics",
        "Serve patterns.",
        [Column("serves", "bigint", "Cells under 20 serves are thin.")],
    ),
    Table("mart_rally_shape", "analytics_analytics", "Do not trust r2 below 0.3.", []),
]


def answer(paragraph: str, *written: str) -> Answer:
    return Answer(
        claim="c",
        numbers=[Number(written=w, column="x", meaning="m") for w in written],
        n=None,
        filters=[],
        caveats=[],
        paragraph=paragraph,
    )


def test_rounding_and_percent_forms_match_a_cell():
    cells = [10321.0, 0.0452]
    for written in ["4.5%", "0.045", "10,321", "10321"]:
        assert matches(written, cells), written


def test_invented_and_derived_numbers_do_not_match():
    cells = [10321.0, 0.0452, 0.1606]
    for written in ["4.6%", "12.0%", "3.6"]:
        assert not matches(written, cells), written


def test_numbers_in_keeps_separators_and_percent():
    text = "Medvedev: 4.5% of 10,321 serves in 2024, a 3.6x gap."
    assert numbers_in(text) == ["4.5%", "10,321", "2024", "3.6"]


def test_tables_in_reads_the_tables_the_sql_names():
    assert tables_in(SQL) == {"mart_serve_patterns"}
    with_cte = "with x as (select * from analytics_analytics.fct_points) select * from x"
    assert tables_in(with_cte) == {"fct_points"}


def test_tables_in_falls_back_to_names_when_sqlglot_cannot_parse():
    assert tables_in("select ??? from mart_serve_patterns", TABLES) == {"mart_serve_patterns"}


def test_decimal_cells_count_as_evidence():
    # Postgres numeric comes back as Decimal. A check that reads only int and
    # float passed every scripted test and failed 2 of 3 real answers.
    from decimal import Decimal

    result = QueryResult(
        sql="select 1", columns=["n", "rate"], rows=[(Decimal("14757"), Decimal("0.4929"))]
    )
    a = answer("Medvedev: 0.4929 of 14757 drives.", "0.4929", "14757")
    assert check_answer(a, result, TABLES).ok


def test_a_grounded_answer_passes():
    a = answer("Medvedev serves 4.5% to the body on 10,321 serves.", "4.5%", "10,321")
    assert check_answer(a, RESULT, TABLES).ok


def test_an_invented_number_fails_in_fields_and_paragraph():
    a = answer("Medvedev serves 6.2% to the body.", "6.2%")
    report = check_answer(a, RESULT, TABLES)
    assert not report.ok
    assert report.unsupported_fields == ["6.2%"]
    assert report.unsupported_paragraph == ["6.2%"]


def test_numbers_from_the_sql_pass():
    a = answer("Servers with at least 50 directed serves; top 10 shown.", "50", "10")
    assert check_answer(a, RESULT, TABLES).ok


def test_a_threshold_from_a_queried_table_description_passes():
    a = answer("Cells under 20 serves are thin.", "20")
    assert check_answer(a, RESULT, TABLES).ok


def test_a_description_number_from_a_table_not_queried_fails():
    # 0.3 appears only in mart_rally_shape's description; the SQL never reads it.
    a = answer("An r2 below 0.3 is meaningless.", "0.3")
    assert not check_answer(a, RESULT, TABLES).ok


def test_a_paragraph_number_missing_from_the_fields_is_a_warning_only():
    a = answer("Medvedev serves 4.5% to the body on 10,321 serves.", "4.5%")
    report = check_answer(a, RESULT, TABLES)
    assert report.paragraph_not_in_fields == ["10,321"]
    assert report.ok


def test_format_answer_shows_the_unsupported_numbers():
    a = answer("Medvedev serves 6.2% to the body.", "6.2%")
    text = format_answer(a, check_answer(a, RESULT, TABLES))
    assert text.endswith("Warning -- not found in the evidence: 6.2%")


def test_an_invented_year_fails_and_a_year_in_the_sql_passes():
    invented = answer("In 2019 Medvedev served 4.5% to the body.", "2019", "4.5%")
    assert not check_answer(invented, RESULT, TABLES).ok
    sql_2024 = QueryResult(
        sql=SQL.replace("limit 10", "and season = 2024 limit 10"),
        columns=RESULT.columns,
        rows=RESULT.rows,
    )
    from_sql = answer("In 2024 Medvedev served 4.5% to the body.", "2024", "4.5%")
    assert check_answer(from_sql, sql_2024, TABLES).ok

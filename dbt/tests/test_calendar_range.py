"""The proofs give a date or timestamp that is read the years 1 to 9999. Under dbt nothing
checks that, and DuckDB's own dates go further, so without a test that states the range the
model's tests run (#6860, F686)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import yaml

import sverify_dbt
from sverify_dbt.mapping import calendar_test
from test_unchecked_assumptions import _check

DATES = ("date '0001-01-01'", "date '9999-12-31'")
TIMES = ("timestamp '0001-01-01 00:00:00'", "timestamp '9999-12-31 23:59:59.999999'")
RANGE = "dbt_utils.accepted_range"
NOTE = "lie in the years 1 to 9999"


def _range(lo: str | None, hi: str | None, **more: Any) -> dict[str, Any]:
    given = {"min_value": lo, "max_value": hi}
    return {RANGE: {"arguments": {k: v for k, v in given.items() if v is not None}, **more}}


#: `dbt_utils.accepted_range` as its macro has it, so that a build needs no download.
_UTILS = {
    "packages.yml": "packages:\n  - local: dbt_packages/dbt_utils\n",
    "dbt_packages/dbt_utils/dbt_project.yml": "name: dbt_utils\nconfig-version: 2\n",
    "dbt_packages/dbt_utils/macros/accepted_range.sql": """\
{% test accepted_range(model, column_name, min_value=none, max_value=none, inclusive=true) %}
select * from {{ model }} where not (1 = 1
{%- if min_value is not none %} and {{ column_name }} >{{ "=" if inclusive }} {{ min_value }}
{%- endif %}
{%- if max_value is not none %} and {{ column_name }} <{{ "=" if inclusive }} {{ max_value }}
{%- endif %})
{% endtest %}
""",
}


def _files(
    dtype: str, sql: str, on_source: list, on_model: dict[str, list], **more: str
) -> dict[str, str]:
    """One model `m` over the source `raw.o (id, d)`."""
    source = {
        "name": "raw",
        "schema": "main",
        "tables": [
            {
                "name": "o",
                "columns": [
                    {"name": "id", "data_type": "integer", "data_tests": ["not_null"]},
                    {"name": "d", "data_type": dtype, "data_tests": ["not_null", *on_source]},
                ],
            }
        ],
    }
    model = {"name": "m", "columns": [{"name": c, "data_tests": t} for c, t in on_model.items()]}
    return {
        **_UTILS,
        "models/_sources.yml": yaml.safe_dump({"version": 2, "sources": [source]}),
        "models/_models.yml": yaml.safe_dump({"version": 2, "models": [model]}),
        "models/m.sql": sql,
        **more,
    }


def _build(root: Path, dtype: str, value: str) -> dict[str, str]:
    """`dbt build`'s status per test, by the name of its node, with one row in `raw.o`."""
    import json

    import duckdb
    from dbt.cli.main import dbtRunner

    [db] = root.glob("*.duckdb") or [root / "tiny.duckdb"]
    con = duckdb.connect(str(db))
    con.execute(f"create or replace table o as select 1 as id, cast({value} as {dtype}) as d")
    con.close()
    dbtRunner().invoke(["build", "--project-dir", str(root), "--profiles-dir", str(root), "-q"])
    ran = json.loads((root / "target" / "run_results.json").read_text())["results"]
    return {r["unique_id"].split(".")[2]: r["status"] for r in ran}


PAST = {
    "date": ("date '9999-12-31' + 1", "date '0044-03-15 (BC)'", "date 'infinity'"),
    "timestamp": (
        "timestamp '9999-12-31 00:00:00' + interval 1 day",
        "timestamp '0044-03-15 (BC) 00:00:00'",
        "timestamp 'infinity'",
    ),
}
#: Each value with a test it breaks: the bound it is past, or `not_null` of the year, which
#: DuckDB has none of for an infinite date.
CASES = [
    pytest.param(dtype, sql, "d", test, value, id=f"{dtype}-{name}")
    for dtype, (lo, hi) in (("date", DATES), ("timestamp", TIMES))
    for name, value, sql, test in (
        ("past", PAST[dtype][0], "select id, d from", _range(None, hi)),
        ("before", PAST[dtype][1], "select id, d from", _range(lo, None)),
        ("infinite", PAST[dtype][2], "select id, d from", _range(None, hi)),
        ("infinite-year", PAST[dtype][2], "select id, year(d) as d from", "not_null"),
    )
]


@pytest.mark.parametrize(("dtype", "sql", "column", "test", "value"), CASES)
def test_a_test_that_a_date_outside_the_calendar_breaks_is_kept(
    make_project, dtype: str, sql: str, column: str, test: Any, value: str
) -> None:
    """The proof holds of every date sverify knows, and dbt fails the test on the row. With
    the offered test on the source the model's test may be skipped, and the source's fails."""
    sql += " {{ source('raw', 'o') }}\n"
    root = make_project(_files(dtype, sql, [], {column: [test]}))
    m = sverify_dbt.check(root, counterexamples=0)["m"]
    [t] = m.tests
    assert (t.status, t.skippable) == ("proved", False), t.why
    [note] = [n for n in m.notes if NOTE in n]
    assert "d of source('raw', 'o')" in note
    offered = yaml.safe_load(note.split("removes that: ")[1])
    ran = _build(root, dtype, value)
    [name] = [n for n in ran if n.endswith("_m_d") or "_m_d_" in n]
    assert ran[name] == "fail"

    files = _files(dtype, sql, [offered], {column: [test]})
    (root / "models/_sources.yml").write_text(files["models/_sources.yml"])
    from conftest import dbt

    dbt(root, "compile")
    m = sverify_dbt.check(root, counterexamples=0)["m"]
    assert [(t.status, t.skippable) for t in m.tests] == [("proved", True)]
    assert not any(NOTE in n for n in m.notes)
    ran = _build(root, dtype, value)
    assert [s for n, s in ran.items() if "source_accepted_range" in n] == ["fail"]
    assert ran["m"] == "skipped"


def test_a_date_that_a_model_upstream_computes_past_the_calendar(make_project) -> None:
    """`up` may give a date past 9999, so its reader's tests run until a test on `up` states
    the range, whatever the source's tests say."""
    up = "select id, max(d) as d from {{ source('raw', 'o') }} group by id\n"
    files = _files(
        "date", "select id, d from {{ ref('up') }}\n", [_range(*DATES)], {"d": [_range(*DATES)]}
    )
    files["models/up.sql"] = up
    m = sverify_dbt.check(make_project(files), counterexamples=0)["m"]
    assert [(t.status, t.skippable) for t in m.tests] == [("proved", False)]
    assert any("d of ref('up')" in n for n in m.notes)

    files["models/_up.yml"] = yaml.safe_dump(
        {
            "version": 2,
            "models": [{"name": "up", "columns": [{"name": "d", "data_tests": [_range(*DATES)]}]}],
        }
    )
    res = sverify_dbt.check(make_project(files), counterexamples=0)
    assert [t.skippable for n in ("up", "m") for t in res[n].tests] == [True, True]


def _one(root: Path, on_d: list, *, columns: dict[str, str], sql: str, adapter: str) -> Any:
    source = [("id", "not_null"), *(("d", t) for t in on_d)]
    tests: list[tuple[str, str | None, dict[str, Any]]] = [
        (t, c, {}) if isinstance(t, str) else (next(iter(t)), c, t[next(iter(t))]["arguments"])
        for c, t in source
    ]
    return _check(root, adapter, columns, sql, tests, [("not_null", "id", {})])["m"]


@pytest.mark.parametrize("adapter", ["duckdb", "spark"])
@pytest.mark.parametrize(
    ("on_d", "skippable"),
    [
        ([], False),
        ([_range(*DATES)], True),
        ([_range("'2000-01-01'", "current_date")], True),
        ([_range(None, DATES[1])], False),
        ([_range(DATES[0], None)], False),
        ([_range(DATES[0], "date '10000-01-01'")], False),
        ([_range(DATES[0], "'infinity'")], False),
        ([_range("cast('0001-01-01' as int)", "cast('9999-12-31' as int)")], False),
        ([_range("2000-01-01", "2030-01-01")], False),  # numbers, by SQL's reading
        ([_range("'20000101'", "'2030-13-01'")], False),
        (["not_null"], False),
    ],
)
def test_the_range_is_what_a_test_states(
    tmp_path: Path, adapter: str, on_d: list, skippable: bool
) -> None:
    m = _one(
        tmp_path,
        on_d,
        columns={"id": "bigint", "d": "date"},
        sql="select id, d from o",
        adapter=adapter,
    )
    assert [(t.status, t.skippable) for t in m.tests] == [("proved", skippable)]
    assert any(NOTE in n for n in m.notes) != skippable


@pytest.mark.parametrize(
    ("dtype", "sql", "skippable"),
    [
        ("date", "select id from o", True),
        ("date", "select id from o where D > date '2020-01-01'", False),
        ("date", "select * from o", False),
        ("date", "select count(*) as id from o", True),
        ("bigint", "select id, d from o", True),
        ("time", "select id, d from o", True),
        ("timestamp", "select id, d from o", False),
        ("date[]", "select id, d from o", False),
    ],
)
def test_only_a_date_that_the_model_uses_counts(
    tmp_path: Path, dtype: str, sql: str, skippable: bool
) -> None:
    m = _one(tmp_path, [], columns={"id": "bigint", "d": dtype}, sql=sql, adapter="duckdb")
    assert m.refused is None
    assert [(t.status, t.skippable) for t in m.tests] == [("proved", skippable)]
    if dtype == "date[]":
        assert any("No test of dbt's packages states it" in n for n in m.notes)


def test_a_filtered_or_warning_range_does_not_count() -> None:
    from sverify_dbt.manifest import Test
    from sverify_dbt.mapping import in_calendar

    def of(**more: Any) -> bool:
        kwargs = {"min_value": DATES[0], "max_value": DATES[1], **more.pop("kwargs", {})}
        t = Test(
            unique_id="t", name="t", kind=RANGE, kwargs=kwargs, on="s", column="d", depends_on=[]
        )
        for k, v in more.items():
            object.__setattr__(t, k, v)
        return in_calendar(t)

    assert of()
    assert not of(where="id > 1")
    assert not of(kwargs={"group_by": "id"})
    assert not of(kind="mine.accepted_range")


@pytest.mark.parametrize(("kind", "bounds"), [("date", DATES), ("timestamp", TIMES)])
def test_the_offered_test_is_yaml_and_counts(kind: str, bounds: tuple[str, str]) -> None:
    [(name, given)] = yaml.safe_load(calendar_test(kind)).items()
    assert (name, tuple(given["arguments"].values())) == (RANGE, bounds)


@pytest.mark.parametrize(
    ("value", "status"),
    [("timestamp_ns '2020-01-01 00:00:00.123456789'", "pass"), ("'infinity'", "fail")],
)
def test_the_offered_test_runs_on_nanoseconds(make_project, value: str, status: str) -> None:
    """DuckDB raises where a `TIMESTAMP_NS` is compared with the year 9999."""
    sql = "select id, d from {{ source('raw', 'o') }}\n"
    on_m = {"id": ["not_null"]}
    root = make_project(_files("timestamp_ns", sql, [], on_m))
    [note] = [n for n in sverify_dbt.check(root, counterexamples=0)["m"].notes if NOTE in n]
    offered = yaml.safe_load(note.split("removes that: ")[1])
    root = make_project(_files("timestamp_ns", sql, [offered], on_m))
    assert [t.skippable for t in sverify_dbt.check(root, counterexamples=0)["m"].tests] == [True]
    ran = _build(root, "timestamp_ns", value)
    assert [s for n, s in ran.items() if "source_accepted_range" in n] == [status]

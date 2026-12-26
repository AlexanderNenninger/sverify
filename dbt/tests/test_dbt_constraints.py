"""dbt_constraints' primary_key, unique_key and foreign_key (#3194), against
the package's own test SQL (`tests/dbt_constraints`, the 1.0.10 macros)."""

from __future__ import annotations

import itertools
import json
import textwrap
from pathlib import Path

import duckdb
import pytest
import sverify as sv

import sverify_dbt
from sverify_dbt import mapping
from sverify_dbt.manifest import Test, load

PACKAGE = Path(__file__).parent / "dbt_constraints"

SOURCES = """\
version: 2
sources:
  - name: raw
    schema: main
    tables:
      - name: keys
        columns:
          - {name: a, data_type: integer}
          - {name: b, data_type: integer}
      - name: parents
        columns:
          - {name: p, data_type: integer}
          - {name: q, data_type: integer}
"""

KEYS = """\
version: 2
models:
  - name: keys
    columns:
      - name: a
        data_tests:
          - dbt_constraints.primary_key
          - dbt_constraints.unique_key
          - dbt_constraints.foreign_key: {arguments: {to: ref('parents'), field: p}}
    data_tests:
      - dbt_constraints.primary_key: {arguments: {column_names: [a, b]}}
      - dbt_constraints.unique_key: {arguments: {column_names: [a, b]}}
      - dbt_constraints.foreign_key:
          arguments:
            fk_column_names: [a, b]
            pk_table_name: ref('parents')
            pk_column_names: [p, q]
"""


def _project(make_project, files: dict[str, str]) -> Path:
    """A project with the package installed, compiled."""
    package = {
        f"dbt_packages/dbt_constraints/{f.relative_to(PACKAGE)}": f.read_text(encoding="utf-8")
        for f in PACKAGE.rglob("*")
        if f.is_file()
    }
    # Installed as `dbt deps` installs a local package, so compile finds it.
    package["packages.yml"] = f"packages:\n  - local: {PACKAGE}\n"
    return make_project({**package, **files})


@pytest.fixture
def keys(make_project) -> Path:
    return _project(
        make_project,
        {
            "models/_sources.yml": SOURCES,
            "models/_models.yml": KEYS,
            "models/keys.sql": "select a, b from {{ source('raw', 'keys') }}\n",
            "models/parents.sql": "select p, q from {{ source('raw', 'parents') }}\n",
        },
    )


def _tables(width: int) -> list[list[tuple]]:
    """Every table of up to three rows over NULL, 1 and 2, as multisets."""
    values = list(itertools.product([None, 1, 2], repeat=width))
    tables = (itertools.combinations_with_replacement(values, n) for n in range(4))
    return [list(rows) for each in tables for rows in each]


def _holds(
    con: duckdb.DuckDBPyConnection, cond: object, rows: list[dict], parents: list[dict]
) -> bool:
    if isinstance(cond, str):
        row = con.execute(f"select count(*) from main.keys where ({cond}) is not true").fetchone()
        return row is not None and row[0] == 0
    # sverify's own count of the rows that break a key or a foreign key.
    return not cond._violating(rows, lambda v: v, lambda _: parents)  # type: ignore[attr-defined]


def test_each_mapping_agrees_with_the_packages_sql(keys: Path) -> None:
    """On every small table, with NULLs and duplicate keys, a package test
    finds no rows exactly when its mapped conditions hold, on either side."""
    project = load(keys)
    compiled = json.loads((keys / "target" / "manifest.json").read_text())["nodes"]
    tests = [t for t in project.tests.values() if (t.kind or "").startswith("dbt_constraints.")]
    assert len(tests) == 6
    table_of = {"model.tiny.parents": "parents"}.get
    con = duckdb.connect()
    con.execute("attach ':memory:' as tiny; use tiny")
    con.execute("create table main.keys (a integer, b integer)")
    con.execute("create table main.parents (p integer, q integer)")
    con.execute("insert into main.parents values (1, 1), (2, NULL)")
    parents = [{"p": 1, "q": 1}, {"p": 2, "q": None}]
    checked = 0
    for data in _tables(2):
        con.execute("delete from main.keys")
        if data:
            con.executemany("insert into main.keys values (?, ?)", data)
        rows = [{"a": a, "b": b} for a, b in data]
        for t in tests:
            found = con.execute(f"select count(*) from ({compiled[t.unique_id]['compiled_code']})")
            passes = found.fetchone() == (0,)
            for side in ("requires", "ensures"):
                got = mapping.test_conditions(t, side=side, table_of=table_of)
                if not got.conditions:
                    assert t.kind == "dbt_constraints.foreign_key" and side == "ensures"
                    continue
                holds = all(_holds(con, c, rows, parents) for c in got.conditions)
                assert holds == passes, (t.short, side, data)
                checked += 1
    assert checked > 2000


def test_the_mappings(keys: Path) -> None:
    by_label = {t.short: t for t in load(keys).tests.values()}
    table_of = {"model.tiny.parents": "parents"}.get

    def conds(label: str) -> list:
        return mapping.test_conditions(
            by_label[label], side="requires", table_of=table_of
        ).conditions

    assert conds("dbt_constraints.primary_key(a)") == ["a IS NOT NULL", sv.unique("a")]
    assert conds("dbt_constraints.primary_key(a, b)") == [
        "a IS NOT NULL",
        "b IS NOT NULL",
        sv.unique("a", "b"),
    ]
    # The package groups by the key, so NULLs are one key, as in sv.unique: no
    # not_null test is needed to assume it.
    assert conds("dbt_constraints.unique_key(a)") == [sv.unique("a")]
    assert conds("dbt_constraints.unique_key(a, b)") == [sv.unique("a", "b")]
    assert conds("dbt_constraints.foreign_key(a)") == [sv.references("a", to=("parents", "p"))]
    fk = next(t for t in by_label.values() if t.kwargs.get("fk_column_names"))
    got = mapping.test_conditions(fk, side="requires", table_of=table_of).conditions
    assert got == [sv.references("a", "b", to=("parents", ["p", "q"]))]
    ensures = mapping.test_conditions(fk, side="ensures", table_of=table_of)
    assert not ensures.conditions and "foreign keys" in (ensures.reason or "")


def test_check_proves_and_assumes_them(make_project) -> None:
    """A model's keys are proved, and an input's `unique_key` is a
    precondition that proves `unique` downstream; a foreign key on a model's
    result stays dbt's, as `relationships` does."""
    sources = """\
    version: 2
    sources:
      - name: raw
        schema: main
        tables:
          - name: regions
            columns:
              - {name: r, data_type: integer, data_tests: [dbt_constraints.primary_key]}
          - name: nations
            columns:
              - {name: n, data_type: integer, data_tests: [dbt_constraints.unique_key]}
              - name: r
                data_type: integer
                data_tests:
                  - dbt_constraints.foreign_key:
                      arguments: {to: "source('raw', 'regions')", field: r}
    """
    models = """\
    version: 2
    models:
      - name: nation_ids
        columns:
          - name: n
            data_tests: [unique, dbt_constraints.primary_key]
      - name: region_ids
        columns:
          - name: r
            data_tests:
              - dbt_constraints.unique_key
              - dbt_constraints.foreign_key:
                  arguments: {to: "source('raw', 'regions')", field: r}
    """
    root = _project(
        make_project,
        {
            "models/_sources.yml": textwrap.dedent(sources),
            "models/_models.yml": textwrap.dedent(models),
            "models/nation_ids.sql": (
                "select n from {{ source('raw', 'nations') }} where n is not null\n"
            ),
            "models/region_ids.sql": (
                "select n.r from {{ source('raw', 'nations') }} n\n"
                "join {{ source('raw', 'regions') }} g on n.r = g.r\n"
                "group by n.r\n"
            ),
        },
    )
    res = sverify_dbt.check(root, counterexamples=0)
    nations = {t.label: t.status for t in res["nation_ids"].tests}
    assert nations == {"unique(n)": "proved", "dbt_constraints.primary_key(n)": "proved"}
    regions = {t.label: (t.status, t.why) for t in res["region_ids"].tests}
    assert regions["dbt_constraints.unique_key(r)"][0] == "proved"
    status, why = regions["dbt_constraints.foreign_key(r)"]
    assert status == "not_checked" and "foreign keys" in (why or "")
    assert "no mapping" not in str(res)
    assert res["region_ids"].not_assumed == []


@pytest.mark.parametrize("kind", ["relationships", "dbt_constraints.foreign_key"])
def test_a_foreign_key_with_a_where_is_not_assumed(kind: str) -> None:
    """The test checks only the rows its `where` keeps; sv.references would
    claim every row."""
    test = Test(
        "test.p.r",
        "r",
        kind,
        {"to": "ref('o')", "field": "id"},
        "model.p.i",
        "oid",
        ["model.p.o", "model.p.i"],
        where="oid > 0",
        parent="model.p.o",
    )
    got = mapping.test_conditions(test, side="requires", table_of={"model.p.o": "o"}.get)
    assert not got.conditions and "where" in (got.reason or "")

"""The odd tables of the random tests (`sverify_dev.untidy`)."""

import json
import random

import duckdb
import pytest

from sverify_dev import untidy


def test_every_table_drawn_is_stored():
    """DuckDB takes each, a finding's record gives it back, and its rows meet what it states."""
    con, types = duckdb.connect(), set()
    for seed in range(400):
        table = untidy.draw(random.Random(seed))
        name = untidy.quoted(table.name)
        table.create(con, table.rows)
        assert con.execute(f"SELECT count(*) FROM {name}").fetchall() == [(len(table.rows),)]
        for condition in table.requires():
            assert con.execute(f"SELECT * FROM {name} WHERE NOT ({condition})").fetchall() == []
        assert untidy.Table.read(json.loads(json.dumps(table.record()))) == table
        types.update(sql for _, sql in table.columns)
    assert types == {kind.sql for kind in untidy.KINDS}


def test_the_names_are_those_sverify_uses():
    """#5807: a stored result over a column named `__hi` lost its rows."""
    assert {"__hi", "__lo", "$delta"} <= set(untidy.helper_names())
    drawn = {name for seed in range(2000) for name, _ in untidy.draw(random.Random(seed)).columns}
    assert set(untidy.helper_names()) <= drawn and set(untidy.ODD_NAMES) <= drawn


@pytest.mark.parametrize("kind", untidy.KINDS, ids=lambda kind: kind.sql)
def test_every_value_is_one_of_its_type(kind):
    con = duckdb.connect()
    for value in (*kind.plain, *kind.extreme, "NULL"):
        con.execute(f"SELECT {kind.literal(value)}")


def test_a_second_table_joins_the_first_by_its_odd_columns():
    """#6382: a `NATURAL JOIN` lost a key of a type no plan holds. DuckDB joins many pairs so,
    and the shared columns take every type and give rows."""
    con, types, joined = duckdb.connect(), set(), 0
    for rng in map(random.Random, range(600)):
        first = untidy.draw(rng)
        second = untidy.beside(rng, first)
        assert not untidy.same(first.name, second.name)
        for table in (first, second):
            table.create(con, table.rows)
        shared = {name for name, _ in first.columns} & {name for name, _ in second.columns}
        types.update(sql for name, sql in first.columns if name in shared)
        a, b = untidy.quoted(first.name), untidy.quoted(second.name)
        try:
            rows = con.execute(f"SELECT count(*) FROM {a} NATURAL JOIN {b}").fetchall()
        except duckdb.Error:  # two types DuckDB doesn't compare
            continue
        joined += rows != [(0,)]
    assert types == {kind.sql for kind in untidy.KINDS} and joined > 100, joined


@pytest.mark.parametrize("name", untidy.TABLE_NAMES)
def test_a_table_is_declared_under_its_own_name(name):
    """A key with a dot or a quote is SQL, so such a name is quoted in it (#6359)."""
    from sverify.sql_lift.surface import keyed_table

    assert (keyed := keyed_table(untidy.key(name), "duckdb")).name == name and not keyed.db

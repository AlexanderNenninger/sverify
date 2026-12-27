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

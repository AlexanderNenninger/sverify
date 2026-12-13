"""The report names each plan's branch of D77 per engine (#2987, ruling 342 B3): `"i"`, the
run over the engine's approximate table, where the checker's `Engine.branchB` holds, or
`"ii"`, the earlier statement, with the reasons a plan stays there. The checker writes it
only where the request asks (`"d77_branch": true`), as the census does."""

from __future__ import annotations

import ibis
import pytest

import sverify
from sverify_dev.d77_census import TABLE_FREE, tally
from sverify_dev.d77_census import branches as d77_branches

T = ibis.table({"k": "int64", "x": "int64"}, name="t")


def branches(query: ibis.Table) -> dict[str, dict]:
    return d77_branches(sverify.verify(query))


def test_every_engine_has_a_branch() -> None:
    got = branches(T.select("k", "x"))
    assert set(got) == {"duckdb", "polars", "spark"}
    for b in got.values():
        assert b["branch"] in ("i", "ii")
        assert (b["branch"] == "i") == (b["reasons"] == [])


def test_a_plain_projection_takes_branch_i_on_duckdb_and_polars() -> None:
    got = branches(T.select("k", "x"))
    assert got["duckdb"]["branch"] == got["polars"]["branch"] == "i"


def test_a_plain_projection_takes_branch_i_on_spark() -> None:
    assert branches(T.select("k", "x"))["spark"]["branch"] == "i"


def test_distinct_stays_on_branch_ii() -> None:
    branch = branches(T.select("k").distinct())["duckdb"]
    assert branch["branch"] == "ii"
    assert "DISTINCT or UNNEST" in branch["reasons"]


def test_the_census_counts_the_plans_the_table_free_check_keeps_out() -> None:
    """Ruling 364: the census counts, per engine, the plans with the table-free
    any-value reason, and that reason, beside the "no basis" it repeats, holds no
    plan alone."""
    no_basis = {"branch": "ii", "reasons": ["no basis: list_null_order"]}
    kept_out = {
        "branch": "ii",
        "reasons": ["no basis: list_null_order", f"{TABLE_FREE} list_null_order"],
    }
    plain = {"branch": "i", "reasons": []}
    got = tally([{"polars": kept_out, "spark": no_basis}, {"polars": plain, "spark": plain}])
    assert got["kept_out_by_table_free_check"] == {"polars": 1, "spark": 0}
    assert got["held_alone_by_option"] == {
        "polars": {"list_null_order": 1},
        "spark": {"list_null_order": 1},
    }
    assert got["branches"] == {"polars": {"ii": 1, "i": 1}, "spark": {"ii": 1, "i": 1}}


def test_the_census_refuses_a_table_free_option_without_its_no_basis() -> None:
    """The table-free reason repeats "no basis" options; one it doesn't repeat would skew
    the counts, so the census fails loudly."""
    odd = {"branch": "ii", "reasons": [f"{TABLE_FREE} list_null_order"]}
    with pytest.raises(AssertionError):
        tally([{"polars": odd}])

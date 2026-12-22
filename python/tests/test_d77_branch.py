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


#: The native run's fields of a plan with no postcondition and nothing lost.
_NONE = {"native_run": [], "native_lost": [], "exact_route": False, "double_agg": False}


def branches(query: ibis.Table, **kwargs) -> dict[str, dict]:
    return d77_branches(sverify.verify(query, **kwargs))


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
    assert not branch["exact_route"]


def test_the_census_counts_the_plans_the_table_free_check_keeps_out() -> None:
    """Ruling 364: the census counts, per engine, the plans with the table-free
    any-value reason, and that reason, beside the "no basis" it repeats, holds no
    plan alone."""
    no_basis = {"branch": "ii", "reasons": ["no basis: list_null_order"], **_NONE}
    kept_out = {
        "branch": "ii",
        "reasons": ["no basis: list_null_order", f"{TABLE_FREE} list_null_order"],
        **_NONE,
    }
    plain = {"branch": "i", "reasons": [], **_NONE}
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
    odd = {"branch": "ii", "reasons": [f"{TABLE_FREE} list_null_order"], **_NONE}
    with pytest.raises(AssertionError):
        tally([{"polars": odd}])


def test_a_robust_postcondition_of_a_plain_plan_gets_the_native_run() -> None:
    """Ruling 478 E2, E3: a plan on branch (i) without window keys, whose postcondition is
    robust and free of issues of its own, gets the native run on every engine."""
    got = branches(T.select("k"), ensures=[T.k.isnull() | T.k.notnull()])
    for b in got.values():
        assert b["native_lost"] == []
        assert b["native_run"] == [True]


def test_a_postcondition_that_may_overflow_gets_no_native_run() -> None:
    """Ruling 478 E4: a column whose own expression may raise is not carried."""
    got = branches(T.select("x"), ensures=[(T.x + 1) > T.x])
    assert all(b["native_run"] == [False] for b in got.values())


def test_the_census_counts_the_native_run() -> None:
    """Ruling 478 E2: plans that get the native run, the columns it carries, and each
    reason a plan loses it, alone and in all."""
    carried = {**_NONE, "branch": "i", "reasons": [], "native_run": [True, False]}
    carried["exact_route"] = True
    keys = {**_NONE, "branch": "i", "reasons": [], "native_run": [False]}
    keys["native_lost"] = ["window keys"]
    both = {
        **_NONE,
        "double_agg": True,
        "branch": "ii",
        "reasons": ["DISTINCT or UNNEST"],
        "native_run": [],
        "native_lost": ["branch (ii)", "double sum with another moved option"],
    }
    got = tally([{"polars": carried}, {"polars": keys}, {"polars": both}])["native"]["polars"]
    assert got["plans"] == 1
    assert (got["exact_route"], got["double_agg"]) == (1, 1)
    assert (got["columns"], got["columns_carried"]) == (3, 1)
    assert got["lost"] == {
        "window keys": 1,
        "branch (ii)": 1,
        "double sum with another moved option": 1,
    }
    assert got["lost_alone"] == {"window keys": 1}


def test_the_census_counts_each_moved_option_and_what_it_alone_keeps_off() -> None:
    """Ruling 478 amendment D, H1: per option the engine's table moves, the plans and
    postcondition columns it keeps off the native run, on branch (ii) from the branch's
    "no basis" and on (i) from the native run's, and those it alone keeps off."""
    lone_ii = {**_NONE, "branch": "ii", "native_run": [False, False]}
    lone_ii["reasons"] = ["no basis: float_overflow"]
    lone_ii["native_lost"] = ["branch (ii)"]
    lone_i = {**_NONE, "branch": "i", "reasons": [], "native_run": [False]}
    lone_i["native_lost"] = ["no basis: nan_order"]
    two = {**_NONE, "branch": "ii", "native_run": [False]}
    two["reasons"] = ["no basis: float_overflow, nan_order"]
    two["native_lost"] = ["branch (ii)"]
    other = {**_NONE, "branch": "ii", "native_run": [False]}
    other["reasons"] = ["no basis: float_overflow", "DISTINCT or UNNEST"]
    other["native_lost"] = ["branch (ii)"]
    plans = [{"polars": p} for p in (lone_ii, lone_i, two, other)]
    got = tally(plans)["native"]["polars"]
    assert got["by_option"] == {
        "float_overflow": {"plans": 3, "columns": 4, "plans_alone": 1, "columns_alone": 2},
        "nan_order": {"plans": 2, "columns": 2, "plans_alone": 1, "columns_alone": 1},
    }
    assert got["lost"] == {"branch (ii)": 3, "no basis": 1}
    assert got["option_sets"] == {
        "float_overflow": 1,
        "nan_order": 1,
        "float_overflow, nan_order": 1,
    }


def test_a_plain_projection_takes_the_exact_route() -> None:
    """Ruling 478 amendment A, R2: a plain projection transfers exactly on every engine,
    by the checker's own decision, and its verdict on each engine is class exact with no
    problem (amendment G)."""
    got = branches(T.select("k", "x"))
    assert all(b["exact_route"] and b["exact_class"] and not b["double_agg"] for b in got.values())

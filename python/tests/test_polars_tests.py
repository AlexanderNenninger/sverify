"""The replay of Polars's own unit tests (#2615, `sverify_dev.polars_tests`):
its translator and comparison on plans of its own, and the ledgers it writes.

The replay itself needs Polars's test sources at the pinned tag, which it
fetches; the ledger tests read what it wrote."""

from __future__ import annotations

import json
import re
import warnings

import polars as pl
import pytest

from _repo import needs_repo
from sverify_dev import polars_tests as replay

pytestmark = pytest.mark.backend("polars")

FRAME = pl.LazyFrame(
    {"a": [1, 2, None, -7], "b": ["x", "y", "x", "y"], "f": [1.0, None, 2.5, float("nan")]}
)


#: A frame without a NULL, for what is read only there.
DENSE = pl.LazyFrame({"k": [1, 1, 2], "v": [3, 4, 5]})


def _resolved() -> pl.LazyFrame:
    """A plan whose input Polars has resolved, which it keeps as an `IR` node."""
    lf = FRAME.sort("a", nulls_last=True)
    lf.collect_schema()
    return lf.head(2)


def _plan(lf: pl.LazyFrame) -> str:
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        return lf.serialize(format="json")


@pytest.mark.parametrize(
    "lf",
    [
        FRAME.filter(pl.col("a") > 1),
        FRAME.group_by("b").agg(pl.col("a").sum().alias("s"), (pl.col("a") % 2).max(), pl.len()),
        FRAME.with_columns(
            pl.when(pl.col("a").is_null()).then(0).otherwise(pl.col("a")).alias("d")
        ),
        FRAME.sort("a", nulls_last=True).select("a", "b"),
        FRAME.join(FRAME.select("b", z=pl.col("a")), on="b", how="left"),
        FRAME.select(pl.col("a").sum().over("b")),
        FRAME.select(pl.col("a") // 2, pl.col("a").fill_null(0).alias("z")),
        FRAME.select(pl.col("a").sum(), pl.col("a").max().alias("m")),
        FRAME.select((pl.col("a") == pl.lit(None)).alias("eq")),
        _resolved(),
        FRAME.select(pl.all()),
        FRAME.select(pl.exclude("b").is_null()),
        FRAME.group_by("b").agg(pl.all().max()),
        FRAME.select(pl.coalesce(pl.col("^a$"), pl.lit(0)).alias("c")),
        DENSE.group_by("k").agg(pl.col("v").first().alias("f"), pl.col("v").last().alias("l")),
        FRAME.filter(pl.col("a").is_in([1, -7, None])),
        FRAME.join(FRAME.filter(pl.col("a") > 0).select("a", z="b"), on="a", how="full"),
    ],
    ids=[
        "filter",
        "group_by",
        "when",
        "sort",
        "join",
        "over",
        "floordiv",
        "aggregate",
        "eq_null",
        "ir",
        "wildcard",
        "exclude",
        "selector_agg",
        "selector_coalesce",
        "first_last",
        "is_in",
        "full_join",
    ],
)
def test_the_model_the_engine_and_polars_agree(lf: pl.LazyFrame) -> None:
    assert replay.replay_collect(_plan(lf), lf.collect()) == {"outcome": "agree"}


def test_nanosecond_timestamps_are_compared_as_nanoseconds() -> None:
    """A nanosecond column's cells, and a list's, are counts of nanoseconds, as
    the checker gives them (ruling 457), not microseconds (#4077)."""
    ns = pl.DataFrame(
        {"t": [1_500, 2_000_000_001], "l": [[1_500, None], [7]], "k": [1, 2]},
        schema={"t": pl.Datetime("ns"), "l": pl.List(pl.Datetime("ns")), "k": pl.Int64},
    )
    lf = ns.lazy().filter(pl.col("k") > 0)
    assert replay.replay_collect(_plan(lf), lf.collect()) == {"outcome": "agree"}


def test_another_result_than_polarss_is_found() -> None:
    """The comparison is not vacuous: rows Polars did not give, or its rows in
    another order under a sort, leave the collect unattributed."""
    lf = FRAME.filter(pl.col("a") > 1)
    other = FRAME.filter(pl.col("a") > 0).collect()
    assert replay.replay_collect(_plan(lf), other)["outcome"] == "unattributed"
    lf = FRAME.sort("a", descending=True, nulls_last=True)
    other = FRAME.sort("a", nulls_last=True).collect()
    assert replay.replay_collect(_plan(lf), other)["outcome"] == "unattributed"


def test_rows_that_tie_may_come_in_any_order() -> None:
    """Under a sort the keys are in order and the rows that tie on them may
    come in any order the model allows: Polars's own order of ties agrees."""
    lf = FRAME.sort("b", nulls_last=True)
    got = lf.collect()
    swapped = pl.concat([got[1:2], got[0:1], got[2:]])  # the two `x` rows tie
    assert swapped["b"].to_list()[:2] == ["x", "x"]
    assert replay.replay_collect(_plan(lf), swapped) == {"outcome": "agree"}


def test_a_literal_the_json_plan_loses_is_not_read() -> None:
    """Polars's JSON writes a NaN or an infinite literal as `null`, which is no
    NULL: the translator skips it."""
    lf = FRAME.select(pl.col("f") < float("inf"))
    out = replay.replay_collect(_plan(lf), lf.collect())
    assert out["outcome"] == "skipped" and "non-finite" in out["reason"]


def test_the_translator_names_what_it_does_not_read() -> None:
    lf = FRAME.with_row_index()
    out = replay.replay_collect(_plan(lf), lf.collect())
    assert out == {"outcome": "skipped", "reason": "translator: MapFunction RowIndex"}


@pytest.mark.parametrize(
    ("lf", "reason"),
    [
        (FRAME.select(pl.col("a").first()), "Agg First of an input that may hold NULL"),
        (
            DENSE.select(pl.col("v").shift(1)).select(pl.col("v").last()),
            "Function Shift",
        ),
        (FRAME.select(pl.col("a").is_in([1], nulls_equal=True)), "Function IsIn matching NULL"),
        (
            FRAME.join(FRAME, on="a", how="full", coalesce=True),
            "Join Full coalescing its keys",
        ),
    ],
    ids=["first_of_null", "unread_input", "is_in_null", "coalesced_full"],
)
def test_a_node_read_in_part_names_the_rest(lf: pl.LazyFrame, reason: str) -> None:
    out = replay.replay_collect(_plan(lf), lf.collect())
    assert out == {"outcome": "skipped", "reason": f"translator: {reason}"}


def test_a_skipped_plan_counts_once(monkeypatch: pytest.MonkeyPatch) -> None:
    """A plan the translator skipped, collected in a loop, takes one of the
    test's replays: the collects after the loop are replayed however long the
    loop ran (test_agg_empty_sum_after_filter_14734 loops on Polars's order)."""
    state = {"test": "t", "replays": [], "skip": None, "untranslated": set()}
    monkeypatch.setattr(replay, "_current", state)
    collect = replay._wrap(pl.LazyFrame.collect)
    for _ in range(replay.MAX_COLLECTS + 2):
        collect(FRAME.with_row_index())
    collect(FRAME.filter(pl.col("a") > 1))
    assert [r["outcome"] for r in state["replays"]] == ["skipped", "agree"]


def test_a_tests_outcome_is_its_worst_collects() -> None:
    rec = {
        "test": "tests/unit/x.py::t",
        "passed": True,
        "skip": None,
        "replays": [{"outcome": "agree"}, {"outcome": "refused", "construct": "c"}],
    }
    assert replay.classify(rec, {})["outcome"] == "refused"
    unattributed = {"outcome": "unattributed", "reason": "r", "plan": "p"}
    rec["replays"].append(unattributed)
    assert replay.classify(rec, {})["outcome"] == "unattributed"
    triaged = {"tests/unit/x.py::t@p": {"as": "skipped: translation", "reason": "why"}}
    assert replay.classify(rec, triaged)["outcome"] == "refused"


def test_an_untriaged_collect_is_not_hidden_by_a_triaged_one() -> None:
    rec = {"test": "tests/unit/x.py::t", "passed": True, "skip": None}
    one = {"outcome": "unattributed", "reason": "r", "plan": "p1"}
    two = {"outcome": "unattributed", "reason": "r", "plan": "p2"}
    triaged = {"tests/unit/x.py::t@p1": {"as": "fact", "fact": "f", "reason": "r"}}
    for order in ([one, two], [two, one]):
        out = replay.classify({**rec, "replays": order}, triaged)
        assert out["plan"] == "p2" and "triaged" not in out


def test_a_triage_key_no_collect_has_is_stale() -> None:
    rec = {"test": "tests/unit/x.py::t", "passed": True, "replays": [{"plan": "p1"}]}
    other = {"test": "tests/unit/y.py::t", "passed": True, "replays": []}
    triaged = dict.fromkeys(("tests/unit/x.py::t@p1", "tests/unit/x.py::t@p2", "z::t@p"), {})
    assert replay.unused_triage([rec, other], triaged) == ["tests/unit/x.py::t@p2"]
    many = {**rec, "replays": [{"plan": f"q{i}"} for i in range(replay.MAX_COLLECTS)]}
    assert replay.unused_triage([many], triaged) == []  # more collects than were kept


@needs_repo
def test_polars_is_the_release_the_lock_pins() -> None:
    lock = (replay.ROOT / "uv.lock").read_text()
    m = re.search(r'name = "polars"\nversion = "([^"]+)"', lock)
    assert m and f"py-{m[1]}" == replay.TAG


@needs_repo
def test_the_ledgers_count_their_results_and_name_their_source() -> None:
    ledgers = [p for p in sorted(replay.LEDGERS.glob("*.json")) if p != replay.TRIAGE]
    assert ledgers
    for p in ledgers:
        led = json.loads(p.read_text())
        assert led["module"] == p.stem and led["polars"] == replay.TAG
        assert led["license"] == "MIT"
        counts = dict.fromkeys(replay.OUTCOMES, 0)
        for r in led["results"].values():
            counts[r["outcome"]] += 1
        assert led["summary"] == counts
    assert (replay.LEDGERS / "LICENSE-polars").read_text().startswith("Copyright")


@needs_repo
def test_no_disagreement_and_no_untriaged_collect_is_stored() -> None:
    """A disagreement is a model or lowering finding: fixed, or recorded in
    triage with its issue. An unattributed collect is triaged (P3)."""
    for p in sorted(replay.LEDGERS.glob("*.json")):
        if p == replay.TRIAGE:
            continue
        for test, r in json.loads(p.read_text())["results"].items():
            assert r["outcome"] != "disagree" or r.get("issue"), f"{p.stem}::{test}"
            assert r["outcome"] != "unattributed" or "triaged" in r, f"{p.stem}::{test}"


@needs_repo
def test_every_triage_names_what_exists_and_is_used() -> None:
    """Each triaged collect is a translation gap with its reason, a fact that
    exists or a bug with its issue or upstream record, and belongs to a test a
    ledger stores: the twin of DuckDB's `test_unexplained` (#2615). A ledger
    keeps a test's worst collect only, so a plan is checked against it when
    the test has one collect, and the replay reports a stale key otherwise
    (`unused_triage`)."""
    from sverify_dev import bugs, facts

    fact_ids = {f["id"] for f in facts.load().values()}
    bug_ids = {p.stem for p in bugs.load()}
    stored = replay.stored_ledgers()
    for key, t in replay.triage().items():
        test = key.rsplit("@", 1)[0]
        results = stored.get(replay._module(test), {}).get("results", {})
        stored_test = results.get(test.split("::", 1)[1])
        assert stored_test is not None, f"{key}: no ledger stores the test"
        if stored_test["outcome"] != "skipped" and stored_test.get("collects", 1) == 1:
            assert key.rsplit("@", 1)[1] == stored_test.get("plan"), f"{key}: another plan"
        match t["as"]:
            case "skipped: translation":
                assert t.get("reason"), key
            case "fact":
                assert t.get("fact") in fact_ids, f"{key}: no fact {t.get('fact')}"
            case "bug":
                assert isinstance(t.get("issue"), int) or t.get("upstream") in bug_ids, key
            case other:
                raise AssertionError(f"{key}: triaged as {other!r}")

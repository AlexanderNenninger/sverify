"""The plan digest sinks record is stable across releases (#1485, finding 24)."""

import json
import re
from collections.abc import Callable
from decimal import Decimal
from typing import Any

import ibis
import pyarrow as pa
import pytest

import sverify as sv
from _repo import ROOT, needs_repo
from sverify import incremental
from sverify.ibis_substrait import to_substrait_json
from sverify.incremental import can_move, plan_digest, unseen_changes
from sverify.sql import parse_plan


def _plan() -> dict:
    t = ibis.table({"k": "int64", "a": "int64"}, name="t")
    report = sv.verify(t.group_by("k").aggregate(total=t.a.sum()))
    assert report.internal_plan is not None
    return json.loads(report.internal_plan)


def test_the_digest_ignores_the_extension_list_and_its_anchors() -> None:
    plan = _plan()
    other = json.loads(json.dumps(plan))
    shift = 1000
    for e in other["extensions"]:
        if "extensionFunction" in e:
            e["extensionFunction"]["functionAnchor"] += shift
    other["extensions"].append(
        {"extensionFunction": {"functionAnchor": 5, "name": "a_function_a_later_release_adds"}}
    )
    other["extensions"].reverse()

    def renumber(node: object) -> None:
        if isinstance(node, dict):
            for k, v in node.items():
                if k == "functionReference":
                    node[k] = v + shift
                else:
                    renumber(v)
        elif isinstance(node, list):
            for v in node:
                renumber(v)

    renumber(other["relations"])
    assert plan_digest(json.dumps(plan)) == plan_digest(json.dumps(other))


def test_the_digest_sees_a_change_of_the_plan() -> None:
    t = ibis.table({"k": "int64", "a": "int64"}, name="t")
    one = sv.verify(t.group_by("k").aggregate(total=t.a.sum())).internal_plan
    two = sv.verify(t.group_by("k").aggregate(total=t.a.max())).internal_plan
    assert one is not None and two is not None
    assert plan_digest(one) != plan_digest(two)


def test_the_digest_is_pinned() -> None:
    """A change to the canonical form fails here, and the release then says
    "this release recomputes sinks"."""
    plan = {
        "extensions": [{"extensionFunction": {"functionAnchor": 7, "name": "sum:i64"}}],
        "relations": [{"root": {"input": {"read": {}}, "functionReference": 7}}],
    }
    # Without `MEANING_CHANGES`: the pin is of the canonical form alone.
    assert plan_digest(json.dumps(plan), ()) == (
        "40387fa8d0c5b97ac7f516e8e7975568d526a328b248d58d9b0f570a5571dcae"
    )


LAST_UNMARKED = 49
"""The highest decision before the `Recomputes sinks:` line."""


def _decisions() -> dict[int, str]:
    record = (ROOT / "docs" / "decisions.md").read_text()
    parts = re.split(r"^### D(\d+)\. ", record, flags=re.M)
    return {int(n): body for n, body in zip(parts[1::2], parts[2::2], strict=True)}


@needs_repo
def test_every_decision_after_the_last_unmarked_says_whether_it_recomputes_sinks() -> None:
    missing = [
        f"D{n}"
        for n, body in _decisions().items()
        if n > LAST_UNMARKED and not re.search(r"^Recomputes sinks: (yes|no)\b", body, flags=re.M)
    ]
    assert not missing, (
        f"{missing} lack a line `Recomputes sinks: yes` or `no` "
        "(a decision that changes a value of the reference or narrows what it allows says yes "
        "and goes into `MEANING_CHANGES`)"
    )


@needs_repo
def test_the_record_of_changes_of_meaning_matches_the_decisions() -> None:
    yes = {
        f"D{n}"
        for n, body in _decisions().items()
        if n > LAST_UNMARKED and re.search(r"^Recomputes sinks: yes\b", body, flags=re.M)
    }
    recorded = {c for c in incremental.MEANING_CHANGES if re.fullmatch(r"D\d+", c)}
    assert yes == recorded, (
        f"decisions that recompute sinks and `MEANING_CHANGES` differ: "
        f"missing from the record {sorted(yes - recorded)}, not a recomputing decision "
        f"{sorted(recorded - yes)}"
    )


def test_a_change_of_meaning_changes_the_digest_and_is_named_on_refresh(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    t = ibis.table({"k": "int64", "a": "int64"}, name="t")
    report = sv.verify(t.group_by("k").aggregate(total=t.a.sum()))
    plan = report.internal_plan
    assert plan is not None
    monkeypatch.setattr(incremental, "MEANING_CHANGES", ())
    assert plan_digest(plan, ()) == plan_digest(plan)
    assert plan_digest(plan, ("D53",)) != plan_digest(plan, ())
    assert plan_digest(plan, ("D53", "#1702")) != plan_digest(plan, ("D53",))

    con = sv.connect()
    con.put("t", pa.table({"k": [1], "a": [2]}))
    view = incremental.Pipeline(con).view("v", t.group_by("k").aggregate(total=t.a.sum()))
    stored = incremental.Stored(
        "x@v0", "x", plan_digest(view.plan, ()), {}, {}, pa.table({"k": [1], "total": [2]})
    )
    assert not (view._mismatch(stored) or "").startswith("the plan changed")
    monkeypatch.setattr(incremental, "MEANING_CHANGES", ("D53", "#1702"))
    assert view._mismatch(stored) == "sverify changed what this plan computes (D53, #1702)"
    stored.plan = plan_digest(view.plan, ("D53",))
    assert view._mismatch(stored) == "sverify changed what this plan computes (#1702)"
    stored.plan = "0" * 64
    assert (view._mismatch(stored) or "").startswith("the plan changed: the query, or the col")


def test_a_change_of_meaning_moves_every_plan_unless_its_test_says() -> None:
    """Ruling 518: an entry with a test moves only a plan the test finds it
    in; one without moves every plan."""
    t = ibis.table({"x": "float64", "y": "float64", "s": "string", "i": "int32"}, name="t")
    bare = ibis.table({"v": "struct<p: int64>", "b": "binary"}, name="u")
    plans = {
        "no column": (bare.aggregate(n=bare.count()), ["#6605"]),
        "no column of one": (
            t.cross_join(bare.select(k=ibis.literal(1))).aggregate(n=t.x.max()),
            ["#6605"],
        ),
        "a column": (t.aggregate(n=t.count()), []),
        "a struct kept": (bare.select("v"), []),
        "plain": (t.select("x"), []),
        "abs": (t.select(v=t.x.abs()), ["D57"]),
        "search": (t.filter(t.s.re_search("x$")).select("s"), ["#4491"]),
        "cast": (t.select(v=t.i.cast("int64")), []),
        "log": (t.select(v=t.x.log(t.y)), ["#4441"]),
        "variance": (t.aggregate(v=t.x.var()), ["#4863"]),
        "stddev": (t.group_by("s").aggregate(v=t.x.std()), ["#4863"]),
        "correlation": (t.aggregate(v=t.x.corr(t.y, how="pop")), ["#4863"]),
        "mean": (t.aggregate(v=t.x.mean()), []),
    }
    through_0_11 = incremental.MEANING_CHANGES[:4]
    for name, (expr, moved) in plans.items():
        plan = incremental.written_plan(to_substrait_json(expr))
        got = [c for c in incremental.MEANING_CHANGES if can_move(c, plan)]
        assert got == [*through_0_11, *moved], name
        old = plan_digest(plan, through_0_11)
        since = incremental.MEANING_CHANGES[4 : incremental.BEFORE_NARROW]
        later = [c for c in moved if c not in since]
        assert unseen_changes(old, plan, "portable") == (*since, *later), name
        assert unseen_changes(old, plan, "duckdb") is None
        assert unseen_changes("0" * 64, plan, "portable") is None
    assert incremental.MEANING_TESTS.keys() <= set(incremental.MEANING_CHANGES)


def test_the_changes_of_meaning_keep_their_order() -> None:
    """A sink's digest is found as a prefix of these: append, and in the same order on `main` and
    on a release branch (ruling 544 R3)."""
    assert (
        *("D71", "D74", "#3072", "#3920", "D57", "#4491", "#4441", "#4863"),
        *("#5538", "#5543", "#5504", "#5678", "#6056", "#5996", "#5801", "#5807", "#5870", "#5677"),
        *("#5794", "#6578", "#6605", "#6612", "#6816"),
    ) == incremental.MEANING_CHANGES
    assert incremental.BEFORE_NARROW == 8


FLOATS = {"f": "float32", "g": "float32", "x": "float64", "i": "int64", "s": "string", "d": "date"}
#: Released answers: a yes that becomes a no gives a stored node a digest no release finds.
NARROW = {
    "SELECT f::DOUBLE + g::DOUBLE AS v FROM t": {"#5538"},
    "SELECT i FROM t WHERE f::DOUBLE * g::DOUBLE > 0.5": {"#5538"},
    "SELECT sum(f::DOUBLE) AS v FROM t": {"#5538"},
    "SELECT v + v AS w FROM (SELECT CAST(f AS DOUBLE) AS v FROM t) q": {"#5538"},
    # Broad: the integer's cast was written before, but the plan reads a float32 too.
    "SELECT i::DOUBLE AS v FROM t": {"#5538"},
    # 0.12 wrote another plan for these three, with the `NULL` as an integer, which had the entry
    # (#5402). So their digest moves by itself (`WRITTEN_BY_0_12_1`).
    "SELECT CASE WHEN i = 1 THEN NULL ELSE '007' END AS v, (SELECT max(i) FROM u) AS k FROM t": (
        set()
    ),
    "SELECT coalesce(NULL, TRUE) AS v, i IN (SELECT i FROM u) AS k FROM t": set(),
    "SELECT least('007', NULL) AS v, (SELECT max(i) FROM u) AS k FROM t": set(),
    "SELECT CASE WHEN i = 1 THEN least(NULL::DATE, NULL) ELSE d END AS v, (SELECT max(i) FROM u) "
    "AS k FROM t": {"#5504"},
    "SELECT CASE WHEN i = 1 THEN NULL ELSE '007' END AS v FROM t": set(),
    "SELECT CASE WHEN i = 1 THEN NULL ELSE 7 END AS v, (SELECT max(i) FROM u) AS k FROM t": set(),
    # A later NULL, also the one that an IN subquery is written with, had the first text's type.
    "SELECT CASE WHEN i = 1 THEN 'x' WHEN i = 2 THEN NULL END AS v, (SELECT max(i) FROM u) AS k "
    "FROM t": set(),
    "SELECT i IN (SELECT i FROM u) AS k FROM t": set(),
    # The types of sums and of computed columns are worked out.
    "SELECT sum(x) / nullif(sum(i), 0) AS v FROM u": {"#5996"},
    "SELECT sum(i) / nullif(sum(i::DECIMAL(9, 2)), 0) AS v FROM u": {"#5996"},
    "SELECT v / nullif(v, 0) AS w FROM (SELECT s, max(i * 2) AS v FROM u GROUP BY s) q": {"#5996"},
    # Right, but the fix changed its text: the writer gives this sum the type of what it adds.
    "SELECT x / nullif(sum(i::DECIMAL(9, 2)) OVER (PARTITION BY s), 0) AS v FROM u": {
        "#5504",
        "#5996",
    },
    "SELECT s FROM t WHERE i IN (SELECT i FROM u)": set(),
    "SELECT nullif(trim(s), '') AS v FROM t": set(),
    "SELECT nullif(i, 0) AS v FROM t": set(),
    "SELECT f AS v FROM t": set(),
    "SELECT i + 1 AS v FROM t": set(),
    "SELECT i::DOUBLE AS v FROM (SELECT i FROM u) q": set(),
    "SELECT x::DOUBLE + 1.5::DOUBLE AS v FROM u": set(),
    "SELECT max(a::BIGINT + b::BIGINT) AS v FROM n": {"#5543"},
    "SELECT a::BIGINT * b AS v, count(*) AS c FROM n GROUP BY 1": {"#5543"},
    "SELECT max(-(a::BIGINT)) OVER (PARTITION BY b) AS v FROM n": {"#5543"},
    # Narrow and checked right, or of operands that the test can't tell.
    "SELECT max(a - b) AS v FROM n": {"#5543"},
    "SELECT max(v + v) AS v FROM (SELECT j * 2 AS v FROM n) q": {"#5543"},
    # Each operand is shown to be no narrow integer, though the table has some.
    "SELECT max(j + j) AS v FROM n": set(),
    "SELECT sum(x * -1.5::DOUBLE) AS v FROM n WHERE a > 1": set(),
    "SELECT max(d - INTERVAL 1 DAY) AS v FROM n": set(),
    "SELECT a::BIGINT + b::BIGINT AS v FROM n": set(),
    "SELECT max(a) AS v FROM n": set(),
    "SELECT max(i + i) AS v FROM u": set(),
    # Names that sverify gave columns of its own, in any case.
    "SELECT i AS __SVERIFY_POS FROM u": {"#5801"},
    "SELECT s AS __sverify_file, i AS __olo FROM u": {"#5801"},
    "SELECT count(__hi) AS v FROM b": set(),  # the view knows whether #5807 moves it
    "SELECT __sverify_pos AS v FROM b": set(),
    "SELECT i AS hi, x AS pos FROM u": set(),
    # A product of two decimals in or below what a refresh keeps a state of.
    "SELECT k, sum(p * r) AS v FROM m GROUP BY k": {"#5678"},
    "SELECT k, max(v) + 1 AS v FROM (SELECT k, p * r AS v FROM m) q GROUP BY k": {"#5678"},
    "SELECT p * r AS v, count(*) AS c FROM m GROUP BY 1": {"#5678"},
    "SELECT DISTINCT p * r AS v FROM m": {"#5678"},
    "SELECT k, avg(v) AS v FROM (SELECT k, p * r AS v FROM m) q GROUP BY k": {
        "#5678",
        "#5996",
    },
    # An average is a sum divided by a count here; Ibis's own isn't (below).
    "SELECT k, avg(p * r) AS v FROM m GROUP BY k": {"#5678", "#5996"},
    # The factors' types aren't followed through a sum of decimals.
    "SELECT k, sum(p * (1 - r)) AS v FROM m GROUP BY k": {"#5678"},
    # The cast states the type, and a filter's product is in no table.
    "SELECT k, sum((p * r)::DECIMAL(18, 4)) AS v FROM m GROUP BY k": set(),
    "SELECT k, sum(p) AS v FROM m WHERE p * r > 1 GROUP BY k": set(),
    # No decimal places to lose, or no state per group.
    "SELECT k, sum(p * n) AS v, sum(p + r) AS w FROM m GROUP BY k": set(),
    "SELECT k, sum(p * k) AS v FROM m GROUP BY k": set(),
    "SELECT k, v * v AS w FROM (SELECT k, max(p) AS v FROM m GROUP BY k) q": set(),
    "SELECT max(v) AS w FROM (SELECT k, sum(p * r) AS v FROM m GROUP BY k) q": set(),
    "SELECT sum(p * r) AS v FROM m": set(),
    "SELECT k, p * r AS v FROM m": set(),
    # A sum, and a double constant that may give a column its type.
    "SELECT sum(z) AS v FROM (SELECT i, 3.5::DOUBLE AS z FROM u) q": {"#6056"},
    "SELECT sum(z) FILTER (WHERE i > 1) AS v FROM (SELECT i, 4::DOUBLE AS z FROM u) q": {"#6056"},
    "SELECT i, sum(z) OVER (ORDER BY i) AS v FROM (SELECT i, 3.5::DOUBLE AS z FROM u) q": {"#6056"},
    "SELECT sum(z) AS v FROM (SELECT 3.5::DOUBLE AS z FROM u UNION ALL SELECT 1.5::DOUBLE FROM u) "
    "q": {"#6056"},
    "SELECT sum(z) AS v FROM (SELECT max(3.5::DOUBLE) AS z FROM u) q": {"#6056"},
    "SELECT sum(z) AS v FROM (SELECT greatest(1.5::DOUBLE, 2.5::DOUBLE) AS z FROM u) q": {"#6056"},
    "SELECT sum(z) AS v FROM (SELECT CASE WHEN i = 1 THEN 3.5::DOUBLE END AS z FROM u) q": {
        "#6056"
    },
    "SELECT sum(z) AS v FROM (SELECT CASE WHEN i = 1 THEN 3.5::DOUBLE ELSE 1.5::DOUBLE END AS z "
    "FROM u) q": {"#6056"},
    "SELECT sum(z) AS v FROM (SELECT unnest([3.5::DOUBLE]) AS z FROM u) q": {"#6056"},
    "SELECT sum(l[1]) AS v FROM (SELECT [3.5::DOUBLE] AS l FROM u) q": {"#6056"},
    # The constant is an operand or beside a double column, or there is no sum of it.
    "SELECT sum(x * 0.5::DOUBLE) AS v FROM u WHERE x > 0.5::DOUBLE": set(),
    "SELECT sum(coalesce(x, 0::DOUBLE)) AS v FROM u": set(),
    "SELECT sum(CASE WHEN i = 1 THEN x ELSE 0::DOUBLE END) AS v FROM u": set(),
    "SELECT max(z) AS v FROM (SELECT i, 3.5::DOUBLE AS z FROM u) q": set(),
    "SELECT sum(z) AS v FROM (SELECT i, 3.5 AS z FROM u) q": set(),
    # Broad: Polars divided exactly by most columns, but the plan doesn't show by which.
    "SELECT x / 49.0 AS v FROM u": {"#5996"},
    "SELECT x / nullif(x, 0) AS v FROM u": {"#5996"},
    "SELECT i / 49 AS v FROM u": {"#5996"},
    "SELECT i // 49 AS v FROM (SELECT i FROM u) q": {"#5996"},
    "SELECT cume_dist() OVER (PARTITION BY s ORDER BY i) AS v FROM u": {"#5996"},
    "SELECT percent_rank() OVER (ORDER BY i) AS v FROM u": {"#5996"},
    "SELECT rank() OVER (PARTITION BY s ORDER BY i) AS v FROM u": set(),
    # A time inside a constant list, at any depth; on its own it was right.
    "SELECT [TIME '01:02:03'] AS v FROM u": {"#6816"},
    "SELECT ([[NULL, TIME '01:02:03']])[1] AS v FROM u": {"#6816"},
    "SELECT TIME '01:02:03' AS v, [i] AS l, [7] AS k FROM u": set(),
    "SELECT avg(x) OVER (PARTITION BY s) AS v FROM u": set(),
    "SELECT x * 0.5::DOUBLE AS v FROM u": set(),
    "SELECT avg(x) AS v FROM u": set(),
}
BOUNDS = {"__hi": "int64", "__sverify_pos": "int64"}
DECIMALS = {"k": "int64", "p": "decimal(9,2)", "r": "decimal(4,2)", "n": "decimal(6,0)"}
INTS = {"a": "int32", "b": "int32", "j": "int64", "x": "float64", "d": "date"}
WIDE = {name: ty for name, ty in FLOATS.items() if ty != "float32"}
TABLES = {"t": FLOATS, "u": WIDE, "n": INTS, "b": BOUNDS, "m": DECIMALS}


_T = ibis.table(FLOATS, name="t")
_ONE = _T.i == 1
_M = _T.i.cast("decimal(9,2)")
_NULL: Any = ibis.null("decimal(5,2)")
#: Ibis needs no subquery for #5504, and gives its `NULL`s other forms and types.
NARROW_IBIS = {
    # Another plan than in 0.12, as above.
    "untyped, text": (ibis.ifelse(_ONE, ibis.null(), "007"), set()),
    "untyped, boolean": (ibis.cases((_ONE, None), else_=True), set()),
    # The `NULL` was a double, and has the integer's type now.
    "float beside an integer": (_T.i.nullif(ibis.null("float64")), set()),
    "a CASE of decimals": (
        ibis.ifelse(_ONE, ibis.ifelse(_T.i == 2, *[ibis.null("decimal(5,2)")] * 2), _T.i),
        {"#5504"},
    ),
    # A later NULL types nothing by itself, but beside decimals of two widths it moved the cast.
    "decimals of two widths": (
        ibis.cases((_ONE, _M), (_T.i == 2, _M.cast("decimal(18,2)")), else_=None),
        {"#5504"},
    ),
    # The writer computes an expression without a column, so this sum is a `NULL` as well.
    "a sum of NULLs": (
        ibis.ifelse(_ONE, _M.cast("decimal(18,2)"), _NULL + _NULL),
        {"#5504"},
    ),
    "typed, constant": (ibis.ifelse(_ONE, ibis.null("string"), "007"), set()),
    "typed, column": (ibis.ifelse(_ONE, ibis.null(), _T.s), set()),
    "constant first": (ibis.ifelse(_ONE, "007", ibis.null()), set()),
    "integers": (_T.i.nullif(7), set()),
}


@pytest.mark.parametrize("form", NARROW_IBIS)
def test_the_null_of_an_ibis_case_is_in_the_digest(form: str) -> None:
    value, changes = NARROW_IBIS[form]
    plan = sv.verify(_T.select(v=value), counterexamples=0).internal_plan
    assert plan is not None
    narrow = incremental.changes_of(incremental.written_plan(plan))[incremental.BEFORE_NARROW :]
    assert set(narrow) - {"#5538"} == changes


#: The digests that 0.12.1 from PyPI gives the plans that #5504 moves and that this release writes
#: otherwise, without the entry.
WRITTEN_BY_0_12_1 = {
    "SELECT CASE WHEN i = 1 THEN NULL ELSE '007' END AS v, (SELECT max(i) FROM u) AS k FROM t": (
        "edcd4fde741f8ba15c56788e67b153c2d52fb763c50255c888c205642980d1fa"
    ),
    "SELECT coalesce(NULL, TRUE) AS v, i IN (SELECT i FROM u) AS k FROM t": (
        "9adcd70fd61a55010e448e4003f1efac96ba00043b9996692c0d8a5f1721d949"
    ),
    "SELECT least('007', NULL) AS v, (SELECT max(i) FROM u) AS k FROM t": (
        "0000f56dfcb8b29a0f931f253e1efe98f4661bd77676edeb714978f9c97f70fc"
    ),
    "untyped, text": ("9e58f358db513654aff835169678b6026debfb61954f5f857b863c8a92633073"),
    "untyped, boolean": ("60d15fa9af7acbb0e09cbe166dd2bec19cf2c73826b08c60a89e74d8675dee14"),
    "float beside an integer": ("98bf747eed3ad2f757a46fcb32cba32f7142fa9d24252701baeaa1e028a157ac"),
}


@pytest.mark.parametrize("form", WRITTEN_BY_0_12_1)
def test_a_plan_written_otherwise_needs_no_entry(form: str) -> None:
    """A node that 0.12.1 stored is computed again, since its digest is another one."""
    if form in NARROW:
        wide = {name: ty for name, ty in FLOATS.items() if ty != "float32"}
        report = sv.verify(form, tables={"t": FLOATS, "u": wide}, counterexamples=0)
    else:
        report = sv.verify(_T.select(v=NARROW_IBIS[form][0]), counterexamples=0)
    assert report.internal_plan is not None
    before = incremental.MEANING_CHANGES[: incremental.BEFORE_NARROW]
    plan = incremental.written_plan(report.internal_plan)
    assert plan_digest(plan, before) != WRITTEN_BY_0_12_1[form]


def test_a_column_of_nulls_from_an_earlier_step_counts_as_touched_by_5504() -> None:
    q = _T.mutate(n=ibis.null())
    plan = sv.verify(q.select(v=ibis.ifelse(q.i == 1, q.n, ibis.null("date"))), counterexamples=0)
    assert plan.internal_plan is not None
    # As the query states it: the checker writes the `NULL` in the column's place (#5630).
    assert "#5504" in incremental.changes_of(plan.internal_plan)
    assert "#5504" not in incremental.changes_of(incremental.written_plan(plan.internal_plan))


@pytest.mark.parametrize("inner", [{"null": {"i64": {}}}, {"i64": "1"}])
def test_a_very_deep_case_counts_as_touched_by_5504(inner: dict[str, object]) -> None:
    """The test reads a bounded depth, so its answer never depends on the call stack."""
    e: object = {"literal": inner}
    for _ in range(3000):
        clause = {"if": {"literal": {"boolean": True}}, "then": e}
        e = {"ifThen": {"ifs": [clause], "else": {"literal": {"null": {"i64": {}}}}}}
    assert incremental.MEANING_TESTS["#5504"](e)


@pytest.mark.parametrize("touched", [True, False])
@pytest.mark.parametrize("chain", ["or", "union"])
def test_a_long_chain_has_a_digest(chain: str, touched: bool) -> None:
    """A stored node with a long `OR` or `UNION` refreshes: no test walks a plan by recursion."""
    column = {"selection": {"directReference": {"structField": {}}, "rootReference": {}}}
    call = {"functionReference": "add", "arguments": [{"value": column}] * 2}
    table = {"baseSchema": {"struct": {"types": [{"i32" if touched else "i64": {}}]}}}
    read = {"read": {**table, "namedTable": {}}}
    e: Any = {"scalarFunction": call}
    emit = {"emit": {"outputMapping": [1]}}
    rel: Any = {"project": {"common": emit, "input": read, "expressions": [e]}}
    for _ in range(5000):
        e = {"scalarFunction": {"functionReference": "or", "arguments": [{"value": e}]}}
        rel = {"set": {"inputs": [rel, read]}}
    plan = {"project": {"input": read, "expressions": [e]}} if chain == "or" else rel
    grouped = {"aggregate": {"input": plan, "groupings": [], "groupingExpressions": []}}
    found = [k for k, test in incremental.MEANING_TESTS.items() if test(grouped)]
    assert found == (["#5543"] if touched else [])


@pytest.mark.parametrize("query", NARROW)
def test_a_narrow_change_is_in_the_digest_of_the_plans_it_can_move(query: str) -> None:
    """Ruling 544: no other plan's digest holds it, so those sinks resume."""
    report = sv.verify(query, tables=TABLES, counterexamples=0)
    assert report.internal_plan is not None
    plan = incremental.written_plan(report.internal_plan)
    before = incremental.MEANING_CHANGES[: incremental.BEFORE_NARROW]
    assert set(incremental.changes_of(plan)) == {*before, *NARROW[query]}
    stored = plan_digest(plan, before)  # by a release that had no narrow entry
    assert (plan_digest(plan) == stored) == (not NARROW[query])
    assert unseen_changes(stored, plan, "portable") == tuple(sorted(NARROW[query]))


def _touched_by_5678(query: Any) -> bool:
    plan = sv.verify(query, counterexamples=0).internal_plan
    assert plan is not None
    return "#5678" in incremental.changes_of(incremental.written_plan(plan))


#: Averages over a product `p`: the ones that 0.12.1 stored right, one for each function of
#: `_AVERAGED_RIGHT`, and ones it stored wrong.
AVERAGES: dict[str, tuple[Callable[[Any, Any], Any], bool]] = {
    "the product": (lambda t, p: p, False),
    "times a column": (lambda t, p: p * t.r, False),
    "plus": (lambda t, p: p + t.p, False),
    "minus": (lambda t, p: t.p - p, False),
    "negated": (lambda t, p: -p, False),
    "abs": (lambda t, p: p.abs(), False),
    "divided": (lambda t, p: p / 2, False),
    "coalesce": (lambda t, p: ibis.coalesce(p, t.p), False),
    "nullif": (lambda t, p: p.nullif(0), False),
    "greatest": (lambda t, p: ibis.greatest(p, t.p), False),
    "least": (lambda t, p: ibis.least(p, t.p), False),
    "clip": (lambda t, p: p.clip(0, 3), False),
    "case": (lambda t, p: ibis.ifelse((p > 1) & (t.n != 2), p, 0), False),
    "a remainder under a cast": (lambda t, p: (p % 5).cast("decimal(13,4)"), False),
    "a remainder": (lambda t, p: p % 5, True),
    "a negated remainder": (lambda t, p: -(p % 5), True),
    "abs of a remainder": (lambda t, p: (p % 5).abs(), True),
    "a remainder times a column": (lambda t, p: (p % 5) * t.r, True),
    "a remainder plus a column": (lambda t, p: p % 5 + t.p, True),
    "a case with a remainder": (lambda t, p: ibis.ifelse(t.n > 1, p % 5, 0), True),
    "a remainder under a dropped cast": (lambda t, p: (p % 5).cast("decimal(9,2)"), True),
}


@pytest.mark.parametrize("name", AVERAGES)
def test_the_averages_that_5678_touches(name: str) -> None:
    value, touched = AVERAGES[name]
    t = ibis.table(DECIMALS, name="t")
    q = t.group_by("k").agg(v=value(t, t.p * t.r).mean(), n=(t.p * t.r).count())
    assert _touched_by_5678(q) == touched


def test_an_average_under_an_unlisted_function_is_touched_by_5678(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A function counts until a run shows its averages right."""
    t = ibis.table(DECIMALS, name="t")
    q = t.group_by("k").agg(v=(t.p * t.r).abs().mean())
    plan = sv.verify(q, counterexamples=0).internal_plan
    assert plan is not None
    written = incremental.written_plan(plan)
    assert not incremental.can_move("#5678", written)
    known = incremental._AVERAGED_RIGHT - {"abs"}
    monkeypatch.setattr(incremental, "_AVERAGED_RIGHT", known)
    assert incremental.can_move("#5678", written)


def test_a_product_in_a_measures_filter_is_not_touched_by_5678() -> None:
    t = ibis.table(DECIMALS, name="t")
    assert not _touched_by_5678(t.group_by("k").agg(v=t.p.sum(where=(t.p * t.r) % 5 > 1)))


@pytest.mark.parametrize(("to", "touched"), [("decimal(9,2)", True), ("decimal(13,4)", False)])
def test_a_cast_that_ibis_drops_leaves_a_product_touched_by_5678(to: str, touched: bool) -> None:
    """Ibis drops a cast to the type it gives the product, so the plan has none (#5686)."""
    t = ibis.table(DECIMALS, name="t")
    for value in (t.p * t.r, (t.p * t.r) % 5):
        assert _touched_by_5678(t.group_by("k").agg(v=value.cast(to).sum())) == touched


REMAINDERS: dict[str, tuple[Callable[[Any], Any], bool]] = {
    "of a product": (lambda t: (t.p * t.r) % 5, True),
    "by a product": (lambda t: t.n % (t.p * t.r + 1), True),
    # Ibis gives it the column's type.
    "of a constant": (lambda t: Decimal("1.2555") % (t.p + 1), True),
    "beside a remainder": (lambda t: (Decimal("1.2555") % t.p) * t.n, True),
    # Ibis gives a remainder the larger scale of two columns, which is enough.
    "of a column": (lambda t: t.p % t.r.cast("decimal(9,4)"), False),
    "of whole numbers": (lambda t: 5 % t.k, False),
}


@pytest.mark.parametrize("how", ["sum", "mean"])
@pytest.mark.parametrize("name", REMAINDERS)
def test_the_remainders_that_5678_touches(name: str, how: str) -> None:
    """An average kept the places of a product, but not those of a remainder."""
    value, touched = REMAINDERS[name]
    t = ibis.table(DECIMALS, name="t")
    assert _touched_by_5678(t.group_by("k").agg(v=getattr(value(t), how)())) == touched


@pytest.mark.parametrize("how", ["semi_join", "anti_join", "inner_join"])
def test_the_change_of_5678_is_seen_below_a_semi_join(how: str) -> None:
    t = ibis.table(DECIMALS, name="t")
    rows = t.select("k", v=t.p * t.r)
    report = sv.verify(getattr(rows, how)(t.view().filter(ibis._.n > 1).select("k"), "k"))
    assert report.internal_plan is not None
    changes = incremental.changes_of(incremental.written_plan(report.internal_plan))
    assert ("#5678" in changes) == (how != "inner_join")


def test_the_change_of_5543_is_seen_without_a_cast() -> None:
    """Ibis widens `x + x` by itself, so no cast is written."""
    t = ibis.table({"a": "int32"}, name="t")
    report = sv.verify(t.aggregate(v=(t.a + t.a).max()))
    assert report.internal_plan is not None
    assert "#5543" in incremental.changes_of(incremental.written_plan(report.internal_plan))


@pytest.mark.parametrize("query", NARROW)
def test_the_change_of_5538_is_seen_wherever_the_fix_writes_a_cast(query: str) -> None:
    """Ruling 544 R2: the fix changes the SQL where the writer reads a `fwiden`, and its result
    where a float32 is widened. Each such plan has the entry."""
    report = sv.verify(query, tables=TABLES, counterexamples=0)
    assert report.internal_plan is not None
    plan = incremental.written_plan(report.internal_plan)
    written = "fwiden" in repr(parse_plan(json.loads(plan)).root)
    assert written or "f::DOUBLE" not in query and "f AS DOUBLE" not in query
    if written and '"fp32"' in plan:
        assert "#5538" in incremental.changes_of(plan)


@pytest.mark.parametrize("outside", ["where", "quarantine", "arrival", None])
def test_rows_decided_outside_the_plan_are_not_resumed_unchecked(outside, tmp_path) -> None:
    """A source's `where` and a condition that sets rows aside are not in the
    node's plan and may call any function. A quarantined `arrives_within`
    sets none aside: a late batch holds the node."""
    from datetime import datetime, timedelta

    from deltalake import write_deltalake

    from sverify.io import DeltaSource

    path, start = str(tmp_path / "t"), datetime(2026, 1, 1)
    ts = pa.array([start, start + timedelta(hours=1)], pa.timestamp("us"))
    write_deltalake(path, pa.table({"s": ["x", "y"], "ts": ts}))
    source = DeltaSource(path, where="s <> 'z'") if outside == "where" else DeltaSource(path)
    late = sv.arrives_within("ts", "PT2H")
    requires = [late, "s <> 'z'"] if outside == "quarantine" else [late]

    @sv.transform(
        requires={"t": requires},
        on_violation="quarantine" if outside in ("quarantine", "arrival") else None,
    )
    def hourly(t):
        return t.group_by(t.ts.truncate("h").name("hour")).aggregate(n=t.count())

    node = hourly(source)
    node.refresh()
    view = node._stage.view
    old = incremental.Stored(
        "x@v0",
        "x",
        plan_digest(view.plan, incremental.MEANING_CHANGES[:4]),
        {},
        {},
        pa.table({}),
    )
    assert view._resumes_unchecked(old, True) == (outside in ("arrival", None))
    assert not view._resumes_unchecked(old, False)  # the sink keeps no final bucket
    old.plan = plan_digest(view.plan)
    assert not view._resumes_unchecked(old, True)  # nothing unseen


@pytest.mark.backend("spark")
def test_a_sink_written_before_the_spark_regex_fix_recomputes(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """#4991: before #4491 the Spark writer passed a regex search's pattern
    to RLIKE unchanged, where Java's `$` also matches before a final `\\n`. A
    sink a build of that time wrote holds `'x\\n'` for `x$`; the next refresh
    recomputes it, names the change, and gives the fixed result."""
    from sverify.io import DeltaSink, StaticSource
    from sverify.sql.core._base import forget_written
    from sverify_spark.dialect import SparkDialect

    @sv.transform()
    def ends_x(t):
        return t.filter(t.s.re_search("x$"))

    rows = pa.table({"id": [1, 2], "s": ["x", "x\n"]})
    out = str(tmp_path / "sink")
    src = StaticSource(rows, name="t")
    before = incremental.MEANING_CHANGES[: incremental.MEANING_CHANGES.index("#4491")]
    with monkeypatch.context() as m:
        m.setattr(SparkDialect, "regex_search", lambda self, s, p: f"({s} RLIKE {self.str_lit(p)})")
        m.setattr(incremental, "MEANING_CHANGES", before)
        old = ends_x(src).write(DeltaSink(out))
        old.refresh(engine="spark")
        assert sorted(r["id"] for r in old.to_arrow().to_pylist()) == [1, 2]
    forget_written()
    again = ends_x(StaticSource(rows, name="t", version=src.version)).write(DeltaSink(out))
    (entry,) = again.refresh(engine="spark").nodes
    assert "#4491" in str(entry), str(entry)
    assert [r["id"] for r in again.to_arrow().to_pylist()] == [1]


def _over(rel, column):
    """`max(column + column)` over a relation, in a plan's canonical form."""
    field = {"directReference": {"structField": {"field": column}}, "rootReference": {}}
    value = {"value": {"selection": field}}
    call = {"scalarFunction": {"functionReference": "add", "arguments": [value, value]}}
    measure = {"functionReference": "max", "arguments": [{"value": call}]}
    return {"aggregate": {"input": rel, "measures": [{"measure": measure}]}}


def test_5543_reads_a_tables_columns_only_at_the_schemas_positions():
    """A read or a filter that selects or reorders its columns is unknown, which counts as yes:
    the test doesn't follow the mapping."""
    test = incremental.MEANING_TESTS["#5543"]
    schema = {"struct": {"types": [{"i32": {}}, {"i64": {}}]}}
    read = {"baseSchema": schema, "namedTable": {"names": ["n"]}}
    swapped = {"common": {"emit": {"outputMapping": [1, 0]}}}
    picked = {"projection": {"select": {"structItems": [{"field": 1}, {"field": 0}]}}}
    condition = {"condition": {"literal": {"boolean": True}}}
    for rel in ({"read": read}, {"filter": {"input": {"read": read}, **condition}}):
        assert test(_over(rel, 0)) and not test(_over(rel, 1))
    for rel in (
        {"read": read | swapped},
        {"read": read | picked},
        {"filter": {"input": {"read": read}, **condition, **swapped}},
        {"filter": {"input": {"read": read | swapped}, **condition}},
    ):
        assert test(_over(rel, 0)) and test(_over(rel, 1))

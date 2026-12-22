"""The plan digest sinks record is stable across releases (#1485, finding 24)."""

import json
import re

import ibis
import pyarrow as pa
import pytest

import sverify as sv
from _repo import ROOT, needs_repo
from sverify import incremental
from sverify.incremental import can_move, plan_digest, unseen_changes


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
    assert view._mismatch(stored) != "the plan changed"
    monkeypatch.setattr(incremental, "MEANING_CHANGES", ("D53", "#1702"))
    assert view._mismatch(stored) == "sverify changed what this plan computes (D53, #1702)"
    stored.plan = plan_digest(view.plan, ("D53",))
    assert view._mismatch(stored) == "sverify changed what this plan computes (#1702)"
    stored.plan = "0" * 64
    assert view._mismatch(stored) == "the plan changed"


def test_a_change_of_meaning_applies_to_every_plan_unless_its_functions_say() -> None:
    """Ruling 518: an entry with functions moves only a plan that calls one;
    one without applies to all."""
    t = ibis.table({"x": "float64", "s": "string"}, name="t")
    plans = {
        "plain": t.select("x"),
        "abs": t.select(y=t.x.abs()),
        "search": t.filter(t.s.re_search("x$")).select("s"),
    }
    moved = {}
    for name, expr in plans.items():
        plan = sv.verify(expr).internal_plan
        assert plan is not None
        moved[name] = [c for c in incremental.MEANING_CHANGES if can_move(c, plan)]
        old = plan_digest(plan, incremental.MEANING_CHANGES[:4])
        assert unseen_changes(old, plan, "portable") == incremental.MEANING_CHANGES[4:]
        assert unseen_changes(old, plan, "duckdb") is None
        assert unseen_changes("0" * 64, plan, "portable") is None
    every = ["D71", "D74", "#3072", "#3920"]
    assert moved == {"plain": every, "abs": [*every, "D57"], "search": [*every, "#4491"]}
    assert incremental.MEANING_FUNCTIONS.keys() <= set(incremental.MEANING_CHANGES)


@pytest.mark.parametrize("outside", ["where", "quarantine"])
def test_rows_decided_outside_the_plan_count_every_change(outside, tmp_path) -> None:
    """A source's `where` and a condition that sets rows aside are not in the
    node's plan and may call any function, so every unseen change applies."""
    from deltalake import write_deltalake

    from sverify.io import DeltaSource

    path = str(tmp_path / "t")
    write_deltalake(path, pa.table({"k": [1, 2], "s": ["x", "y"]}))
    aside = outside == "quarantine"
    source = DeltaSource(path) if aside else DeltaSource(path, where="s <> 'z'")

    @sv.transform(
        requires={"t": ["s <> 'z'"]} if aside else {},
        on_violation="quarantine" if aside else None,
    )
    def kept(t):
        return t.select("k")

    node = kept(source)
    node.refresh()
    view = node._stage.view
    old = plan_digest(view.plan, incremental.MEANING_CHANGES[:4])
    assert view._changes_since(old) == ["D57", "#4491"]
    assert view._changes_since(plan_digest(view.plan)) == []


def test_a_quarantined_arrival_check_decides_no_row(tmp_path) -> None:
    """`arrives_within` under the quarantine policy holds a late batch and
    sets no row aside, so it doesn't make every change apply."""
    from datetime import datetime

    from deltalake import write_deltalake

    from sverify.io import DeltaSource

    path = str(tmp_path / "t")
    write_deltalake(path, pa.table({"ts": pa.array([datetime(2026, 1, 1)], pa.timestamp("us"))}))

    @sv.transform(requires={"t": [sv.arrives_within("ts", "PT2H")]}, on_violation="quarantine")
    def kept(t):
        return t.select("ts")

    node = kept(DeltaSource(path))
    node.refresh()
    view = node._stage.view
    assert view.set_aside()[0]  # recorded, as before
    assert view._changes_since(plan_digest(view.plan, incremental.MEANING_CHANGES[:4])) == []


@pytest.mark.backend("spark")
def test_a_sink_written_before_the_spark_regex_fix_recomputes(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """#4991: before #4491 the Spark writer passed a regex search's pattern
    to RLIKE unchanged, where Java's `$` also matches before a final `\\n`. A
    sink a build of that time wrote holds `'x\\n'` for `x$`; the next refresh
    recomputes it, names the change, and gives the fixed result."""
    from sverify.io import DeltaSink, StaticSource
    from sverify_spark.dialect import SparkDialect

    @sv.transform()
    def ends_x(t):
        return t.filter(t.s.re_search("x$"))

    rows = pa.table({"id": [1, 2], "s": ["x", "x\n"]})
    out = str(tmp_path / "sink")
    src = StaticSource(rows, name="t")
    before = tuple(c for c in incremental.MEANING_CHANGES if c != "#4491")
    with monkeypatch.context() as m:
        m.setattr(SparkDialect, "regex_search", lambda self, s, p: f"({s} RLIKE {self.str_lit(p)})")
        m.setattr(incremental, "MEANING_CHANGES", before)
        old = ends_x(src).write(DeltaSink(out))
        old.refresh(engine="spark")
        assert sorted(r["id"] for r in old.to_arrow().to_pylist()) == [1, 2]
    again = ends_x(StaticSource(rows, name="t", version=src.version)).write(DeltaSink(out))
    (entry,) = again.refresh(engine="spark").nodes
    assert "#4491" in str(entry), str(entry)
    assert [r["id"] for r in again.to_arrow().to_pylist()] == [1]

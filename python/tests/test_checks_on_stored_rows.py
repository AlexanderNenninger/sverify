"""Postconditions that a batch breaks only together with stored rows (#5863): a refresh checks
them on the rows near the batch, and finds what a check of the whole new state would."""

import random

import pyarrow as pa
import pytest
from deltalake import DeltaTable
from ibis import _

import sverify as sv
from sverify.engines import ENGINES
from sverify.errors import AuditError, PostconditionError
from sverify.incremental import IncrementalView, Pipeline
from sverify.io import Changes, DeltaSink, StaticSource
from sverify.report import violations

SCHEMA = pa.schema([("id", pa.int64()), ("lo", pa.int64()), ("hi", pa.int64())])
PARENT = pa.schema([("pid", pa.int64()), ("note", pa.string())])


def rows_of(rows, schema=SCHEMA):
    columns = list(zip(*rows, strict=True)) or [()] * len(schema)
    return pa.table([pa.array(c, f.type) for c, f in zip(columns, schema, strict=True)], schema)


def held(path):
    return sorted(DeltaTable(str(path)).to_pyarrow_table().to_pylist(), key=str)


def checked(condition, body=lambda t: t.filter(_.id > 0)):
    return sv.transform(ensures=[condition], on_unproved="check", on_inferred="ignore")(body)


SPLIT = {
    "unique": (sv.unique("id"), (7, 1, 5), (7, 6, 9), (8, 1, 5)),
    "rows_per": (sv.rows_per("id", at_most=1), (7, 1, 5), (7, 6, 9), (8, 1, 5)),
    "rows_per-table": (sv.rows_per(at_most=2), (7, 1, 5), (8, 6, 9), None),
    "max_rows": (sv.max_rows(2), (7, 1, 5), (8, 6, 9), None),
    "ranges": (sv.non_overlapping("lo", "hi"), (7, 1, 5), (8, 3, 7), (8, 7, 9)),
    "ranges-open": (sv.non_overlapping("lo", "hi"), (7, 1, None), (8, 90, 91), (8, 0, 1)),
    "ranges-by": (sv.non_overlapping("lo", "hi", by="id"), (7, 1, 5), (7, 3, 7), (8, 3, 7)),
    "ranges-empty": (sv.non_overlapping("lo", "hi"), (7, 1, 5), (8, 3, 3), (8, 5, 5)),
}


@pytest.mark.parametrize("engine", ENGINES)
@pytest.mark.parametrize("name", SPLIT)
def test_a_violation_split_over_two_batches_is_not_stored(tmp_path, engine, name):
    condition, stored, breaks, fits = SPLIT[name]
    source = StaticSource(rows_of([stored, (100, -9, -8)]), name="t")

    def make():
        return checked(condition)(source).write(DeltaSink(str(tmp_path / "s")))

    node = make()
    node.refresh(engine=engine)
    if fits is not None:
        source.apply(Changes(inserts=[fits]))
        node.refresh(engine=engine)
    before = held(tmp_path / "s")
    source.apply(Changes(inserts=[breaks]))
    with pytest.raises(PostconditionError, match=r"row\(s\) of s violate"):
        node.refresh(engine=engine)
    assert held(tmp_path / "s") == before
    source.apply(Changes(deletes=[stored]))
    node.refresh(engine=engine)
    make().refresh(engine=engine)


def family(tmp_path, t, p, body):
    condition = sv.references("id", to=("p", "pid"))
    return checked(condition, body)(t, p).write(DeltaSink(str(tmp_path / "s")))


def joined(t, p):
    return t.left_join(p, t.id == p.pid).select("id", "lo", "hi", "note")


def by_note(t, p):
    """Reads no key of the parent: the condition alone does."""
    return t.cross_join(p.aggregate(n=p.count())).select("id", "lo", "hi", "n")


@pytest.mark.parametrize("engine", ENGINES)
def test_a_reference_is_checked_against_both_changes(tmp_path, engine):
    """A child and its parent may arrive together, and a parent that a stored row needs may
    not go."""
    t = StaticSource(rows_of([(7, 1, 5)]), name="t")
    p = StaticSource(rows_of([(7, "a"), (8, "b")], PARENT), name="p")
    node = family(tmp_path, t, p, joined)
    node.refresh(engine=engine)
    t.apply(Changes(inserts=[(9, 1, 5)]))
    p.apply(Changes(inserts=[(9, "c")], deletes=[(8, "b")]))
    node.refresh(engine=engine)
    # A parent that changes is no parent lost.
    p.apply(Changes(inserts=[(7, "z")], deletes=[(7, "a")]))
    node.refresh(engine=engine)
    family(tmp_path, t, p, joined).refresh(engine=engine)
    p.apply(Changes(deletes=[(7, "z")]))
    with pytest.raises(PostconditionError, match=r"1 row\(s\) of s violate references\(id, p.pid"):
        node.refresh(engine=engine)


def test_a_condition_reads_its_parents_key(tmp_path):
    """The store keeps a column of a source that only a condition reads."""
    t = StaticSource(rows_of([(7, 1, 5)]), name="t")
    p = StaticSource(rows_of([(7, "a"), (8, "b")], PARENT), name="p")
    node = family(tmp_path, t, p, by_note)
    node.refresh()
    p.apply(Changes(inserts=[(9, "c")]))
    t.apply(Changes(inserts=[(9, 1, 5)]))
    node.refresh()
    p.apply(Changes(deletes=[(7, "a")]))
    with pytest.raises(PostconditionError, match=r"1 row\(s\)"):
        node.refresh()


@pytest.mark.parametrize("engine", ENGINES)
def test_the_rows_near_a_batch_decide_as_the_whole_state_does(engine):
    """Random batches of inserts and deletes: the check near the batch refuses a batch exactly
    where the condition counts violations on the whole new state, and gives the same count."""
    conditions = [
        sv.unique("id", "lo"),
        sv.rows_per("id", at_most=2),
        sv.non_overlapping("lo", "hi", by="id"),
        sv.non_overlapping("lo", "hi"),
    ]
    rng = random.Random(5863)

    def pick(n):
        return rng.choice([None, *range(n)])

    outcomes = set()
    for condition in conditions:
        stored: list[tuple] = []
        con = sv.connect(engine)
        con.put("t", rows_of([]))
        view = Pipeline(con).view("v", checked(condition, lambda t: t)(con.table("t")))
        for _step in range(12 if engine == "spark" else 40):
            deletes = rng.sample(stored, min(len(stored), rng.randrange(3)))
            inserts = [(pick(4), pick(9), pick(12)) for _i in range(rng.randrange(1, 4))]
            new = list(stored)
            for row in deletes:
                new.remove(row)
            new += inserts
            con.put("whole", rows_of(new))
            n = violations(con.table("whole"), condition, engine)
            outcomes.add((condition, n > 0))
            changes = {"t": Changes(inserts=inserts, deletes=deletes)}
            if n:
                with pytest.raises(PostconditionError, match=rf"^{n} row\(s\) of v violate"):
                    view.apply(changes)
            else:
                view.apply(changes)
                stored = new
    assert len(outcomes) == 2 * len(conditions)


KEPT = {
    "rules": (lambda t: t.filter(_.id > 1), "ran its delta rules: the rules are proved, the code"),
    "groups": (lambda t: t.group_by("id").agg(n=t.count()), "updated its state per group"),
    "touched": (lambda t: t.group_by("id").agg(x=t.lo.nunique()), "computed the groups the batch"),
    "whole": (lambda t: t.agg(x=t.lo.nunique()), "computed it again in full and stored the diff"),
}


@pytest.mark.parametrize("name", KEPT)
def test_an_audits_error_says_how_the_view_was_kept(monkeypatch, name):
    """#5882: only delta rules are proved, and the changes were compared before the views."""
    body, says = KEPT[name]
    source = StaticSource(rows_of([(7, 1, 5), (8, 1, 5)]), name="t")
    node = sv.transform(on_inferred="ignore")(body)(source)
    node.refresh(audit=True)
    source.apply(Changes(inserts=[(7, 2, 5)]))
    monkeypatch.setattr(IncrementalView, "_differs", lambda *_: True)
    with pytest.raises(AuditError, match="differs from its recomputation; nothing") as e:
        node.refresh(audit=True)
    assert says in str(e.value)
    assert ("are proved" in str(e.value)) == (name == "rules")
    assert "earlier refresh without an audit" in str(e.value)

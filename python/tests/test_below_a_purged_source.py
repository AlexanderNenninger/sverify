"""A node that reads another node's sink, over a source that no longer returns its old
rows (#6453, ruling 628, amendment B): what the stored node assumed of its whole source
isn't proved of its sink once the job has started again."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import ibis
import pyarrow as pa
import pytest

import sverify as sv
from _engines import PROFILED
from sverify.errors import VerificationError
from sverify.io import DeltaSink, from_query
from sverify.nodes import SinkKept
from sverify.report import PostconditionError, PreconditionError

pytest.importorskip("deltalake")

CAP = sv.max_rows(3)
KEY = sv.unique("k")


class Rows:
    """A table of `(n, k)` whose owner adds rows with a greater `n` and purges old ones."""

    def __init__(self, *rows: tuple[int, int]) -> None:
        self.rows = list(rows)

    def since(self, n: int | None) -> pa.Table:
        new = [r for r in self.rows if n is None or r[0] > n]
        return pa.table({c: pa.array([r[i] for r in new], pa.int64()) for i, c in enumerate("nk")})


def rows(*ks: int) -> Rows:
    return Rows(*((k, k) for k in ks))


def held(path: Path) -> list[int]:
    from deltalake import DeltaTable

    return sorted(r["k"] for r in DeltaTable(str(path)).to_pyarrow_table().to_pylist())


class Job:
    """`node` over the rows, and `below` over its sink, in one job."""

    def __init__(self, at: Path, source: Rows, condition: Any, engine: str = "duckdb") -> None:
        self.at, self.source, self.condition, self.engine = at, source, condition, engine
        self.start()

    def start(self) -> None:
        c = self.condition
        node = sv.transform(requires={"events": [c, ibis._.k < 100]})(self.node_step())
        below = sv.transform(requires={"node": [c]}, ensures=[c])(self.below_step())
        events = from_query(self.source.since, cursor_on="n", name="events")
        self.stored = node(events).write(DeltaSink(str(self.at / "node"), name="node"))
        self.job = sv.group(below(self.stored).write(DeltaSink(str(self.at / "below"))))

    def node_step(self) -> Any:
        def node(events: Any) -> Any:
            return events.select("n", "k")

        return node

    def below_step(self) -> Any:
        def below(node: Any) -> Any:
            return node.select("k")

        return below

    def refresh(self) -> str:
        """How `below` started."""
        report = self.job.refresh(engine=self.engine)
        assert report.outcome == "ok"
        return str(report.nodes[-1].started)


SAID = "on node: checked on its stored rows and on each batch"


@pytest.mark.parametrize("engine", PROFILED)
def test_the_stored_rows_are_counted(tmp_path: Path, engine: str) -> None:
    source = rows(1, 2)
    job = Job(tmp_path, source, CAP, engine)
    assert SAID not in job.refresh()
    source.rows = rows(2, 3).rows
    job.start()
    assert f"max_rows(3) {SAID}" in job.refresh()
    assert held(tmp_path / "below") == [1, 2, 3]
    source.rows += rows(4).rows
    for _restarted in range(2):
        with pytest.raises((PostconditionError, PreconditionError), match="max_rows"):
            job.refresh()
        assert held(tmp_path / "below") == [1, 2, 3]
        job.start()


def test_a_job_that_never_restarted_has_it_proved(tmp_path: Path) -> None:
    source = rows(1, 2)
    job = Job(tmp_path, source, CAP)
    job.refresh()
    source.rows = rows(2, 3).rows
    assert SAID not in job.refresh()


def test_it_goes_on_after_several_restarts(tmp_path: Path) -> None:
    """What it checks isn't a change of its contract."""
    source = rows(1)
    for k in (2, 3):
        job = Job(tmp_path, source, CAP)
        started = job.refresh()
        source.rows = rows(k).rows
    job.refresh()
    assert "resumed from" in started
    assert SAID in started
    assert held(tmp_path / "below") == [1, 2, 3]


class Hides(Job):
    """`node` doesn't pass the key on, so its stored rows don't show it."""

    def node_step(self) -> Any:
        def node(events: Any) -> Any:
            return events.select("n", k=events.k + 10)

        return node


@pytest.mark.parametrize("engine", PROFILED)
def test_a_key_that_the_stored_rows_do_not_show(tmp_path: Path, engine: str) -> None:
    source = Rows((1, 1), (2, 2))
    job = Hides(tmp_path, source, KEY, engine)
    job.refresh()
    source.rows = [(2, 2)]
    job.start()
    assert f"unique(k) {SAID}" in job.refresh()
    source.rows.append((3, 1))  # the key of the row that was purged
    with pytest.raises((PostconditionError, PreconditionError), match="unique"):
        job.refresh()
    assert held(tmp_path / "below") == [11, 12]


def test_a_key_that_the_node_passes_on_stays_proved(tmp_path: Path) -> None:
    source = Rows((1, 1), (2, 2))
    job = Job(tmp_path, source, KEY)
    job.refresh()
    source.rows = [(2, 2)]
    job.start()
    assert SAID not in job.refresh()
    source.rows.append((3, 1))
    with pytest.raises(PreconditionError):  # of `node`, which has the stored keys
        job.refresh()
    assert held(tmp_path / "below") == [1, 2]


def test_a_node_that_another_job_wrote_starts_over(tmp_path: Path) -> None:
    """Another job writes `node` alone. In this one `node` goes on from that record, so
    `below`, whose own state is still right, starts again to check what fell."""
    source = rows(1)
    job, other = Job(tmp_path, source, CAP), Job(tmp_path, source, CAP)
    assert SAID not in job.refresh()
    other.stored.refresh(engine=other.engine)
    source.rows += rows(2).rows
    other.stored.refresh(engine=other.engine)
    source.rows += rows(3).rows
    started = job.refresh()  # reads rows 2 and 3 at once
    assert SAID in started
    assert "a stored node it reads started again" in started
    assert held(tmp_path / "below") == [1, 2, 3]
    source.rows += rows(4).rows
    with pytest.raises((PostconditionError, PreconditionError)):
        job.refresh()
    assert held(tmp_path / "below") == [1, 2, 3]


def test_a_step_in_between_is_seen(tmp_path: Path) -> None:
    """The condition is of the table that an unstored step of `below` reads."""
    source = rows(1, 2)

    @sv.transform(requires={"events": [CAP]})
    def node(events: Any) -> Any:
        return events.select("k")

    @sv.transform(requires={"node": [CAP]}, ensures=[CAP])
    def step(node: Any) -> Any:
        return node.select("k")

    @sv.transform(requires={"step": [CAP]}, ensures=[CAP])
    def below(step: Any) -> Any:
        return step.select("k")

    def start() -> Any:
        events = from_query(source.since, cursor_on="n", name="events")
        stored = node(events).write(DeltaSink(str(tmp_path / "node"), name="node"))
        return sv.group(below(step(stored)).write(DeltaSink(str(tmp_path / "below"))))

    start().refresh()
    source.rows = rows(2, 3).rows
    job = start()
    assert SAID in str(job.refresh().nodes[-1].started)
    source.rows += rows(4).rows
    with pytest.raises((PostconditionError, PreconditionError)):
        job.refresh()
    assert held(tmp_path / "below") == [1, 2, 3]


def test_without_a_condition_nothing_is_proved(tmp_path: Path) -> None:
    """`below` states nothing about `node`, so its `ensures` was never proved from the
    source: it can only be checked, and is, before a restart and after it."""
    source = rows(1, 2)
    node = sv.transform(requires={"events": [CAP]})(lambda events: events.select("k"))

    def start(on_unproved: Any) -> Any:
        below = sv.transform(ensures=[CAP], on_unproved=on_unproved)(lambda node: node.select("k"))
        events = from_query(source.since, cursor_on="n", name="events")
        stored = node(events).write(DeltaSink(str(tmp_path / "node"), name="node"))
        return sv.group(below(stored).write(DeltaSink(str(tmp_path / "below"))))

    with pytest.raises(VerificationError):
        start("error")
    start("check").refresh()
    source.rows = rows(2, 3).rows
    job = start("check")
    job.refresh()
    source.rows += rows(4).rows
    with pytest.raises(PostconditionError):
        job.refresh()
    assert held(tmp_path / "below") == [1, 2, 3]


class Sums:
    """`k`'s sum over a capped source, `ensures` proved from the cap, in jobs that may restart."""

    def __init__(self, at: Path, most: int, ensures: Any, semantics: str, engine: str) -> None:
        self.at, self.most, self.ensures = at / "sums", most, ensures
        self.semantics, self.engine = semantics, engine
        self.source = Rows()
        self.start()

    def start(self) -> None:
        def summed(events: Any) -> Any:
            return events.group_by("k").aggregate(s=events.k.sum(), n=events.count())

        node = sv.transform(
            requires={"events": [CAP, ibis._.k.between(0, self.most)]},
            ensures=self.ensures,
            semantics=self.semantics,  # type: ignore[arg-type]
        )(summed)
        events = from_query(
            self.source.since, cursor_on="n", name="events", schema=self.source.since(None).schema
        )
        self.node = node(events).write(DeltaSink(str(self.at), name="sums"))

    def refresh(self, *ns: int) -> list[int]:
        """The stored sums, after a refresh while the source returns the rows `ns`."""
        self.source.rows = [(n, self.most) for n in ns]
        self.node.refresh(engine=self.engine)
        return self.stored()

    def stored(self) -> list[int]:
        from deltalake import DeltaTable

        return [r["s"] for r in DeltaTable(str(self.at)).to_pyarrow_table().to_pylist()]


#: A sum that the cap keeps in its type, and one that it keeps in a bound the node ensures.
CAPPED_SUMS = {"type": (2**61, []), "bound": (100, [ibis._.s <= 300, ibis._.n <= 3])}


@pytest.mark.parametrize("own", [False, True], ids=["portable", "own"])
@pytest.mark.parametrize("kind", CAPPED_SUMS)
@pytest.mark.parametrize("engine", PROFILED)
def test_a_stored_sum_that_outgrows_the_cap_stops(
    tmp_path: Path, engine: str, kind: str, own: bool
) -> None:
    """The cap bounds the rows a source still returns, and a stored sum may cover more (#6826,
    ruling 684, amendment D): no read passes the cap, the rows together do, and the refresh
    stops before it writes a sum that the cap doesn't bound."""
    most, ensures = CAPPED_SUMS[kind]
    sums = Sums(tmp_path, most, ensures, engine if own else "portable", engine)
    assert sums.refresh(1, 2) == [2 * most]
    assert sums.refresh(2, 3) == [3 * most]
    for _again in range(2):
        # The stored rows count towards the cap, which no read passes.
        with pytest.raises(PreconditionError, match="max_rows"):
            sums.refresh(3, 4)
        assert sums.stored() == [3 * most]
    # Started again, the job can't tell a stored sum of rows that are gone from a wrong one.
    sums.start()
    with pytest.raises(SinkKept):
        sums.refresh(3, 4)
    assert sums.stored() == [3 * most]


@pytest.mark.parametrize("own", [False, True], ids=["portable", "own"])
@pytest.mark.parametrize("kind", CAPPED_SUMS)
@pytest.mark.parametrize("engine", PROFILED)
def test_a_restarted_job_adds_to_no_sum_of_rows_that_are_gone(
    tmp_path: Path, engine: str, kind: str, own: bool
) -> None:
    """So no sum passes the cap by restarts either, though each run counts only the rows that
    the source returns."""
    most, ensures = CAPPED_SUMS[kind]
    sums = Sums(tmp_path, most, ensures, engine if own else "portable", engine)
    assert sums.refresh(1, 2) == [2 * most]
    for ns in ((2, 3), (3, 4)):
        sums.start()
        with pytest.raises(SinkKept):
            sums.refresh(*ns)
        assert sums.stored() == [2 * most]


@pytest.mark.parametrize("engine", PROFILED)
def test_a_refresh_refuses_a_source_past_the_cap_its_verdict_rests_on(
    tmp_path: Path, engine: str
) -> None:
    """Under the engine's own semantics too, whose verdict reads the cap (#6826)."""
    most, ensures = CAPPED_SUMS["bound"]
    sums = Sums(tmp_path, most, ensures, engine, engine)
    assert sums.refresh(1, 2, 3) == [3 * most]
    with pytest.raises(PreconditionError, match="max_rows"):
        sums.refresh(1, 2, 3, 4)
    assert sums.stored() == [3 * most]

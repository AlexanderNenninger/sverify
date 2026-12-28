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
from sverify.io import DeltaSink, from_query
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
    assert f"UNIQUE (k) {SAID}" in job.refresh()
    source.rows.append((3, 1))  # the key of the row that was purged
    with pytest.raises((PostconditionError, PreconditionError), match="UNIQUE"):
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


def test_a_node_that_starts_over_during_the_job(tmp_path: Path) -> None:
    """`node` alone loses its state, and resumes: `below` then checks, too."""
    source = rows(1, 2)
    job = Job(tmp_path, source, CAP)
    job.refresh()
    source.rows = rows(2, 3).rows
    job.refresh()
    job.stored._stage = None
    started = job.refresh()
    assert SAID in started
    assert "a stored node it reads started again" in started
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

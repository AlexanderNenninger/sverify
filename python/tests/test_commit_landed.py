"""A commit that landed though its call raised (#6026), such as with a Ctrl-C while
delta-rs commits: the table keeps every file that the commit names, and the next
refresh goes on from it, in the same job or a restarted one."""

from __future__ import annotations

import warnings
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest
from deltalake import DeltaTable, write_deltalake
from deltalake.exceptions import CommitFailedError
from deltalake.table import TableMerger
from ibis import _

import sverify as sv
from _engines import PROFILED
from sverify.errors import ConcurrentWriteError
from sverify.io import DeltaSink, DeltaSource
from sverify.io import delta as delta_io

FEED = {"delta.enableChangeDataFeed": "true"}


@sv.transform()
def counts(t: Any) -> Any:
    return t.group_by("g").aggregate(n=t.count())


@sv.transform()
def big(t: Any) -> Any:
    return t.filter(t.v > 1)  # `v > 1` is a CHECK, a commit of its own after a replacement's


NODES = {"counts": counts, "big": big}


def rows(*got: tuple[str, int]) -> pa.Table:
    return pa.table({"g": [g for g, _ in got], "v": pa.array([v for _, v in got], pa.int64())})


def want(name: str, given: list[tuple[str, int]]) -> list[tuple[Any, ...]]:
    if name == "big":
        return sorted(r for r in given if r[1] > 1)
    return sorted((g, sum(x == g for x, _ in given)) for g in {g for g, _ in given})


def held(path: Path) -> list[tuple[Any, ...]]:
    return sorted(tuple(r.values()) for r in DeltaTable(path).to_pyarrow_table().to_pylist())


def directories(path: Path) -> list[Path]:
    return sorted(p for p in path.glob("sverify-*") if p.is_dir())


def raising(
    monkeypatch: pytest.MonkeyPatch, error: BaseException, at: int = 1, lands: bool = True
) -> None:
    """The `at`-th commit of files raises `error`, after it landed unless not `lands`."""
    calls = iter(range(1, 100))

    def hooked(original: Callable[..., Any]) -> Callable[..., Any]:
        def commit(*args: Any, **kwargs: Any) -> Any:
            now = next(calls) == at
            out = original(*args, **kwargs) if lands or not now else None
            if now:
                raise error
            return out

        return commit

    # The files an engine wrote, a change as delta-rs's MERGE, and Arrow rows.
    for of, call in (
        (DeltaTable, "create_write_transaction"),
        (TableMerger, "execute"),
        (delta_io, "write_deltalake"),
    ):
        monkeypatch.setattr(of, call, hooked(getattr(of, call)))


@pytest.mark.parametrize("engine", PROFILED)
@pytest.mark.parametrize("restart", [False, True], ids=["same job", "restarted"])
@pytest.mark.parametrize("step", ["first", "replacement", "change"])
@pytest.mark.parametrize("name", NODES)
def test_a_landed_commit_keeps_its_files(
    tmp_path: Path, name: str, step: str, restart: bool, engine: str
) -> None:
    src, out = tmp_path / "t", tmp_path / "out"
    given = [("a", 1), ("b", 2), ("b", 3)]
    write_deltalake(src, rows(*given), configuration=FEED)

    def job() -> Any:
        return NODES[name](DeltaSource(str(src), name="t")).write(DeltaSink(str(out)))

    node = job()
    if step != "first":
        node.refresh(engine=engine)
        given.append(("c", 4))
        write_deltalake(src, rows(given[-1]), mode="append")
    if step == "replacement":  # of rows that another writer changed
        DeltaTable(out).delete("g = 'b'")
    with pytest.MonkeyPatch.context() as m:
        raising(m, KeyboardInterrupt())
        with pytest.raises(KeyboardInterrupt):
            node.refresh(engine=engine)
    assert held(out) == want(name, given)
    node = job() if restart else node
    write = node.refresh(engine=engine).writes[0]
    assert held(out) == want(name, given)
    if name == "counts" or step == "change":  # the commit had the record: it is the sink's own
        assert write.mode == "skipped"
    given.append(("a", 5))
    write_deltalake(src, rows(given[-1]), mode="append")
    assert node.refresh(engine=engine, audit=True).writes[0].mode == "merge"
    assert held(out) == want(name, given)


@pytest.mark.parametrize("error", [SystemExit(), OSError("lost"), CommitFailedError("lost")])
def test_any_error_after_a_landed_commit_keeps_its_files(
    tmp_path: Path, error: BaseException
) -> None:
    src, out = tmp_path / "t", tmp_path / "out"
    write_deltalake(src, rows(("a", 1)), configuration=FEED)
    node = counts(DeltaSource(str(src), name="t")).write(DeltaSink(str(out)))
    with pytest.MonkeyPatch.context() as m:
        raising(m, error)
        if isinstance(error, CommitFailedError):  # and yet the table has this very state
            assert node.refresh(engine="duckdb").writes[0].mode == "skipped"
        else:
            with pytest.raises(type(error)):
                node.refresh(engine="duckdb")
    assert held(out) == [("a", 1)]
    assert node.refresh(engine="duckdb").writes[0].mode == "skipped"


@pytest.mark.parametrize("engine", PROFILED)
@pytest.mark.parametrize("at", [1, 2])
def test_a_landed_commit_of_a_quarantine_keeps_its_files(
    tmp_path: Path, at: int, engine: str
) -> None:
    src, out, aside = tmp_path / "t", tmp_path / "out", tmp_path / "out_quarantine"
    write_deltalake(src, rows(("a", 1), ("b", -2)), configuration=FEED)
    kept = sv.transform(requires={"t": [_.v > 0]}, on_violation="quarantine")(
        lambda t: t.select("g", "v")
    )

    def job() -> Any:
        return kept(DeltaSource(str(src), name="t")).write(DeltaSink(str(out)))

    with pytest.MonkeyPatch.context() as m, warnings.catch_warnings():
        warnings.simplefilter("ignore")
        raising(m, KeyboardInterrupt(), at)
        with pytest.raises(KeyboardInterrupt):
            job().refresh(engine=engine)
    job().refresh(engine=engine)
    assert held(out) == [("a", 1)]
    [row] = DeltaTable(aside).to_pyarrow_table().to_pylist()
    assert '{"g": "b", "v": -2}' in row.values()


@pytest.mark.parametrize("engine", PROFILED)
def test_a_commit_that_failed_leaves_no_files(tmp_path: Path, engine: str) -> None:
    """Nothing else removes them: a vacuum takes only files that a commit removed."""
    src, out = tmp_path / "t", tmp_path / "out"
    write_deltalake(src, rows(("a", 1)), configuration=FEED)
    node = counts(DeltaSource(str(src), name="t")).write(DeltaSink(str(out)))
    with pytest.MonkeyPatch.context() as m:
        for _try in range(2):  # a lost race is tried once more (#5867)
            raising(m, CommitFailedError("lost the race"), lands=False)
        with pytest.raises(ConcurrentWriteError):
            node.refresh(engine=engine)
    assert not directories(out)
    node.refresh(engine=engine)
    assert held(out) == [("a", 1)] and len(directories(out)) == 1


def test_an_unread_log_keeps_the_files(tmp_path: Path) -> None:
    src, out = tmp_path / "t", tmp_path / "out"
    write_deltalake(src, rows(("a", 1)), configuration=FEED)
    node = counts(DeltaSource(str(src), name="t")).write(DeltaSink(str(out)))

    def unread(path: str) -> list[str]:
        raise PermissionError(path)

    with pytest.MonkeyPatch.context() as m:
        raising(m, OSError("lost"), lands=False)
        m.setattr(delta_io.os, "listdir", unread)
        with pytest.raises(OSError, match="lost"):
            node.refresh(engine="duckdb")
    assert len(directories(out)) == 1


@pytest.mark.parametrize("engine", PROFILED)
@pytest.mark.parametrize("step", ["first", "replacement", "change"])
def test_a_landed_iceberg_commit_keeps_its_files(tmp_path: Path, step: str, engine: str) -> None:
    pytest.importorskip("pyiceberg")
    from pyiceberg.catalog.sql import SqlCatalog

    from sverify.io import IcebergSink

    warnings.filterwarnings("ignore", module="pyiceberg")
    cat = SqlCatalog("t", uri=f"sqlite:///{tmp_path}/c.db", warehouse=f"file://{tmp_path}")
    cat.create_namespace("db")
    src = tmp_path / "t"
    write_deltalake(src, rows(("a", 1), ("b", 2)), configuration=FEED)

    def job() -> Any:
        return counts(DeltaSource(str(src), name="t")).write(IcebergSink(cat, "db.out"))

    def stored() -> list[tuple[Any, ...]]:
        return sorted(
            tuple(r.values()) for r in cat.load_table("db.out").scan().to_arrow().to_pylist()
        )

    if step != "first":
        job().refresh(engine=engine)
        write_deltalake(src, rows(("b", 3)), mode="append")
    if step == "replacement":
        cat.load_table("db.out").delete("g = 'a'")
    commit: Callable[..., Any] = cat.commit_table

    def landed(*args: Any) -> Any:
        commit(*args)
        raise KeyboardInterrupt

    with pytest.MonkeyPatch.context() as m:
        m.setattr(cat, "commit_table", landed)
        with pytest.raises(KeyboardInterrupt):
            job().refresh(engine=engine)
    expected = [("a", 1), ("b", 1 if step == "first" else 2)]
    assert stored() == expected
    assert job().refresh(engine=engine).writes[0].mode == "skipped"
    assert stored() == expected

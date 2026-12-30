"""A check runs whatever the columns it reads are called (#6512): the statements that count for
it name columns of their own, which a key could have."""

from __future__ import annotations

from typing import Any

import pyarrow as pa
import pytest

import sverify as sv
from _engines import PROFILED
from sverify.errors import PreconditionError
from sverify.io import Changes, StaticSource

#: What sverify's own statements call a count, a value, a table or a copy of a column, or did.
NAMES = [
    *("n", "rows", "v", "m", "p", "d", "w", "c", "c0", "k", "N"),
    *("t", "a", "b", "r", "z", "s", "near", "held", "count", "count_all"),
    *(
        "__sverify_n",
        "__SVERIFY_N",
        "__sverify_m",
        "__sverify_p",
        "__sverify_b0",
        "__sverify_b1",
        "__sverify_b2",
    ),
    *("__sverify_k0", "__sverify_one", "__sverify_row", "__sverify_r", "__sverify_qi", "__copy"),
]
#: The names that the Ibis statements give a column, for Spark, where a run takes longer.
SPARK_NAMES = ["n", "rows", "v", "m", "__sverify_n", "__SVERIFY_N", "__sverify_p", "__sverify_b0"]
CONDITIONS = {
    "unique": lambda c: sv.unique(c),
    "unique of two": lambda c: sv.unique("x", c),
    "rows_per": lambda c: sv.rows_per(c, at_most=1),
    "rows_per of two": lambda c: sv.rows_per("x", c, at_most=1),
    "ranges in": lambda c: sv.non_overlapping("lo", "hi", by=c),
    "ranges from": lambda c: sv.non_overlapping(c, "hi"),
    "ranges to": lambda c: sv.non_overlapping("lo", c),
    "references": lambda c: sv.references(c, to=("u", c)),
    "not null": lambda c: f'"{c}" IS NOT NULL',
}
#: The rows added to `_good` that break each condition once.
BAD: dict[str, dict[str, Any]] = {
    "unique": {"c": 1, "x": 9, "lo": 50, "hi": 60},
    "unique of two": {"c": 1, "x": 1, "lo": 50, "hi": 60},
    "rows_per": {"c": 1, "x": 9, "lo": 50, "hi": 60},
    "rows_per of two": {"c": 1, "x": 1, "lo": 50, "hi": 60},
    "ranges in": {"c": 1, "x": 9, "lo": 0, "hi": 60},
    "ranges from": {"c": 1, "x": 9, "lo": 50, "hi": 60},
    "ranges to": {"c": 1, "x": 9, "lo": -5, "hi": 60},
    "references": {"c": 7, "x": 9, "lo": 50, "hi": 60},
    "not null": {"c": None, "x": 9, "lo": 50, "hi": 60},
}


def _table(name: str, *rows: dict[str, Any]) -> pa.Table:
    schema = pa.schema({name if c == "c" else c: pa.int64() for c in ("c", "x", "lo", "hi")})
    return pa.table([pa.array([r[c] for r in rows]) for c in ("c", "x", "lo", "hi")], schema=schema)


def _good(name: str) -> pa.Table:
    """Two rows that meet each condition, also with `c` as an end of the range."""
    first = {"c": 1, "x": 1, "lo": 0, "hi": 2}
    return _table(name, first, {"c": 3, "x": 3, "lo": 2, "hi": 4})


def _on(engine: str) -> Any:
    pytest.importorskip(f"sverify_{engine}")
    if engine != "spark":
        return engine
    from spark_session import session

    return session()  # skips without pyspark or a JVM


@pytest.mark.parametrize("engine", PROFILED)
@pytest.mark.parametrize("kind", CONDITIONS)
def test_a_run_checks_a_condition_whatever_its_columns_are_called(kind: str, engine: str) -> None:
    on = _on(engine)
    con = sv.connect()
    for i, name in enumerate(NAMES if engine != "spark" else SPARK_NAMES):
        t, u = f"t{i}", f"u{i}"
        cond = CONDITIONS[kind](name)
        if kind == "references":
            cond = sv.references(name, to=(u, name))
        good = _good(name)
        con.put(t, good)
        con.put(u, good)
        tables = {t: con.table(t).schema(), u: con.table(u).schema()}
        report = sv.verify(f'SELECT "{name}", x FROM {t}', tables=tables, requires={t: [cond]})
        assert report.run(con, on).num_rows == 2, name
        con.put(t, pa.concat_tables([good, _table(name, BAD[kind])]))
        with pytest.raises(PreconditionError) as e:
            report.run(con, on)
        if kind.startswith("unique"):
            assert e.value.rows is not None and e.value.rows.num_rows == 2, name


@pytest.mark.parametrize("engine", PROFILED)
@pytest.mark.parametrize("kind", ["unique", "unique of two", "not null"])
def test_a_pipeline_checks_a_condition_whatever_its_columns_are_called(
    kind: str, engine: str
) -> None:
    """The first build, a batch that keeps the condition and one that breaks it, for the conditions
    that a pipeline checks on a batch (#219)."""
    on = _on(engine)
    for name in NAMES if engine != "spark" else SPARK_NAMES[:4]:
        source = StaticSource(_good(name), name="t")
        requires: Any = {"t": [CONDITIONS[kind](name)]}
        step: Any = sv.transform(requires=requires)(lambda t, name=name: t.select(name, "x"))
        node = step(source)
        node.refresh(engine=on)
        source.apply(Changes(inserts=_table(name, {"c": 5, "x": 5, "lo": 100, "hi": 200})))
        node.refresh(engine=on)
        assert node.to_arrow().num_rows == 3, name
        with pytest.raises(PreconditionError):
            source.apply(Changes(inserts=_table(name, BAD[kind])))
            node.refresh(engine=on)

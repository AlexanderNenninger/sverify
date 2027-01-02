"""Polars's store (#173 N6, #1329, N14): a view's state as parts of Parquet
files that Polars writes and scans lazily, never as a table in the Python
process.

The parts, their lifetimes, the compaction rule and the exits that add them up
are `sverify._parts`; this module is what Polars supplies to it
(`PolarsBackend`). Polars computes a frame lazily and streams it into a file
(`sink_parquet`), so a state larger than memory is never held whole.
"""

from __future__ import annotations

import contextlib
import os
import threading
from collections.abc import Iterator, Sequence
from typing import TYPE_CHECKING, Any

import pyarrow as pa

from sverify.engines import Scan
from sverify.engines import UnsupportedError as Unsupported
from sverify.engines.parts import (
    MERGE_A,
    MERGE_B,
    WEIGHT,
    Backend,
    Lazy,
    Part,
    PartsRows,
    PartsStore,
    double_of,
    fresh,
    holding,
    misfit,
    part_files,
    probed_footer_type,
    to_schema,
)
from sverify.engines.plan import function_names, objects
from sverify_duckdb.scan import reaches, read_scan
from sverify_duckdb.weighted import WeightedSQL

# Polars loads where a store runs, not when sverify reads the plugins.
if TYPE_CHECKING:
    import polars as pl

_OVERFLOW = "a row's weight sum leaves 64 bits"

#: The read-ahead of the store's own scans of its parts, in row groups
#: (`polars-streaming-parquet-memory`): by default Polars reads ahead in
#: proportion to the file, so a small change's refresh held memory in
#: proportion to the state (#4125, ruling 453).
PREFETCH = "POLARS_ROW_GROUP_PREFETCH_SIZE"
PREFETCH_ROW_GROUPS = "4"

_capping = threading.Lock()
_capped = 0  # store runs under the store's cap, in every thread


def _dtype(f: pa.Field) -> pl.DataType:
    import polars as pl

    return pl.from_arrow(pa.schema([f]).empty_table()).schema[f.name]  # type: ignore[union-attr]


def _col(name: str) -> pl.Expr:
    """The column called `name`, whole: `pl.col` reads `*` and `^x$` as a
    wildcard and a regular expression."""
    import polars.selectors as cs

    return cs.by_name(name).as_expr()


def _typed(frame: pl.LazyFrame, names: Sequence[str], schema: pa.Schema) -> pl.LazyFrame:
    """The columns `names` of `frame`, by position in the names and types of `schema`."""
    columns = zip(names, schema, strict=True)
    return frame.select([_col(n).cast(_dtype(f)).alias(f.name) for n, f in columns])


def _key(e: pl.Expr, t: pa.DataType) -> pl.Expr:
    """A key column as the model compares it: `-0.0` as `0.0` (Polars's joins
    already make every NaN one value, polars-nan-equality)."""
    import polars as pl

    if not pa.types.is_floating(t):
        return e
    return pl.when(e == 0.0).then(pl.lit(0.0, pl.Float64)).otherwise(e)


@holding(lambda: _capping)
def _cap() -> bool:
    """Cap the read-ahead, unless the user has set it, also while another run is
    capped; whether it is capped."""
    global _capped
    found = os.environ.get(PREFETCH)
    mine = found is None or (_capped > 0 and found == PREFETCH_ROW_GROUPS)
    if mine:
        _capped += 1
        os.environ[PREFETCH] = PREFETCH_ROW_GROUPS
    return mine


@holding(lambda: _capping)
def _uncap() -> None:
    global _capped
    _capped -= 1
    if not _capped and os.environ.get(PREFETCH) == PREFETCH_ROW_GROUPS:
        del os.environ[PREFETCH]  # unless the user set it meanwhile


class PolarsBackend(Backend):
    """Polars's frames (`LazyFrame`)."""

    @contextlib.contextmanager
    def sized(self, parts: Sequence[Part] = ()) -> Iterator[None]:
        """Caps Polars's Parquet read-ahead (`PREFETCH`) while the store runs
        a query over its parts, and puts back what was there after, on
        failure too. Polars reads it when a scan starts, so the cap holds for
        this run's scans; a scan that another thread starts meanwhile takes
        it too, which changes no result. A value the user set is left alone,
        and nothing is set for the user's own queries."""
        mine = _cap()
        try:
            yield
        finally:
            if mine:
                _uncap()

    def write(
        self, frame: pl.LazyFrame, schema: pa.Schema, path: str, *, merged: bool = False
    ) -> None:
        import polars as pl

        from sverify_polars import engine

        if "://" in path:  # the directory is made, listed and deleted with `os`
            raise ValueError(
                f"SVERIFY_STATE_LOCATION names a URI ({path.rsplit('/', 2)[0]}), and on Polars a "
                "view's state is kept in a local directory: name a directory, or refresh on "
                "Spark (#5829)"
            )
        frame = _typed(frame, frame.collect_schema().names(), schema)
        os.makedirs(path)
        file = os.path.join(path, "part.parquet")
        with self.sized():
            engine.sink_parquet(frame, file)
            # The merge runs with its own guard off: a weight sum that leaves
            # 64 bits comes out NULL, which is checked natively on the written
            # weights, one `any()`.
            if (
                merged
                and pl.scan_parquet(file, glob=False)
                .select(pl.col(WEIGHT).is_null().any())
                .collect()
                .item()
            ):
                raise engine.SumOverflow(_OVERFLOW)

    def write_files(self, frame: pl.LazyFrame, schema: pa.Schema, directory: str) -> list[str]:
        import polars as pl

        given = frame.collect_schema()
        names = given.names()
        # A cast to Float32 rounds: a column that holds one is read once more, to raise instead.
        back, held = [], []
        for n, f in zip(names, schema, strict=True):
            if given[n] != _dtype(f) and (double := double_of(f.type)) != f.type:
                wide = _dtype(f.with_type(double))
                back.append(_col(n).cast(_dtype(f)).cast(wide).ne_missing(_col(n).cast(wide)).any())
                held.append(f)
        if back:
            lost = frame.select(back).collect(engine="streaming").row(0)
            for f, rounds in zip(held, lost, strict=True):
                if rounds:
                    raise ValueError(misfit(f))
        frame = _typed(frame, names, schema)
        # The Arrow schema carries NOT NULL and Iceberg's field ids
        # (`PARQUET:field_id`) into the file, in Polars's own Arrow types, but for a time:
        # Polars's has nanoseconds, and a table format's has microseconds (#7061).
        own = pl.DataFrame(schema=frame.collect_schema()).to_arrow().schema
        types = [
            f.type if pa.types.is_time(f.type) else o.type for f, o in zip(schema, own, strict=True)
        ]
        arrow = pa.schema([f.with_type(t) for f, t in zip(schema, types, strict=True)])
        os.makedirs(directory)
        file = os.path.join(directory, "part-0.parquet")
        frame.sink_parquet(file, engine="streaming", arrow_schema=arrow)
        return [file]

    def read(self, parts: Sequence[Part], schema: pa.Schema) -> pl.LazyFrame:
        import polars as pl

        files = [f for p in parts for f in part_files(p.path)]
        return pl.scan_parquet(files, glob=False).select([_col(n) for n in schema.names])

    def run(self, plan: str, schema: pa.Schema, a: pl.LazyFrame, b: pl.LazyFrame) -> pl.LazyFrame:
        from sverify_polars import engine

        return engine.to_lazy(plan, {MERGE_A: a, MERGE_B: b}, guards=False, rows="multiset")

    def arrow(self, frame: pl.LazyFrame, schema: pa.Schema, *, merged: bool = False) -> pa.Table:
        from sverify_polars import engine

        with self.sized():
            rows = engine.collect(frame).to_arrow().rename_columns(schema.names)
            table = to_schema(rows, schema)
        if merged and WEIGHT in schema.names and table.column(WEIGHT).null_count:
            raise engine.SumOverflow(_OVERFLOW)
        return table

    def frame(self, table: pa.Table) -> pl.LazyFrame:
        import polars as pl

        return pl.from_arrow(table).lazy()  # type: ignore[union-attr]

    def measure(self, path: str, weighted: bool) -> tuple[int, int | None, int | None]:
        import polars as pl

        lf = pl.scan_parquet(part_files(path), glob=False)
        if not weighted:
            return int(lf.select(pl.len()).collect().item()), None, None
        w = pl.col(WEIGHT)
        r = lf.select(pl.len(), w.min().alias("low"), w.max().alias("high")).collect().row(0)
        return int(r[0]), r[1], r[2]

    def with_weight(self, frame: pl.LazyFrame, weight: int) -> pl.LazyFrame:
        import polars as pl

        return frame.with_columns(pl.lit(weight, pl.Int64).alias(WEIGHT))

    def negate(self, frame: pl.LazyFrame) -> pl.LazyFrame:
        import polars as pl

        return frame.with_columns(-pl.col(WEIGHT))

    def union(self, a: pl.LazyFrame, b: pl.LazyFrame) -> pl.LazyFrame:
        import polars as pl

        return pl.concat([a, b], how="vertical")

    def copies(self, frame: pl.LazyFrame, names: Sequence[str]) -> pl.LazyFrame:
        import polars as pl

        tag = fresh("__copy", [*names, WEIGHT])
        return (
            frame.with_columns(pl.int_ranges(0, pl.col(WEIGHT)).alias(tag))
            .explode(tag)
            .select([_col(n) for n in names])
        )

    def filtered(
        self,
        left: pl.LazyFrame,
        schema: pa.Schema,
        columns: Sequence[str],
        keys: pl.LazyFrame,
        *,
        anti: bool,
    ) -> pl.LazyFrame:

        names = keys.collect_schema().names()
        types = [schema.field(c).type for c in columns]
        taken = set(schema.names)
        lk: list[str] = []
        for i in range(len(columns)):
            lk.append(fresh(f"__k{i}", taken))
            taken.add(lk[-1])
        marked = left.with_columns(
            [_key(_col(c), t).alias(k) for c, t, k in zip(columns, types, lk, strict=True)]
        )
        right = keys.select(
            [
                _key(_col(n).cast(_dtype(schema.field(c))), t).alias(k)
                for n, c, t, k in zip(names, columns, types, lk, strict=True)
            ]
        ).unique()
        return marked.join(right, on=lk, how="anti" if anti else "semi", nulls_equal=True).drop(lk)

    def split(self, frame: pl.LazyFrame, column: str, cutoff: Any) -> tuple[int, pl.LazyFrame]:

        from sverify_polars import engine

        old = frame.filter(_col(column) <= cutoff)
        with engine.raising_issues(), self.sized():
            gone = old.select(_col(column).n_unique()).collect()
        return int(gone.item()), frame.filter(_col(column) > cutoff)

    def duplicates(
        self, frame: pl.LazyFrame, schema: pa.Schema, cols: Sequence[str], limit: int
    ) -> tuple[int, pa.Table]:
        import polars as pl

        # Polars groups NULLs together and every NaN as one; `_key` makes `-0.0` `0.0`.
        keys = [_key(_col(c), schema.field(c).type) for c in cols]
        count = fresh("__n", cols)
        with self.sized():
            n = (
                frame.group_by(keys)
                .agg(pl.len().alias(count))
                .select((pl.col(count) - 1).sum())
                .collect()
                .item()
            )
        rows = schema.empty_table()
        if n and limit:
            dup = frame.filter(pl.len().over(keys) > 1).head(limit)
            rows = self.arrow(dup, schema)
        return int(n or 0), rows


BACKEND = PolarsBackend()


def lazy_plan(lf: pl.LazyFrame) -> Lazy:
    """The result of a translated plan, to be written by the merge that adds
    it to the state: its Arrow schema from the frame's own (an empty collect)."""
    return Lazy(lf, lf.head(0).collect().to_arrow().schema, BACKEND)


class PolarsStore(PartsRows, WeightedSQL, PartsStore):
    """A view's state as parts of Parquet files that Polars writes."""

    @classmethod
    def limits(cls, budget: str) -> str | None:
        # Polars has no memory cap sverify can set (#783).
        return "the memory limit bounds DuckDB and Spark's driver; it does not reach Polars"

    @classmethod
    def refuse_plan(cls, plan: dict) -> None:
        # polars-elem-rounding: a power by a column has other last digits where
        # one row is computed alone than where many are.
        fns = function_names(plan, Unsupported)
        for node in objects(plan.get("relations", [])):
            call = node.get("scalarFunction")
            if not isinstance(call, dict):
                continue
            name, _, sig = fns.get(call.get("functionReference", 0), "").partition(":")
            out = call.get("outputType") or {}
            if name != "power" or (sig and not sig.startswith("fp")) or "i64" in out:
                continue
            exponent = objects(call.get("arguments", [])[1:])
            if any("selection" in x or "subquery" in x for x in exponent):
                raise Unsupported(
                    "power(x, y) of doubles, where the exponent y isn't a constant: Polars "
                    "gives one row other last digits than many rows (polars-elem-rounding), so a "
                    "refresh of a few rows can't take the stored ones back. Write the exponent as "
                    "a constant in the call, as in x ** 3.0, or refresh the node on DuckDB or "
                    "Spark (#6045)",
                    construct="function power",
                )

    def footer_bounds(self, t: pa.DataType) -> bool:
        # `polars-parquet-writer`: every probed type; NaN is left out of a
        # double's bounds, and -0.0 is below 0.0 in them.
        return probed_footer_type(t)

    def default_backend(self) -> Backend:
        return BACKEND

    def reads(self, scan: Scan, engine: object) -> bool:
        from sverify_polars.scan import same_structs

        return reaches(scan) and same_structs(scan)

    def read(self, scan: Scan) -> pa.Table:
        return read_scan(scan)

    def ibis(self) -> Any:
        from sverify_duckdb.engine import ibis_tables

        return ibis_tables()

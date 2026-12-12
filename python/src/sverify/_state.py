"""Where a view keeps its state, and the plan that adds states up (#173).

Internal: not part of sverify's public API.

A view's state (`IncrementalView.state`) is a weighted table
(`sverify._weighted`): its rows, each once, with its number of copies. The
engine a pipeline runs on keeps it, in its own form: its plugin's `Runtime`
(`ProfilePlugin.runtime`; `store_for`). sverify holds no state of its own and
picks no store (#1189, #1288). DuckDB's (`sverify_duckdb.DuckDBStore`)
is a table DuckDB holds between calls (`Resident`), so the state never passes
through Python; Polars's and Spark's are parts of Parquet files the engine
writes and reads (`sverify._parts`).

Whatever the store, weighted tables are added up by one plan (`Merger`):
the union of two of them, grouped by every column, with the weights summed
and the groups of weight 0 left out. Lean checks it and writes it like any
other plan, so each engine's lowering groups rows as the model compares them
(one NaN, `-0.0` equal to `0.0`, NULLs equal to each other, lists by their
elements), and a store for another engine runs the same plan there. Where a
lowering refuses it (struct columns, #94), the rows are added up in Arrow
with the store's `Runtime.consolidated`, which groups them the same way.

The store's other operations (setting, negating and expanding weights)
compare no values, so each store does them its own way.
"""

from __future__ import annotations

import pyarrow as pa

from sverify._store import State, store_for
from sverify._weighted import WEIGHT, arrow_of, by_keys
from sverify.profiles import MERGE_A, MERGE_B, Runtime

__all__ = ["Merger", "State", "arrow_of", "by_keys", "store_for"]


class Merger:
    """Adds up weighted tables with `schema` (the rows' columns, then
    `WEIGHT`) by the plan Lean checked, run on the engine of `store` over the
    tables of `con`.

    Attributes:
        refused: Why the plan could not be written or run, if it could not:
            the tables are then added up in Arrow.
    """

    def __init__(self, con, schema: pa.Schema, store: Runtime):
        self.con, self.schema, self.store = con, schema, store
        self._plan: str | None = None
        self.refused: str | None = None

    def plan(self) -> str | None:
        """The plan, written by Lean on first use; None if it was refused."""
        from sverify.engine import plan_json, written_plan

        if self._plan is None and self.refused is None:
            con = self.con
            try:
                for name in (MERGE_A, MERGE_B):
                    con.put(name, self.schema.empty_table())
                a, b = con.table(MERGE_A), con.table(MERGE_B)
                u = a.union(b, distinct=False)
                keys = [c for c in self.schema.names if c != WEIGHT]
                total = u.group_by(keys).aggregate(**{WEIGHT: u[WEIGHT].sum()})
                self._plan = written_plan(plan_json(con, total.filter(total[WEIGHT] != 0)))
            except Exception as e:  # noqa: BLE001 - any refusal: add up in Arrow
                self.refused = f"{type(e).__name__}: {e}"
            finally:
                for name in (MERGE_A, MERGE_B):
                    con.drop(name)
        return self._plan

    def __call__(self, a: State, b: State | None = None, *, keep: bool = False) -> State:
        """`a` plus `b` (default: nothing), consolidated: as the store's own
        state with `keep`, else as an Arrow table. The store runs the plan on
        its engine (`Runtime.merge`)."""
        from sverify.sql.core import Unsupported

        b = self.schema.empty_table() if b is None else b
        plan = self.plan()
        if plan is not None:
            try:
                return self.store.merge(plan, self.schema, a, b, keep=keep)
            except Unsupported as e:
                self.refused = f"{type(e).__name__}: {e}"
        merged = self.store.consolidated(
            _arrow(a).cast(self.schema), _arrow(b).cast(self.schema)
        )
        if keep:
            return self.store.kept(merged)
        return merged


def _arrow(z: State) -> pa.Table:
    """`z` as an Arrow table; a `Lazy` (a frame its engine hasn't computed)
    is computed by its own backend."""
    from sverify._parts import Lazy

    if isinstance(z, Lazy):
        return z.backend.arrow(z.frame, z.schema)
    return arrow_of(z)

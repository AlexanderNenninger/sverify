"""Where a view keeps its state, and the plan that adds states up (#173).

Internal: not part of sverify's public API.

A view's state (`IncrementalView.state`) is a weighted table
(`sverify._weighted`): its rows, each once, with its number of copies. The
engine a pipeline runs on keeps it, in its own form: its plugin's `Store`
(`EnginePlugin.store`; `store_for`). sverify holds no state of its own and
picks no store (#1189, #1288). DuckDB's (`sverify_duckdb.DuckDBStore`)
is a table DuckDB holds between calls (`sverify_duckdb.database.Resident`),
so the state never passes through Python; Polars's and Spark's are parts of
Parquet files the engine writes and reads (`sverify._parts`).

Whatever the store, weighted tables are added up by one plan (`Merger`):
the union of two of them, grouped by every column, with the weights summed
and the groups of weight 0 left out. Lean checks it and writes it like any
other plan, so each engine's lowering groups rows as the model compares them
(one NaN, `-0.0` equal to `0.0`, NULLs equal to each other, lists by their
elements), and a store for another engine runs the same plan there.

Where no plan adds the states up, the rows are added up in Arrow, in the
driver's memory, with the store's `Store.consolidated`, and the refresh
says so when it builds the view's state (a `SverifyWarning`, once per
`Merger`). That is a view with an opaque
column (binary, map; D67 refuses one as a grouping key), or one whose
engine's lowering refuses the plan (a struct column on DuckDB, #94). Adding
up compares an opaque column's carried values for sameness only, outside any
plan; the view's plan never compares them, so the state holds its rows and
counts (ruling 438). A store whose states the driver must not hold refuses
instead (Spark off a local session).

The store's other operations (setting, negating and expanding weights)
compare no values, so each store does them its own way.
"""

from __future__ import annotations

import pyarrow as pa

from sverify._plugins import MERGE_A, MERGE_B, Store
from sverify._store import State, store_for
from sverify._weighted import WEIGHT, arrow_of, by_keys

__all__ = ["Merger", "State", "arrow_of", "by_keys", "store_for"]


class Merger:
    """Adds up weighted tables with `schema` (the rows' columns, then
    `WEIGHT`) by the plan Lean checked, run on the engine of `store` over the
    tables of `con`. `name` says whose states they are, for the warning.

    Attributes:
        refused: Why the plan could not be written or run, if it could not:
            the tables are then added up in Arrow, in the driver's memory.
    """

    def __init__(self, con, schema: pa.Schema, store: Store, name: str = "a view"):
        self.con, self.schema, self.store, self.name = con, schema, store, name
        self._plan: str | None = None
        self.refused: str | None = None
        self._warned = False
        # Why the states are added up in the driver, in the user's words.
        self._why = "the engine refuses the plan that adds it up"

    def plan(self) -> str | None:
        """The plan, written by Lean on first use; None if it was refused."""
        from sverify.engine import plan_json, written_plan

        if self._plan is None and self.refused is None:
            if (f := _opaque_field(self.schema)) is not None:
                # Refused by design (D67): no checker call needed.
                self.refused = self._why = (
                    f"column `{f.name}` ({f.type}) is a type sverify carries but never "
                    "compares, so no plan groups by it"
                )
                return None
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
        its engine (`Store.merge`).

        Raises:
            UnsupportedError: No plan adds the states up and their engine
                keeps them off the driver (a Spark cluster or Connect session).
        """
        from sverify.sql.core import Unsupported

        b = self.schema.empty_table() if b is None else b
        plan = self.plan()
        if plan is not None:
            try:
                return self.store.merge(plan, self.schema, a, b, keep=keep)
            except Unsupported as e:
                self.refused = f"{type(e).__name__}: {e}"
        self._refuse_off_driver(a, b, keep=keep)
        self._warn()
        merged = self.store.consolidated(_arrow(a).cast(self.schema), _arrow(b).cast(self.schema))
        if keep:
            return self.store.kept(merged)
        return merged

    def _refuse_off_driver(self, *states: State, keep: bool) -> None:
        """Refuse, before any row is read, to add up states that their engine
        keeps off the driver (ruling 438, C4). With `keep`, states that are
        Arrow tables (a resumed record's rows) make a state the engine keeps
        too, which every later refresh would refuse: refused here, on the
        first (#4321)."""
        from sverify._parts import Lazy, PartsState, PartsStore
        from sverify.sql.core import Unsupported

        backends = [z.backend for z in states if isinstance(z, PartsState | Lazy)]
        if keep and not backends and isinstance(self.store, PartsStore):
            backends = [self.store.default_backend()]
        for backend in backends:
            if why := backend.kept_off_driver():
                raise Unsupported(
                    f"{self.name}: no plan adds its state up ({self._why}), and {why}, "
                    "or drop the column from the maintained view and join it back by "
                    "key downstream"
                )

    def _warn(self) -> None:
        """Say once that the states are added up in the driver's memory."""
        if self._warned:
            return
        import warnings

        from sverify._unsupported import SverifyWarning

        self._warned = True
        warnings.warn(
            f"{self.name}: its state is added up in the driver's memory, not by the engine: "
            f"{self._why}",
            SverifyWarning,
            stacklevel=3,
        )


def _opaque_field(schema: pa.Schema) -> pa.Field | None:
    """The first column whose type holds an opaque type (D67), if any."""
    import ibis

    from sverify._plan_read import holds_opaque
    from sverify.plan_json import type_json

    return next((f for f in schema if holds_opaque(type_json(ibis.dtype(f.type)))), None)


def _arrow(z: State) -> pa.Table:
    """`z` as an Arrow table; a `Lazy` (a frame its engine hasn't computed)
    is computed by its own backend."""
    from sverify._parts import Lazy

    if isinstance(z, Lazy):
        return z.backend.arrow(z.frame, z.schema)
    return arrow_of(z)

"""sverify's DuckDB engine (#1189): its SQL dialect (`sverify_duckdb.dialect`,
`DUCKDB`), its runner on the process's database (`sverify_duckdb.engine`), the
lowering, whose entries are proved against a model of DuckDB's functions,
and the table store (`DuckDBStore`),
registered as the `ProfilePlugin` `PLUGIN` under the entry-point group
`sverify.profiles`. DuckDB is sverify's default engine.

DuckDB's settings (duckdb-exec-settings): sverify runs each plan on a cursor
of its own on the process's database (`sverify_duckdb.engine`), so a session's `SET` on another
cursor leaves it alone; `SET GLOBAL` reaches it, and that is what the check
sees. Not checked, since no choice depends on them: display settings, threads
(the order of a double `SUM`, `sum_order`, which every route allows within
the plan's bound), and `TimeZone` and `Calendar`, which the written SQL never
reads: an instant (a UTC-zoned timestamp, #1725) is only compared, ordered,
grouped and aggregated, which are zone-free (duckdb-time-zones), and its
conversions, and in SQL its calendar functions, are refused (the Ibis producer
writes a calendar function over the UTC wall clock, D69).
`dialect_compatibility_mode` and `regex_match_operator_semantics` wait on a
check of DuckDB's source.
"""

from __future__ import annotations

import contextlib
import json
import os
from collections.abc import Iterator, Sequence

# An engine built from main beside PyPI's sverify of the same version number
# fails deep inside sverify with a TypeError (#1585): check the interface first.
from importlib.metadata import version as _version
from importlib.util import find_spec
from typing import Any, Literal

import pyarrow as pa
from ibis.backends.sql.datatypes import DuckDBType

from sverify import profiles as _profiles

if getattr(_profiles, "PLUGIN_API", None) != 19:
    raise ImportError(
        f"{__name__.replace('_', '-')} {_version(__name__.replace('_', '-'))} "
        f"needs a sverify of its own build, found sverify {_version('sverify')}: "
        "install both from the same release (`pip install -U sverify sverify-duckdb`)"
    )

from sverify import (
    _duckdb,  # slice 5 moves it here (ruling 403, H-D)
    black_box,
)
from sverify._scan import Resident  # slice 5 moves it here (ruling 403, H-D)
from sverify.engines import Scan
from sverify.engines import UnsupportedError as Unsupported
from sverify.profiles import (
    MIN_MOD_GUARD,
    RANGE_GUARD,
    WEIGHT,
    Finite,
    Profile,
    ProfilePlugin,
    Runtime,
    Setting,
    SQLFrontEnd,
    probed_footer_type,
)
from sverify_duckdb.declared import refuse_base_table
from sverify_duckdb.scan import _q, duckdb_types, reaches, read_scan
from sverify_duckdb.weighted import WeightedSQL, _same_rows


def _refuse_round_digits(plan: Any) -> None:
    """Refuse `round(x, d)` of a double at `1 ≤ d ≤ 22` under DuckDB's semantics:
    DuckDB 2.0.1 lets the exact product decide a midpoint there, and the profile
    states 2.0.0's formula (duckdb-round-digits-3, #2825). Any frontend's plan:
    DuckDB's `Profile.refuse`."""
    from sverify import _plan_read
    from sverify.engines.plan import function_names
    from sverify.sql.lowering import rendered

    fns = function_names(plan, Unsupported)
    # The first `round` in plan order names the refusal.
    for node in _plan_read.objects(plan.get("relations", []), ordered=True):
        call = node.get("scalarFunction")
        if not isinstance(call, dict):
            continue
        name = fns.get(call.get("functionReference", 0), "")
        args = call.get("arguments", [])
        if _plan_read.base_name(name) != "round" or len(args) != 2:
            continue
        # A double unless the signature or the output type says otherwise (an Ibis
        # plan names `round` without a signature).
        out = call.get("outputType") or {}
        sig = name.partition(":")[2]
        if (sig and not sig.startswith("fp64")) or (out and "fp64" not in out):
            continue
        lit = (args[1].get("value") or {}).get("literal") or {}
        d = next((lit[k] for k in ("i8", "i16", "i32", "i64") if k in lit), None)
        if d is not None and int(d) in (rendered("duckdb", "UnFn.froundTo") or ()):
            raise Unsupported(
                f"round(x, {d}) of a double under semantics='duckdb': DuckDB 2.0.1 rounds "
                "a midpoint by the exact product at 1 to 22 digits, where the profile states "
                "2.0.0's round(x * 10^d) / 10^d (duckdb-round-digits-3); verify under "
                "'portable', or round to 0 or more than 22 digits (#2825)"
            )


#: The settings DuckDB's profile assumes.
SETTINGS: tuple[Setting, ...] = (
    Setting(
        "default_null_order",
        ("nulls_last",),
        "refuse",
        affects="where NULLs sort in a key without a placement (null_order), and in "
        "FIRST/LAST(... ORDER BY) and list_sort",
        options=("null_order", "list_null_order"),
    ),
    Setting(
        "default_order",
        ("ascending", "asc"),
        "refuse",
        affects="the direction of a sort key without one",
        options=("null_order", "list_null_order"),
    ),
    Setting(
        "integer_division",
        (False,),
        "refuse",
        affects="whether `/` of integers divides as integers (division_type)",
        options=("division_type",),
    ),
    Setting(
        "error_on_division_by_zero",
        (True,),
        "refuse",
        affects="what a division by zero gives (on_division_by_zero): `//` and `%` give NULL "
        "instead of raising; deprecated in DuckDB 2.0.0, still read and still in "
        "effect there",
        options=("on_division_by_zero",),
    ),
    Setting(
        "ieee_floating_point_ops",
        (True,),
        "refuse",
        affects="NaN and ±inf from double operations (nan_creation)",
        options=("nan_creation", "float_overflow"),
    ),
    Setting(
        "default_collation",
        ("",),
        "refuse",
        affects="how strings compare; NOCASE changes `=`, sorting and grouping, and from "
        "2.0.1 `LIKE`, `contains`, `starts_with` and `strpos` too (`replace` is unchanged; "
        "duckdb-default-collation-matching)",
    ),
    Setting(
        "scalar_subquery_error_on_multiple_rows",
        (True,),
        "refuse",
        affects="whether a scalar subquery with several rows raises or takes one",
    ),
    Setting(
        "enable_optimizer",
        (True,),
        "refuse",
        affects="which rows a raising expression sees",
    ),
    Setting(
        "disabled_optimizers",
        ("",),
        "refuse",
        affects="which rows a raising expression sees",
    ),
    Setting(
        "preserve_insertion_order",
        (True,),
        "warn",
        affects="the order of rows without an ORDER BY, which no route relies on",
    ),
)


#: Why a table the connection holds as Arrow is read as Arrow: it was given
#: as one, or sverify's own reader read it, as for an Iceberg table in an
#: object store other than S3 (#3760).
_GIVEN_AS_ARROW = "an Arrow table, given as one or read by sverify's reader"


def _read_route(con: Any, name: str, session: Any = None) -> tuple[str, str]:
    """How DuckDB reads table `name` of the connection (`Runtime.read_route`):
    a `Scan`'s files and a table it holds where they are, an Arrow table as
    a view of it."""
    from sverify.engines import Native, Scan

    table = con.get(name)
    if isinstance(table, Scan):
        return "native", "Parquet files, with read_parquet"
    if isinstance(table, Native):
        return "native", "a table DuckDB holds"
    return "arrow", _GIVEN_AS_ARROW


def _run(
    con: Any,
    plan_json: str,
    session: Any,
    *,
    keep: bool,
    finite: Finite,
    tie_free: bool,
    unchecked: dict | None = None,
    rows: Literal["sequence", "multiset"] = "sequence",
) -> Any:
    from sverify.engines.plan import read_tables
    from sverify_duckdb import engine as duckdb_engine

    # DuckDB reads `Scan` and `Resident` tables where they are. `unchecked`:
    # the marks `Report.run` passes on a checked run (ruling 223), and
    # `rows="multiset"` where the result needs no ordinal: then the windows
    # need no tiebreak either where the report is exact (`tie_free`).
    tables = {t: con.get(t) for t in read_tables(json.loads(plan_json))}
    return duckdb_engine.run(
        plan_json,
        tables,
        keep=keep,
        finite=finite,
        unchecked=unchecked,
        rows=rows,
        deterministic=tie_free and rows == "multiset",
    )


def _run_tables(
    plan_json: str, tables: Any, *, guard_free: bool = False, finite: Finite = True
) -> Any:
    from sverify_duckdb import engine as duckdb_engine

    if guard_free:
        raise ValueError("no theorem covers DuckDB's writer without its guards")
    return duckdb_engine.run(plan_json, tables, finite=finite)


def _version() -> str | None:
    import duckdb

    return duckdb.__version__


def _read_settings(names: Sequence[str], session: Any) -> dict[str, Any]:
    if find_spec("duckdb") is None:
        return {}  # no DuckDB session to read: nothing runs on it either
    from sverify_duckdb import engine as duckdb_engine

    return duckdb_engine.settings(names)


def _restore(setting: Setting) -> str:
    v = setting.expected[0]
    value = f"'{v}'" if isinstance(v, str) else str(v).lower()
    return f"SET GLOBAL {setting.name} = {value}"


def _dialect() -> Any:
    from sverify_duckdb.dialect import DUCKDB

    return DUCKDB


def _fired_check(error: BaseException) -> str | None:
    from sverify_duckdb.dialect import fired_check

    return fired_check(error)


type State = Any
"""A weighted table as DuckDB's store holds it: a `Resident`, or an Arrow
table where a merge was refused."""


class DuckDBStore(WeightedSQL, Runtime[Any]):
    # Its handle: a table DuckDB holds (`Resident`), or an Arrow batch read in.
    """The state as a table DuckDB holds (`Resident`): merges leave their
    result in DuckDB, and the view's rows are a DuckDB view of it.

    A refresh changes the state in place, at the cost of the change
    (`apply`): the state rows equal to a row of the change (`matching`) are
    added to the change by the merge plan, and replace those rows, for every
    view in one transaction. The state then holds each row once with its
    weight, as a full merge leaves it."""

    keep = True

    def footer_bounds(self, t: pa.DataType) -> bool:
        # `duckdb-parquet-writer`: every probed type but doubles. DuckDB takes
        # -0.0 and 0.0 as one value, so over both its maximum may be -0.0.
        return probed_footer_type(t) and not pa.types.is_floating(t)

    def reads(self, scan: Scan, engine: object) -> bool:
        return reaches(scan)

    def read(self, scan: Scan) -> pa.Table:
        return read_scan(scan)

    def sink_writer(self) -> Any:
        import sverify_duckdb.sink

        return sverify_duckdb.sink

    def write_files(
        self, rows: Resident | pa.Table, schema: pa.Schema, directory: str
    ) -> list[str] | None:
        if not isinstance(rows, Resident):
            return None
        from sverify_duckdb import sink

        ids = {
            f.name: int(f.metadata[b"PARQUET:field_id"])
            for f in schema
            if f.metadata and b"PARQUET:field_id" in f.metadata
        }
        os.makedirs(directory)
        file = os.path.join(directory, "part-0.parquet")
        expanded = self.expanded(rows)
        assert isinstance(expanded, Resident)
        sink.copy(sink.rows_sql(expanded, schema), file, schema, ids or None)
        return [file]

    def ibis(self) -> Any:
        from sverify_duckdb.engine import ibis_tables

        return ibis_tables()

    def _sql(self, sql: str, *, kind: str = "TABLE", reads: tuple[Resident, ...] = ()) -> Resident:
        """A new resident holding the result of `sql` (or with `kind`
        "VIEW", a view of it)."""
        with _duckdb.shared_cursor("sverify_duckdb.store", sweep=True) as db:
            name = Resident.new_name()
            db.execute(f"CREATE {kind} main.{_q(name)} AS {sql}")
            schema = db.sql(f"SELECT * FROM main.{_q(name)} LIMIT 0").to_arrow_table().schema
        return Resident(name, schema, kind, reads)

    def merge(
        self, plan: str, schema: pa.Schema, a: State, b: State, *, keep: bool
    ) -> State | pa.Table:
        from sverify.engines.plan import engine_plan
        from sverify.profiles import MERGE_A, MERGE_B
        from sverify_duckdb import engine as duckdb_engine

        # The checker's engine plan, as every route to the writer takes (#2902,
        # `writer_plan` for a dialect that sets `engine_plan`): the writer
        # leaves a NULL-keeping aggregate's skip to the plan (ruling 347).
        plan = engine_plan(plan, "duckdb")
        tables = {MERGE_A: a, MERGE_B: b}
        if keep:
            return duckdb_engine.run(plan, tables, keep=True)
        out = duckdb_engine.run(plan, tables)
        return out.rename_columns(schema.names).cast(schema)

    def kept(self, table: pa.Table) -> State:
        return self.keep_table(table)

    def keep_table(self, table: pa.Table) -> Resident:
        """An Arrow table, held by DuckDB."""
        with _duckdb.shared_cursor("sverify_duckdb.store", sweep=True) as db:
            name = Resident.new_name()
            db.register("__sverify_keep", table)
            try:
                db.execute(f"CREATE TABLE main.{_q(name)} AS SELECT * FROM __sverify_keep")
            finally:
                db.unregister("__sverify_keep")
        return Resident(name, table.schema)

    def weighted(self, rows: pa.Table | Resident, weight: int = 1) -> State:
        if not isinstance(rows, Resident):
            return super().weighted(rows, weight)
        w = f"CAST({weight} AS BIGINT) AS {_q(WEIGHT)}"
        return self._sql(f"SELECT *, {w} FROM {rows.ref}")

    def negated(self, z: State) -> State:
        if not isinstance(z, Resident):
            return super().negated(z)
        cols = ", ".join(_q(c) for c in z.schema.names if c != WEIGHT)
        return self._sql(f"SELECT {cols}, -{_q(WEIGHT)} AS {_q(WEIGHT)} FROM {z.ref}")

    def expanded(self, z: State) -> pa.Table | Resident:
        if not isinstance(z, Resident):
            return super().expanded(z)
        cols = ", ".join(f"s.{_q(c)}" for c in z.schema.names if c != WEIGHT)
        sql = f"SELECT {cols} FROM {z.ref} s, range(s.{_q(WEIGHT)})"
        return self._sql(sql, kind="VIEW", reads=(z,))

    def prune(self, rows: pa.Table, keep: frozenset[str]) -> pa.Table:
        """`rows` with only the columns `keep` (and `WEIGHT`): a NULL column
        would still take its width in DuckDB's tables (#1329)."""
        return rows.select([c for c in rows.schema.names if c in keep or c == WEIGHT])

    def widen(self, rows: pa.Table | Resident, schema: pa.Schema) -> pa.Table | Resident:
        """A view of `rows` with every column of `schema`, those it lacks as
        typed NULLs, so plans read the table's own columns (`Rel.pruneRead`)."""
        if not isinstance(rows, Resident):
            return super().widen(rows, schema)
        with _duckdb.shared_cursor("sverify_duckdb.store") as db:
            types = duckdb_types(db, schema)
        have = set(rows.schema.names)
        cols = ", ".join(
            f"s.{_q(f.name)}" if f.name in have else f"CAST(NULL AS {t}) AS {_q(f.name)}"
            for f, t in zip(schema, types, strict=True)
        )
        return self._sql(f"SELECT {cols} FROM {rows.ref} s", kind="VIEW", reads=(rows,))

    def copy(self, z: Resident) -> Resident:
        """A new table with the rows of `z`."""
        return self._sql(f"SELECT * FROM {z.ref}")

    def apply(self, updates: list[tuple[Resident, pa.Table, pa.Table]]) -> None:
        """For each `(state, change, merged)`, in one transaction: delete
        the rows of `state` equal to a row of `change`, and insert `merged`
        (those rows plus the change, by the merge plan)."""
        with _duckdb.shared_cursor("sverify_duckdb.store", sweep=True) as db:
            db.execute("BEGIN TRANSACTION")
            try:
                for state, change, merged in updates:
                    keys = [c for c in state.schema.names if c != WEIGHT]
                    db.register("__sverify_change", change)
                    db.register("__sverify_merged", merged)
                    try:
                        same = _same_rows(keys, "s", "c")
                        db.execute(
                            f"DELETE FROM {state.ref} s WHERE EXISTS "
                            f"(SELECT 1 FROM __sverify_change c WHERE {same})"
                        )
                        cols = ", ".join(_q(c) for c in state.schema.names)
                        db.execute(
                            f"INSERT INTO {state.ref} ({cols}) SELECT {cols} FROM __sverify_merged"
                        )
                    finally:
                        db.unregister("__sverify_change")
                        db.unregister("__sverify_merged")
                db.execute("COMMIT")
            except BaseException:
                db.execute("ROLLBACK")
                raise

    def retire(self, view, column: str, cutoff: object) -> int:
        """`Runtime.retire` in place: one DELETE in DuckDB."""
        z = view.state
        if not isinstance(z, Resident):
            return super().retire(view, column, cutoff)
        with _duckdb.shared_cursor("sverify_duckdb.store") as db:
            where = f"{_q(column)} <= ?"
            row = db.execute(
                f"SELECT count(DISTINCT {_q(column)}) FROM {z.ref} WHERE {where}", [cutoff]
            ).fetchone()
            gone = row[0] if row else 0
            db.execute(f"DELETE FROM {z.ref} WHERE {where}", [cutoff])
        return int(gone)

    def with_keys(self, z: State, columns: Sequence[str], keys: pa.Table) -> State:
        """`Runtime.with_keys` in DuckDB: a semi-join with NULLs equal."""
        if not isinstance(z, Resident):
            return super().with_keys(z, columns, keys)
        with _duckdb.shared_cursor("sverify_duckdb.store") as db, _keys(db, keys):
            return db.sql(_keyed(z, columns, keys, "EXISTS")).to_arrow_table()

    def without_keys(self, z: State, columns: Sequence[str], keys: pa.Table) -> State:
        """`Runtime.without_keys` in DuckDB: an anti-join with NULLs equal,
        held by DuckDB. The rest of a sealed input stays there, where the
        default reads the whole input into Arrow (#4321)."""
        if not isinstance(z, Resident):
            return super().without_keys(z, columns, keys)
        with _duckdb.shared_cursor("sverify_duckdb.store", sweep=True) as db, _keys(db, keys):
            name = Resident.new_name()
            db.execute(f"CREATE TABLE main.{_q(name)} AS {_keyed(z, columns, keys, 'NOT EXISTS')}")
        return Resident(name, z.schema)

    def has_negative(self, z: State) -> bool:
        if not isinstance(z, Resident):
            return super().has_negative(z)
        db = _duckdb.cursor()
        try:
            row = db.execute(f"SELECT bool_or({_q(WEIGHT)} < 0) FROM {z.ref}").fetchall()[0]
        finally:
            db.close()
        return bool(row and row[0])


def _lift(query: str, schemas: Any, semantics: str) -> Any:
    """DuckDB's SQL lifted to a plan (`sverify.sql_lift`), under the profile
    `semantics` names (`"duckdb"` or `"portable"`)."""
    from sverify_duckdb.sql import lift_duckdb

    return lift_duckdb(query, schemas, semantics)


class DuckDBRuntime(DuckDBStore):
    """DuckDB's runtime: its store and its runs (`sverify.profiles.Runtime`)."""

    refuse_declared_types = staticmethod(refuse_base_table)
    version = staticmethod(_version)
    restore = staticmethod(_restore)
    run = staticmethod(_run)
    read_route = staticmethod(_read_route)
    # The package writes DuckDB SQL without DuckDB; running plans needs it
    # (`pip install sverify[duckdb]`).
    local = find_spec("duckdb") is not None
    read_settings = staticmethod(_read_settings)
    run_tables = staticmethod(_run_tables)


#: DuckDB's plugin, registered under the entry-point group `sverify.profiles`.
PLUGIN = ProfilePlugin(
    "duckdb",
    title="DuckDB",
    default=True,
    profile=Profile(
        context_fact="duckdb-current-timestamp-per-statement",
        translation="sverify's DuckDB lowering, proved for every plan, and its SQL writer",
        settings=SETTINGS,
        refuse=_refuse_round_digits,
    ),
    dialect=_dialect,
    sql=SQLFrontEnd("duckdb", _lift, types=DuckDBType),
    runtime=DuckDBRuntime,
    # The functions only some engines run (#50, #53-#55, #94, #810, #812,
    # #325's black boxes), and the lift's guards (`sverify_raise`: a date of
    # columns outside the calendar, #809).
    functions=frozenset(
        {
            "regexp_extract",
            "regexp_replace",
            "md5",
            "sha256",
            "first",
            "last",
            "string_agg",
            "array_agg",
            "median",
            "quantile_cont",
            "quantile_disc",
            "mode",
            "arg_min",
            "arg_max",
            "covar_samp",
            "covar_pop",
            "corr",
            "sverify_pair",
            "list_prepend",
            "list_concat",
            "list_contains",
            "list_position",
            "flatten",
            "sverify_raise",
            *black_box.NAMES,
        }
    ),
    # The variance, `first`, `last` and `string_agg` over a frame.
    window_functions=frozenset({"variance", "std_dev", "first", "last", "string_agg"}),
    guards=(RANGE_GUARD, MIN_MOD_GUARD),
    fired_check=_fired_check,
)

__all__ = ["PLUGIN", "SETTINGS"]


@contextlib.contextmanager
def _keys(db: Any, keys: pa.Table) -> Iterator[None]:
    """`keys` registered on `db` as `__sverify_keys` while the block runs."""
    db.register("__sverify_keys", keys)
    try:
        yield
    finally:
        db.unregister("__sverify_keys")


def _keyed(z: Resident, columns: Sequence[str], keys: pa.Table, exists: str) -> str:
    """The rows of `z` for which a row of the registered keys equal to their
    `columns`, NULLs equal, `exists` ("EXISTS" or "NOT EXISTS")."""
    on = " AND ".join(
        f"s.{_q(c)} IS NOT DISTINCT FROM k.{_q(k)}"
        for c, k in zip(columns, keys.column_names, strict=True)
    )
    return f"SELECT s.* FROM {z.ref} s WHERE {exists} (SELECT 1 FROM __sverify_keys k WHERE {on})"

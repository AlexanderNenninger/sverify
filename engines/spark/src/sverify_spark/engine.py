"""Spark as an engine, through SQL generated from the plan (`pip install
'sverify[spark]'`, and a JVM: Java 17 or 21 on `PATH` or in `JAVA_HOME`).

Internal: not part of sverify-spark's public API, which is `PLUGIN` and the
dialect (`sverify_spark.dialect`: `SPARK`, `SPARK_CONF`); it may change in any
release.

`run` writes the plan as Spark SQL with `sverify.sql.to_sql` (whose semantics
are Lean's `Rel.eval`, see `sverify_spark.dialect`) and runs it on a Spark
session holding the given tables as temporary views. `session()` is a local
session with the settings of `SPARK_CONF`; on a cluster or Databricks, pass
your own session, configured the same way. Ties and the rows of a `LIMIT`
are open, as `Rel.Allowed` leaves them (`rows="multiset"`): a plan's last
sort orders its result.
"""

from __future__ import annotations

import contextlib
import functools
import json
import os
import re
import sys
import threading
import uuid
import weakref
from collections.abc import Collection, Iterator, Mapping
from dataclasses import replace
from typing import TYPE_CHECKING, Any

import pyarrow as pa

from sverify.engines import Finite
from sverify.engines import UnsupportedError as Unsupported
from sverify.engines.parts import holding
from sverify.sql.core import to_sql
from sverify_spark.dialect import DUCKDB_ONLY, NANOS, SPARK

try:
    import pyspark  # noqa: F401
except ImportError as e:
    raise ImportError("the Spark engine needs pyspark: pip install 'sverify[spark]'") from e

if TYPE_CHECKING:
    from pyspark.sql import SparkSession


#: Settings of the local session beyond `SPARK_CONF`. The parser's ANTLR DFA
#: cache is static and unbounded unless Spark manages it: the nested SQL that
#: `to_sql` writes for date arithmetic (one 51 kB query of
#: `tests/test_backends.py`) left about 740 MB of a 1 GB driver heap in it,
#: and later queries failed with `AGGREGATE_OUT_OF_MEMORY` or could not
#: broadcast. Flushing it at 10 % of the heap keeps it near 100 MB
#: (spark-exec-parser-cache).
LOCAL_CONF: dict[str, str] = {
    "spark.ui.enabled": "false",
    "spark.sql.shuffle.partitions": "2",
    "spark.log.level": "OFF",
    "spark.sql.parser.manageParserCaches": "true",
    "spark.sql.parser.parserDfaCacheFlushRatio": "10",
}


def driver_memory(limit: str) -> str:
    """`SVERIFY_MEMORY_LIMIT` (#783) as Spark's `spark.driver.memory`:
    `"2GB"` is `"2g"`, `"512MB"` is `"512m"`."""
    m = re.fullmatch(r"\s*(\d+)\s*([KMGT])i?B?\s*", limit, re.IGNORECASE)
    if m is None:
        raise ValueError(f"memory limit {limit!r}: write a size such as 2GB or 512MB")
    return f"{m[1]}{m[2].lower()}"


@functools.cache
def session() -> SparkSession:
    """A local Spark session (one per process) with the settings of
    `sverify_spark._pinned` and `LOCAL_CONF`. `SVERIFY_MEMORY_LIMIT` sets the driver's
    memory (Spark's default is 1 GB) when the session's JVM starts. Python
    workers run this process's interpreter unless `PYSPARK_PYTHON` names
    another."""
    from pyspark.sql import SparkSession

    from sverify_spark import _pinned

    builder = SparkSession.builder.master("local[2]").appName("sverify")
    conf = _pinned() | LOCAL_CONF
    if limit := os.environ.get("SVERIFY_MEMORY_LIMIT", "").strip():
        conf["spark.driver.memory"] = driver_memory(limit)
    for k, v in conf.items():
        builder = builder.config(k, v)
    spark = builder.getOrCreate()
    check_pinned(spark)
    spark.sparkContext.setLogLevel("OFF")
    if not os.environ.get("PYSPARK_PYTHON"):
        # Python workers run this interpreter, not whichever `python3` is
        # first on `PATH` (a virtual environment need not be on it).
        spark.sparkContext.pythonExec = sys.executable
    return spark


def check_pinned(spark: Any) -> None:
    """Read `sverify_spark._pinned` back from `spark`, the session sverify started, and
    refuse it where a setting did not take (#1130): `getOrCreate` hands back
    a session this process already had, whose settings may differ. A caller's
    session is checked when its run chooses a route (`routes.check_settings`).

    Raises:
        EngineSettingsError: One of the settings reads otherwise.
    """
    from sverify.errors import EngineSettingsError
    from sverify_spark import _pinned, _read_settings

    want = _pinned()
    off = [
        f"{k} is {v!r}, and sverify's session sets {want[k]!r}"
        for k, v in _read_settings(list(want), spark).items()
        if v is None or str(v).strip().lower() != want[k].lower()
    ]
    if off:
        raise EngineSettingsError(
            "Spark's session did not take the settings the Spark profile is proved under "
            f"({'; '.join(off)}): stop the session this process started, or pass one "
            "configured with sverify_spark.dialect.SPARK_CONF"
        )


def spark_type(t: pa.DataType) -> str:
    """The Spark type of an Arrow column, as `sverify_spark.dialect` writes it."""
    if pa.types.is_integer(t):
        return SPARK.type_name("int")
    if pa.types.is_decimal(t):
        return f"DECIMAL({t.precision}, {t.scale})"
    if pa.types.is_floating(t):
        return SPARK.type_name("float")
    if pa.types.is_timestamp(t):
        if t.unit == "ns":
            raise TypeError(f"{t}: {NANOS}")
        return SPARK.type_name("time" if t.tz is None else "instant")
    if pa.types.is_date(t):
        return SPARK.type_name("date")
    if pa.types.is_time(t):
        return SPARK.type_name("tod")
    if pa.types.is_boolean(t):
        return SPARK.type_name("bool")
    if pa.types.is_string(t) or pa.types.is_large_string(t):
        return SPARK.type_name("str")
    if pa.types.is_list(t) or pa.types.is_large_list(t):
        return f"ARRAY<{spark_type(t.value_type)}>"
    # Opaque columns (D67): carried, never read (`spark-opaque-carry`).
    if pa.types.is_binary(t) or pa.types.is_large_binary(t):
        return "BINARY"
    if pa.types.is_map(t):
        return f"MAP<{spark_type(t.key_type)}, {spark_type(t.item_type)}>"
    raise TypeError(f"no Spark type for {t}")


def arrow_type(t: pa.DataType) -> pa.DataType:
    """The Arrow type Spark reads as `spark_type(t)`: 64-bit integers and
    doubles, microsecond timestamps, plain strings and lists. `spark_type` has
    refused every other type."""
    if pa.types.is_integer(t):
        return pa.int64()
    if pa.types.is_floating(t):
        return pa.float64()
    if pa.types.is_timestamp(t):
        # An instant comes back at UTC, sverify's session's zone.
        return pa.timestamp("us", None if t.tz is None else "UTC")
    if pa.types.is_time(t):
        return pa.time64("us")
    if pa.types.is_string(t) or pa.types.is_large_string(t):
        return pa.string()
    if pa.types.is_list(t) or pa.types.is_large_list(t):
        return pa.list_(arrow_type(t.value_type))
    if pa.types.is_large_binary(t):
        return pa.binary()
    if pa.types.is_map(t):
        return pa.map_(arrow_type(t.key_type), arrow_type(t.item_type))
    return t


#: The views sverify keeps for Arrow tables, per session: the table's `id` to
#: its view's name and a weak reference to it. A run over the same table does
#: not send it again, no other table takes its view (#4492, Y8, Y9), and the
#: view of a table that is gone is dropped by the next run.
_VIEWS: weakref.WeakKeyDictionary[Any, dict[int, tuple[str, weakref.ref[pa.Table]]]] = (
    weakref.WeakKeyDictionary()
)
_VIEWS_LOCK = threading.Lock()
#: The views of runs whose frames are gone, per Spark Connect session, for
#: the next run to drop (`_start`).
_DEAD: weakref.WeakKeyDictionary[Any, list[str]] = weakref.WeakKeyDictionary()


def _frame(table: Any, spark: SparkSession) -> Any:
    """The `DataFrame` of a table a run reads: an Arrow table's columns go to
    Spark as Arrow, cast to the types `spark_type` names, so NULL and NaN stay
    apart, and no Python worker runs (a table of 100,000 rows takes a quarter
    of the time it took as Python values); a `Scan` of local files is read by
    the session itself (`sverify_spark.scan`); a state's files
    (`PartsState`) are its own view."""
    if isinstance(table, pa.Table):
        return arrow_frame(table, spark)
    from sverify.engines import Scan

    if isinstance(table, Scan):
        from sverify_spark.scan import spark_scan

        return spark_scan(spark, table)
    return table.view(spark)


def put_tables(tables: Mapping[str, Any], spark: SparkSession | None = None) -> None:
    """Register each table as a temporary view of that name, replacing any
    view of the same name (`_frame` says how each is read)."""
    spark = spark or session()
    for name, table in tables.items():
        _frame(table, spark).createOrReplaceTempView(name)


@holding(lambda *_: _VIEWS_LOCK)
def _view_name(table: Any, spark: SparkSession) -> str:
    """The name of a temporary view for `table`: the one the session keeps for
    this Arrow table, whose rows never change, or one no other run uses."""
    entry = _VIEWS.setdefault(spark, {}).get(id(table))
    return entry[0] if entry and entry[1]() is table else f"__sverify_{uuid.uuid4().hex}"


@holding(lambda _: _VIEWS_LOCK)
def _dead(spark: SparkSession) -> list[str]:
    """The views of the session's runs whose frames are gone."""
    return _DEAD.setdefault(spark, [])


@holding(lambda _: _VIEWS_LOCK)
def _sweep(spark: SparkSession) -> None:
    """Drop the views nothing reads any more: those of Arrow tables that are
    gone, and those of runs whose frames are."""
    held, dead = _VIEWS.setdefault(spark, {}), _DEAD.setdefault(spark, [])
    for key, (name, ref) in list(held.items()):
        if ref() is None:
            spark.catalog.dropTempView(name)
            del held[key]
    while dead:
        spark.catalog.dropTempView(dead.pop())


def _typed(table: Any, read: Collection[str]) -> Any:
    """`table` without the columns Spark has no type for (`spark_type`): a plan
    leaves out a struct nothing mentions, so its other columns can still run.

    Raises:
        TypeError: The plan names one of them (`read`), an equality delete
            compares it, or the table has no other column.
    """
    from sverify.engines import Native, Scan

    if not isinstance(table, pa.Table | Scan):
        if isinstance(table, Native):  # a stored state, which holds a stand-in for one
            for f in table.schema:
                if f.name in read:
                    spark_type(f.type)
        return table
    if isinstance(table, Scan):
        read = {*read, *(c for e in table.equality for c in e.columns)}
    kept, last = [], None
    for i, f in enumerate(table.schema):
        try:
            spark_type(f.type)
            kept.append(i)
        except TypeError as e:
            if f.name in read:
                raise
            last = e
    if last is not None and not kept:
        raise last
    if len(kept) == len(table.schema):
        return table
    if isinstance(table, pa.Table):
        return table.select(kept)
    from sverify_spark.scan import narrowed

    return narrowed(table, kept)


def _register(view: str, table: Any, typed: Any, spark: SparkSession) -> bool:
    """Register `typed`, the columns of `table` Spark reads, as `view`
    (`_view_name`), unless the session holds it already; whether the view is this
    run's own, to drop after it. Any table but an Arrow one (a `Scan`'s files may
    change) gets a view each run."""
    if not isinstance(table, pa.Table):
        put_tables({view: typed}, spark)
        return True

    @holding(lambda: _VIEWS_LOCK)
    def register() -> bool:
        held = _VIEWS.setdefault(spark, {})
        entry = held.get(id(table))
        if entry and entry[0] == view:
            return False
        put_tables({view: typed}, spark)
        if entry:  # a run beside this one sent the table first
            return True
        held[id(table)] = (view, weakref.ref(table))
        return False

    return register()


#: Arrow tables of more bytes than this reach Spark as rows its executors build,
#: not as a relation the driver holds (#4117, ruling 450). The optimizer
#: evaluates a projection over a driver-held relation on the driver
#: (`ConvertToLocalRelation`), where two tables of a million rows exhaust its
#: default heap. Smaller tables stay driver-held, Spark's folded path in
#: `facts/README.md`; Spark's own threshold is 48 MB.
LOCAL_RELATION_BYTES = 1 << 20


_SETTINGS_LOCK = threading.Lock()
#: By session and setting: the value from before the first `setting` block that runs, and
#: the values of the blocks that run, the last one in force.
_SETTINGS: weakref.WeakKeyDictionary[Any, dict[str, tuple[str | None, list[str]]]]
_SETTINGS = weakref.WeakKeyDictionary()


@holding(lambda *_: _SETTINGS_LOCK)
def _set(spark: SparkSession, key: str, value: str) -> None:
    held = _SETTINGS.setdefault(spark, {})
    before, values = held.get(key) or (spark.conf.get(key, None), [])
    spark.conf.set(key, value)
    held[key] = (before, [*values, value])


@holding(lambda *_: _SETTINGS_LOCK)
def _reset(spark: SparkSession, key: str, value: str) -> None:
    before, values = _SETTINGS[spark].pop(key)
    values.remove(value)
    if values:
        _SETTINGS[spark][key] = (before, values)
        before = values[-1]
    if before is None:
        spark.conf.unset(key)
    else:
        spark.conf.set(key, before)


@contextlib.contextmanager
def setting(spark: SparkSession, key: str, value: str) -> Iterator[None]:
    """The session's setting `key` at `value` for the block, then as it was, also
    when the block raises. The session is shared: a query that runs at the same
    time sees the setting too. Of blocks that overlap, in threads, the last to end
    puts back what was there before the first (#5847)."""
    _set(spark, key, value)
    try:
        yield
    finally:
        _reset(spark, key, value)


def arrow_frame(table: pa.Table, spark: SparkSession) -> Any:
    """An Arrow table as a `DataFrame` of `spark_type` columns. The frame
    holds the rows only as long as something refers to it: no view names it."""
    schema = ", ".join(f"{SPARK.quote(f.name)} {spark_type(f.type)}" for f in table.schema)
    target = pa.schema([pa.field(f.name, arrow_type(f.type)) for f in table.schema])
    # One chunk: `createDataFrame` of a table with an empty chunk loses the rows
    # after it (SP-8), and stops on a list or map column without any (SP-15), which
    # `cast` can make of an empty column.
    data = table.cast(target).combine_chunks() if table.num_rows else target.empty_table()
    key = "spark.sql.execution.arrow.localRelationThreshold"
    with setting(spark, key, str(LOCAL_RELATION_BYTES)):
        return spark.createDataFrame(data, schema)


def run(
    plan: str | dict,
    tables: Mapping[str, Any],
    spark: SparkSession | None = None,
    *,
    deterministic: bool = False,
    finite: Finite = True,
    issue_free: bool = False,
) -> pa.Table:
    """Run a Substrait JSON plan on Spark over `tables` (temporary views).

    The plan is written as Spark SQL by `sverify.engines.plan.to_sql` in the
    `sverify_spark.dialect.SPARK` dialect. `sverify.engines.run(con, plan,
    "spark")` runs a plan over a connection's tables the same way.

    Args:
        plan: A Substrait JSON plan, as a string or parsed.
        tables: The tables the plan reads, by name. Each is registered as a
            temporary view of that name, replacing any view of the same name.
        spark: The Spark session to run on, configured with
            `sverify_spark.dialect.SPARK_CONF`. Default: a local session with
            those settings.
        deterministic: Promise that no two rows tie on any window's
            `PARTITION BY` and `ORDER BY` columns (what a contract report's
            `deterministic` says), so windows run without a row-order
            tiebreak (see `sverify.engines.plan.to_sql`). Default False.
        finite: Check that no operation on finite doubles gives `±∞`, the
            portable profile's precondition (#575); False for a plan verified
            under a profile that allows `±∞`, as Spark's does. Default True.
        issue_free: The plan's report found no runtime error in it, and
            its preconditions were checked on these tables: an as-of
            join with a tolerance is then written as the as-of join and a
            condition on the matched pair (`Dialect.issue_free`).
            Default False.

    Returns:
        The plan's result, as an Arrow table.

    Raises:
        sverify.engines.UnsupportedError: Spark SQL cannot express the plan with
            Lean's meaning, or Spark's parser refuses the SQL as too complex.
        TypeError: A column has a type Spark cannot hold here, such as a
            timestamp with a time zone.
    """
    return run_df(
        plan, tables, spark, deterministic=deterministic, finite=finite, issue_free=issue_free
    ).toArrow()


def run_df(
    plan: str | dict,
    tables: Mapping[str, Any],
    spark: SparkSession | None = None,
    *,
    deterministic: bool = False,
    finite: Finite = True,
    issue_free: bool = False,
) -> Any:
    """`run`, but the result stays a Spark `DataFrame`: nothing is collected.
    A table is an Arrow table or a handle on files (`sverify_spark.store`)."""
    spark = spark or session()
    check_session(spark)
    return _start(
        plan,
        tables,
        spark,
        deterministic=deterministic,
        finite=finite,
        issue_free=issue_free,
    )


def _start(
    plan: str | dict,
    tables: Mapping[str, Any],
    spark: SparkSession,
    *,
    deterministic: bool,
    finite: Finite,
    issue_free: bool,
) -> Any:
    """The plan's `DataFrame`, which keeps what its views held. The plan reads
    each table through a view that only this run and runs of the same table
    share: Spark's temporary views are the session's, and a view of a fixed
    name would be replaced by a run beside it (#4492, Y8, Y9). Spark's views
    take plain names, not the delta plans' `t$delta`."""
    from sverify.engines.plan import objects, read_tables, rename_tables

    check_time_type(plan, spark)
    # A copy to rename; `copy.deepcopy` recurses too deep on a long union.
    parsed = json.loads(plan if isinstance(plan, str) else json.dumps(plan))
    names = [n for n in read_tables(parsed) if n in tables]
    # A schema's `names` also has the fields of a struct, which has no Spark type itself.
    declared: dict[str, set[str]] = {n: set() for n in names}
    for o in objects(parsed):
        if "namedTable" in o and (n := ".".join(o["namedTable"]["names"])) in declared:
            declared[n].update(o.get("baseSchema", {}).get("names", ()))
    typed = {n: _typed(tables[n], declared[n]) for n in names}
    _sweep(spark)
    views = {name: _view_name(tables[name], spark) for name in names}
    rename_tables(parsed, views)
    dialect = replace(SPARK, issue_free=True) if issue_free else SPARK
    sql = to_sql(parsed, dialect, deterministic=deterministic, finite=finite)
    # Only a plan the writer takes has its tables sent.
    fresh = [
        view for name, view in views.items() if _register(view, tables[name], typed[name], spark)
    ]
    connect = type(spark).__module__.startswith("pyspark.sql.connect")
    try:
        df = parse_sql(spark, sql)
    except BaseException:
        for view in fresh:
            spark.catalog.dropTempView(view)
        raise
    if not connect:
        # Spark has analysed the statement, so the views it alone uses can go.
        for view in fresh:
            spark.catalog.dropTempView(view)
        return df
    # A Spark Connect frame resolves its views when it runs: they, and the
    # Arrow tables they were made from, live as long as its plan, which every
    # frame derived from it holds. The finalizer only queues the names: no
    # call to the server from the garbage collector.
    df._plan._sverify_tables = [tables[name] for name in views]
    weakref.finalize(df._plan, _dead(spark).extend, fresh)
    return df


def check_session(spark: Any) -> None:
    """Refuse a run on a session whose settings the written SQL assumes
    otherwise (its profile's, the ones every plan relies on): `run` and `run_df`
    take any session, where a report's run checked only its own (#4492, Y10).

    Raises:
        EngineSettingsError: A setting differs; the message says how to restore it.
    """
    from sverify.engines.plan import settings_of
    from sverify.errors import EngineSettingsError
    from sverify_spark import _read_settings, _restore

    # The settings every plan relies on (`Setting.options` empty).
    needed = [s for s in settings_of("spark") if s.action == "refuse" and not s.options]
    found = _read_settings([s.name for s in needed], spark)
    off = []
    for s in needed:
        value = found.get(s.name)
        if value is None or str(value).strip().lower() in [str(e).lower() for e in s.expected]:
            continue
        want = " or ".join(repr(e) for e in s.expected)
        off.append(
            f"spark's {s.name} is {value!r}, and the facts of "
            f'semantics="spark" hold under {want}: it changes {s.affects}: '
            f"restore it with `{_restore(s)}`"
        )
    if off:
        raise EngineSettingsError("; ".join(off))


#: The setting a plan with a time of day needs (spark-time-type, F287).
TIME_TYPE = "spark.sql.timeType.enabled"


def _has_time_of_day(node: Any) -> bool:
    if isinstance(node, dict):
        return "precisionTime" in node or any(_has_time_of_day(v) for v in node.values())
    if isinstance(node, list):
        return any(_has_time_of_day(v) for v in node)
    return False


def check_time_type(plan: str | dict, spark: Any) -> None:
    """Refuse, before the run, a plan with a time of day (TIME) on a session
    without `spark.sql.timeType.enabled`: Spark 4.3 refuses a cast to TIME and
    TIME arithmetic there (spark-time-type). sverify's own session sets it
    (`SPARK_CONF`); a plan without a time of day reads nothing it changes."""
    if str(spark.conf.get(TIME_TYPE, "false")).strip().lower() == "true":
        return
    if not _has_time_of_day(json.loads(plan) if isinstance(plan, str) else plan):
        return
    raise Unsupported(
        f"this plan has a time of day (TIME), which Spark {spark.version} reads only with "
        f"{TIME_TYPE} on (spark-time-type): turn it on with "
        f'`spark.conf.set("{TIME_TYPE}", "true")`, or {DUCKDB_ONLY}'
    )


def _condition(e: BaseException) -> str | None:
    """The error condition of a Spark exception (`getCondition`), None for an
    exception without one."""
    get = getattr(e, "getCondition", None)
    return get() if get is not None else None


def parse_sql(spark: Any, sql: str) -> Any:
    """`spark.sql(sql)` for SQL that sverify wrote. Spark's parser refuses a
    deeply nested statement with `FAILED_TO_PARSE_TOO_COMPLEX` (SQLSTATE 54001);
    that is `Unsupported`, with the size of the statement the user never wrote
    (the fact `spark-exec-parser-depth`). Any other error passes through."""
    try:
        return spark.sql(sql)
    except Exception as e:
        if _condition(e) != "FAILED_TO_PARSE_TOO_COMPLEX":
            raise
        raise Unsupported(
            f"Spark {spark.version}'s parser refused the SQL sverify wrote for this plan "
            f"({len(sql):,} bytes) as too complex to parse; nothing ran. The plan nests its "
            "expressions deeper than the parser's stack takes (fact spark-exec-parser-depth); "
            + DUCKDB_ONLY
        ) from e

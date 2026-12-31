"""sverify's Spark engine (#1189): the Spark SQL dialect
(`sverify_spark.dialect`: `SPARK`, `SPARK_CONF`), with shims where Spark
differs from the portable semantics, proved against Spark's facts (`Rel.spark_sound`),
and the runner on a Spark session (`sverify_spark.engine`), registered as the
`EnginePlugin` `PLUGIN` under the entry-point group `sverify.engines`.

Spark's settings: a run reads the session's `spark.conf`: sverify's local
session (`sverify_spark.engine.session`, which starts with `SPARK_CONF`) or
the session passed as the engine. The facts were probed under ANSI mode,
with `TIMESTAMP` as `TIMESTAMP_NTZ` and the session time zone UTC
(spark-exec-settings); the writer's SQL relies on those and on
`caseSensitive` and `escapedStringLiterals`, so a session that changes them
refuses every run. The legacy statistics, decimal-precision and
`percentile_disc` settings refuse only plans whose options they change.
"""

from __future__ import annotations

import json
import sys
from collections.abc import Mapping, Sequence
from typing import Any

from ibis.backends.sql.datatypes import PySparkType

from sverify.engines import EnginePlugin, Finite, Profile, Runner, Setting, SQLFrontEnd
from sverify_spark.store import SparkStore

#: Where #2849 is: native `make_date` and month addition, which the date guards wait for.
ISSUE_2849 = "see #2849, https://github.com/AlexanderNenninger/sverify/issues/2849"

#: Spark 4.3.0's defaults for the settings its profile assumes (spark-exec-settings).
DEFAULTS: Mapping[str, str] = {
    "spark.sql.ansi.enabled": "true",
    "spark.sql.timestampType": "TIMESTAMP_LTZ",
    "spark.sql.caseSensitive": "false",
    "spark.sql.parser.escapedStringLiterals": "false",
    "spark.sql.variable.substitute": "true",
    "spark.sql.optimizer.excludedRules": "",
    "spark.sql.legacy.statisticalAggregate": "false",
    "spark.sql.decimalOperations.allowPrecisionLoss": "true",
    "spark.sql.legacy.percentileDiscCalculation": "false",
}


def _run(
    con: Any,
    plan_json: str,
    session: Any,
    *,
    keep: bool,
    finite: Finite,
    tie_free: bool,
    issue_free: bool = False,
) -> Any:
    from sverify.engines.plan import read_tables
    from sverify_spark import engine as spark_engine

    plan = json.loads(plan_json)
    spark = session if session is not None else spark_engine.session()
    tables = {t: _table(con, t, spark) for t in read_tables(plan)}
    run = spark_engine.run_df if keep else spark_engine.run
    out = run(plan, tables, spark, deterministic=tie_free, finite=finite, issue_free=issue_free)
    if keep:
        from sverify_spark.store import lazy_plan

        return lazy_plan(out, spark)
    return out


#: Why a table the connection holds as Arrow is read as Arrow: it was given
#: as one, or sverify's own reader read it, as for an Iceberg table in an
#: object store other than S3 (#3760).
_GIVEN_AS_ARROW = "an Arrow table, given as one or read by sverify's reader"


def _read_route(con: Any, name: str, session: Any) -> tuple[str, str]:
    """How Spark reads table `name` of the connection (`Runner.read_route`):
    a state's parts and a `Scan` the session reads itself
    (`sverify_spark.scan.reads`) where they are, wherever its files are; any
    other table through Arrow. A scan the session doesn't read itself (one
    with a `where`, which is DuckDB SQL, one in an object store it has no
    filesystem for, one by field id without that setting) reads through Arrow
    on a session that shares the driver's filesystem. A Spark Connect or
    cluster session gets the scan, and `spark_scan` names what it lacks; a
    `where` is refused there, since no table reaches such a session through
    the driver. Deciding that asks `session`; with none, the default session
    (`sverify_spark.engine.session`), which starts one if none is running."""
    from sverify.engines import Native, Scan
    from sverify.engines.parts import PartsState

    table = con.get(name)
    if isinstance(table, PartsState):
        return "native", "a state's Parquet parts"
    if isinstance(table, Native) and not isinstance(table, Scan):
        return "arrow", "a table DuckDB holds"
    if not isinstance(table, Scan):
        return "arrow", _GIVEN_AS_ARROW
    if not table.readable():
        return "arrow", "some of its files are gone"
    from sverify_spark import engine as spark_engine
    from sverify_spark.scan import positions_off_driver, reads, shares_filesystem, why_not

    spark = session if session is not None else spark_engine.session()
    if (refused := positions_off_driver(spark, table)) is not None:
        return "refused", refused
    shares = shares_filesystem(spark)
    if table.where is None and (reads(spark, table) or not shares):
        return "native", (
            "local Parquet files" if table.local() else "Parquet files in object storage"
        )
    if shares:
        lacks = why_not(spark, table)
        what = "a `where`" if lacks is None else f"a session without {lacks}"
        return "arrow", f"{what}, read through Arrow on a local session"
    return "refused", (
        "its `where` is DuckDB SQL, which Spark doesn't read, and a Spark Connect or "
        "cluster session reads no table through the driver"
    )


def _table(con: Any, name: str, spark: Any) -> Any:
    """Table `name` of the connection for Spark, read as `_read_route` says."""
    from sverify.errors import UnsupportedError as Unsupported

    route, why = _read_route(con, name, spark)
    if route == "refused":
        raise Unsupported(f"{name}: {why}; read the source without a `where`")
    if route == "arrow" and why.startswith("a session without"):
        import warnings

        from sverify.errors import EngineSettingsWarning
        from sverify_spark.scan import why_not

        warnings.warn(  # once per process: the text names no table
            "Spark reads a table through Arrow in the driver where its session lacks "
            f"{why_not(spark, con.get(name))}; with it, Spark reads the table's files itself",
            EngineSettingsWarning,
            stacklevel=2,
        )
    return con.get(name) if route == "native" else con._arrow[name]


def _is_session(obj: Any) -> bool:
    """A Spark session (any object that is not an engine's name was one,
    before engines were plugins; a session's class is pyspark's)."""
    return type(obj).__module__.startswith("pyspark.")


def _version() -> str | None:
    import pyspark

    return pyspark.__version__


def _local_session() -> Any:
    """The session a run on `"spark"` uses: sverify's local one, if it has
    started (`sverify_spark.engine.session`); None before, when the run
    starts it with `SPARK_CONF`."""
    engine = sys.modules.get("sverify_spark.engine")
    if engine is None or engine.session.cache_info().currsize == 0:
        return None
    return engine.session()


def _pinned() -> dict[str, str]:
    """The settings the session sverify starts is given, and read back from it
    (`sverify_spark.engine.check_pinned`): every one the profile assumes."""
    from sverify_spark.dialect import SPARK_CONF

    return {**DEFAULTS, **SPARK_CONF}


def _read_settings(names: Sequence[str], session: Any) -> dict[str, Any]:
    from sverify_spark.dialect import setting_of

    spark = session if session is not None else _local_session()
    if spark is None:  # the run starts it, with these values
        return {n: v for n, v in _pinned().items() if n in names}

    return {n: setting_of(n, spark.conf.get(n, DEFAULTS.get(n))) for n in names}


def _restore(setting: Setting) -> str:
    from sverify_spark.dialect import EXCLUDED_RULES, SPARK_CONF

    if setting.name == EXCLUDED_RULES:  # added to the caller's own rules
        rules = f'spark.conf.get("{EXCLUDED_RULES}", "") + ",{SPARK_CONF[EXCLUDED_RULES]}"'
        return f'spark.conf.set("{EXCLUDED_RULES}", {rules})'
    v = SPARK_CONF.get(setting.name, DEFAULTS.get(setting.name, setting.expected[0]))
    return f'spark.conf.set("{setting.name}", "{v}")'


def _dialect() -> Any:
    from sverify_spark.dialect import SPARK

    return SPARK


def _fired_check(error: BaseException) -> str | None:
    from sverify_spark.dialect import fired_check

    return fired_check(error)


class SparkType(PySparkType):
    """Ibis's Spark types, read and written as Spark names them
    (`spark-type-names`). A bare `DECIMAL` is a `DECIMAL(10, 0)`
    (`DecimalType.USER_DEFAULT`), where Ibis reads `DECIMAL(38, 18)` (#4333).
    `TIMESTAMP` is read as the type with a local time zone, as Spark prints
    it, and never written: Ibis writes it for a timestamp without a zone too."""

    default_decimal_precision = 10
    default_decimal_scale = 0

    @classmethod
    def _from_ibis_Timestamp(cls, dtype: Any) -> Any:
        import sqlglot.expressions as sge

        t = super()._from_ibis_Timestamp(dtype)
        names = sge.DataType.Type
        t.set("this", names.TIMESTAMPNTZ if dtype.timezone is None else names.TIMESTAMPLTZ)
        return t


def _lift(query: str, schemas: Any, semantics: str) -> Any:
    """Spark's SQL lifted to a plan (`sverify_spark.sql`, no JVM), under the
    profile `semantics` names (`"spark"` or `"portable"`)."""
    from sverify_spark.sql import lift_spark

    return lift_spark(query, schemas, semantics)


#: What Spark's SQL is read as (C1): the version and every setting the profile assumes
#: (`test_sql_lift_spark.py` compares them with the checker's).
ASSUMES = (
    "Spark 4.3.0 SQL under "
    "spark.sql.ansi.enabled=true, "
    "spark.sql.timestampType=timestamp_ntz, "
    "spark.sql.session.timeZone=utc, "
    "spark.sql.caseSensitive=true, "
    "spark.sql.parser.escapedStringLiterals=false, "
    "spark.sql.variable.substitute=false, "
    "spark.sql.optimizer.excludedRules="
    "org.apache.spark.sql.catalyst.optimizer.inferfiltersfromconstraints, "
    "spark.sql.legacy.statisticalAggregate=false, "
    "spark.sql.decimalOperations.allowPrecisionLoss=true, "
    "spark.sql.legacy.percentileDiscCalculation=false"
)


#: Spark's runs.
RUNNER = Runner(
    run=_run,
    modules=("pyspark",),
    issue_free=True,
    read_route=_read_route,
    session=_is_session,
    version=_version,
    read_settings=_read_settings,
    restore=_restore,
    fired_check=_fired_check,
)

#: Spark's plugin, registered under the entry-point group `sverify.engines`.
PLUGIN = EnginePlugin(
    engine="spark",
    title="Spark",
    profile=Profile(
        translation="sverify's Spark SQL writer, with shims where Spark differs from the "
        "portable semantics",
    ),
    dialect=_dialect,
    sql=SQLFrontEnd("spark", _lift, assumes=ASSUMES, types=SparkType),
    runner=RUNNER,
    store=SparkStore,
    refuses={
        "sverify_raise": (
            "Spark's SQL of the date guards exhausts its JVM's heap (a date from columns "
            "is 38 KB of nested CASEs)",
            ISSUE_2849,
        ),
        # atan2(-0.0, -1) is π, where the reference gives -π (spark-zero-sign).
        "atan2": ("Spark's ATAN2 adds 0.0 to its arguments, so -0.0 is 0.0 (zero_sign)", ""),
    },
    built_for=21,
)

__all__ = ["PLUGIN"]

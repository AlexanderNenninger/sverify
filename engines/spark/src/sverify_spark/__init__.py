"""sverify's Spark engine (#1189): the Spark SQL dialect
(`sverify_spark.dialect`: `SPARK`, `SPARK_CONF`), with shims where Spark
differs from the portable semantics, proved against Spark's facts (`Rel.spark_sound`),
and the runner on a Spark session (`sverify_spark.engine`), registered as the
`ProfilePlugin` `PLUGIN` under the entry-point group `sverify.profiles`.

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

from sverify.profiles import (
    MIN_MOD_GUARD,
    RANGE_GUARD,
    Finite,
    Profile,
    ProfilePlugin,
    Setting,
    SQLFrontEnd,
)
from sverify_spark.store import SparkStore

#: Where #2849 is: native `make_date` and month addition, which the date guards wait for.
ISSUE_2849 = "see #2849, https://github.com/AlexanderNenninger/sverify/issues/2849"

#: The settings Spark's profile assumes.
#: Adds `sverify_spark.dialect.INFERRED_FILTERS` to the rules a caller's session leaves out.
_EXCLUDE_RULE = (
    'spark.conf.set("spark.sql.optimizer.excludedRules", '
    'spark.conf.get("spark.sql.optimizer.excludedRules", "") + '
    '",org.apache.spark.sql.catalyst.optimizer.InferFiltersFromConstraints")'
)

SETTINGS: tuple[Setting, ...] = (
    Setting(
        "spark.sql.ansi.enabled",
        (True,),
        "refuse",
        affects="whether integer overflow, a zero divisor and a bad cast raise or give NULL or a "
        "wrapped value (overflow, on_division_by_zero, cast_failure)",
    ),
    Setting(
        "spark.sql.timestampType",
        ("timestamp_ntz",),
        "refuse",
        affects="what TIMESTAMP means: an instant in the session time zone or a wall-clock time",
    ),
    Setting(
        "spark.sql.session.timeZone",
        ("utc", "etc/utc"),
        "refuse",
        affects="the wall clock the written SQL reads microseconds as "
        "(`unix_micros`, `timestamp_micros`)",
    ),
    Setting(
        "spark.sql.caseSensitive",
        (True,),
        "refuse",
        affects="whether columns `a` and `A` are one column",
    ),
    Setting(
        "spark.sql.parser.escapedStringLiterals",
        (False,),
        "refuse",
        affects="how a backslash in a string literal reads",
    ),
    Setting(
        "spark.sql.variable.substitute",
        (False,),
        "refuse",
        affects="whether `${name}` in a string literal or a name of the written SQL is "
        "replaced by a setting's value",
    ),
    # Every plan with a join relies on this one, so it would refuse; 0.12.1 only warns, since a
    # patch release stops no job that ran on 0.12.0. 0.13 refuses (ruling 537, amendment C).
    Setting(
        "spark.sql.optimizer.excludedRules",
        ("org.apache.spark.sql.catalyst.optimizer.inferfiltersfromconstraints",),
        "warn",
        affects="whether Spark copies a filter over a join's equality to the other input. A "
        "proved run may then stop with an arithmetic overflow on a row that the join drops; it "
        f"returns no wrong rows. Leave the rule out with `{_EXCLUDE_RULE}`: sverify 0.13 will "
        "refuse a session that has it",
    ),
    Setting(
        "spark.sql.legacy.statisticalAggregate",
        (False,),
        "refuse",
        affects="whether a sample variance, covariance or correlation of one value is NULL or NaN "
        "(stat_degenerate)",
        options=("stat_degenerate", "stat_algo"),
    ),
    Setting(
        "spark.sql.decimalOperations.allowPrecisionLoss",
        (True,),
        "refuse",
        affects="the scale of a decimal result past 38 digits (decimal_rescale)",
        options=("decimal_rescale",),
    ),
    Setting(
        "spark.sql.legacy.percentileDiscCalculation",
        (False,),
        "refuse",
        affects="which value percentile_disc takes (quantile_interp)",
        options=("quantile_interp",),
    ),
)

#: Spark 4.3.0's defaults for the settings `SETTINGS` reads (spark-exec-settings).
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
    """How Spark reads table `name` of the connection (`Runtime.read_route`):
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


def _read_settings(names: Sequence[str], session: Any) -> dict[str, Any]:
    spark = session if session is not None else _local_session()
    if spark is None:
        return {}
    from sverify_spark.dialect import setting_of

    return {n: setting_of(n, spark.conf.get(n, DEFAULTS.get(n))) for n in names}


def _restore(setting: Setting) -> str:
    from sverify_spark.dialect import EXCLUDED_RULES, SPARK_CONF

    if setting.name == EXCLUDED_RULES:
        return _EXCLUDE_RULE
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


def _assumed(s: Setting) -> str:
    value = s.expected[0]
    return f"{s.name}={str(value).lower() if isinstance(value, bool) else value}"


#: What Spark's SQL is read as (C1): the version and every setting the profile assumes.
ASSUMES = "Spark 4.3.0 SQL under " + ", ".join(_assumed(s) for s in SETTINGS)


class SparkRuntime(SparkStore):
    """Spark's runtime: its store and its runs (`sverify.profiles.Runtime`)."""

    version = staticmethod(_version)
    restore = staticmethod(_restore)
    run = staticmethod(_run)
    issue_free = True
    read_route = staticmethod(_read_route)
    session = staticmethod(_is_session)
    modules = ("pyspark",)
    read_settings = staticmethod(_read_settings)


#: Spark's plugin, registered under the entry-point group `sverify.profiles`.
PLUGIN = ProfilePlugin(
    "spark",
    title="Spark",
    profile=Profile(
        context_fact="spark-current-timestamp-per-query",
        translation="sverify's Spark SQL writer, with shims where Spark differs from the "
        "portable semantics, proved against Spark's facts (Rel.spark_sound) and tested against "
        "it",
        settings=SETTINGS,
    ),
    dialect=_dialect,
    sql=SQLFrontEnd("spark", _lift, assumes=ASSUMES, types=SparkType),
    runtime=SparkRuntime,
    refuses={
        "sverify_raise": (
            "Spark's SQL of the date guards exhausts its JVM's heap (a date from columns "
            "is 38 KB of nested CASEs)",
            ISSUE_2849,
        )
    },
    guards=(RANGE_GUARD, MIN_MOD_GUARD),
    fired_check=_fired_check,
    # `collect()`, `group_concat` (spark-string-agg), `first` and `last`
    # (spark-first-last), and `QUANTILE_DISC` and `MODE` sorted by its value
    # (spark-quantile, spark-first-last).
    functions=frozenset(
        {
            "array_agg",
            "quantile_disc",
            "quantile_cont",
            "median",
            "mode",
            "string_agg",
            "first",
            "last",
            # `arg_min`/`arg_max`, which Lean writes as an ordered `first`.
            "arg_min",
            "arg_max",
            # `[a, b, …]` of computed values: `list_prepend` chains ending in `[]`.
            "list_prepend",
            "covar_samp",
            "covar_pop",
            "corr",
            "sverify_pair",
            "md5",
            "sha256",
            "regexp_extract",
            "regexp_replace",
        }
    ),
    # The variance over a frame: Spark's own `VAR_*` and `STDDEV_*` (spark-var-stddev),
    # and `string_agg` in the window's order (spark-string-agg).
    window_functions=frozenset({"variance", "std_dev", "string_agg"}),
    built_for=19,
)

__all__ = ["PLUGIN", "SETTINGS"]

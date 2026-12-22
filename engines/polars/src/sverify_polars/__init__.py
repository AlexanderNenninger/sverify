"""sverify's Polars engine (#1189): plans translated to lazy frames
(`sverify_polars.engine`), with shims where Polars differs from the portable semantics
(`sverify_polars.shims`), registered as the `ProfilePlugin` `PLUGIN` under the
entry-point group `sverify.profiles`.

Polars's settings: sverify runs the streaming engine (`collect(engine=
"streaming")`, #605); the in-memory engine is legacy. The check refuses an
engine affinity that forces another engine (`pl.Config.set_engine_affinity(
"in-memory")`, which writes `POLARS_ENGINE_AFFINITY`). With the engine
pinned, it is defence in depth.
"""

from __future__ import annotations

import json
import os
import sys
from collections.abc import Mapping, Sequence

# An engine built from main beside PyPI's sverify of the same version number
# fails deep inside sverify with a TypeError (#1585): check the interface first.
from importlib.metadata import version as _version
from importlib.util import find_spec
from typing import Any, Literal

from sverify import profiles as _profiles

if getattr(_profiles, "PLUGIN_API", None) != 19:
    raise ImportError(
        f"{__name__.replace('_', '-')} {_version(__name__.replace('_', '-'))} "
        f"needs a sverify of its own build, found sverify {_version('sverify')}: "
        "install both from the same release (`pip install -U sverify sverify-polars`)"
    )

from sverify.profiles import MIN_MOD_GUARD, Finite, Profile, ProfilePlugin, Setting
from sverify_polars.store import PolarsStore

#: Where #2849 is: native `make_date` and month addition, which the date guards wait for.
ISSUE_2849 = "see #2849, https://github.com/AlexanderNenninger/sverify/issues/2849"

#: The settings Polars's profile assumes.
SETTINGS: tuple[Setting, ...] = (
    Setting(
        "engine_affinity",
        ("auto", "streaming"),
        "refuse",
        affects="the engine a query runs on, and with it the algorithms of float aggregates "
        "(sum_order, stat_algo); sverify runs Polars's streaming engine",
    ),
)

#: Polars's environment variables for its settings (`pl.Config` writes them).
_ENV = {"engine_affinity": ("POLARS_ENGINE_AFFINITY", "auto")}


def _run(
    con: Any,
    plan_json: str,
    session: Any,
    *,
    keep: bool,
    finite: Finite,
    tie_free: bool,
    rows: Literal["sequence", "multiset"] = "sequence",
) -> Any:
    from sverify.engines.plan import read_tables

    # `rows="multiset"`: `Report.run` passes it where the result needs no
    # ordinal (`Report._run_rows`): joins, sorts, groups and `DISTINCT`s come
    # in any order, and ties too.
    tables = {t: _table(con, t) for t in read_tables(json.loads(plan_json))}
    if keep:
        return _kept(plan_json, tables, finite=finite, rows=rows)
    return _run_tables(plan_json, tables, finite=finite, rows=rows)


def _refuse_plan(plan: dict) -> None:
    """A plan Polars's translator refuses, translated and not run, over empty
    tables of the types the plan declares (`Runtime.refuse_plan`, #4359). A
    table with a column of no declared type (a struct, an opaque column) gives
    no answer, nor does a plan the translator cannot read, nor a process
    without Polars, whose route says so itself."""
    if not PolarsRuntime.local:
        return
    import pyarrow as pa

    from sverify._run_schema import declared_columns
    from sverify._unsupported import Unsupported
    from sverify_polars import engine

    tables: dict[str, pa.Table] = {}
    for name, schemas in declared_columns(plan).items():
        cols = schemas[0]
        if any(c.kind is None for c in cols):
            return
        tables[name] = pa.schema([pa.field(c.name, c.arrow(pa.null())) for c in cols]).empty_table()
    try:
        engine._translate(plan, tables)
    except Unsupported as e:
        raise ValueError(str(e)) from e


def _checks(checks: frozenset[str], finite: Finite) -> frozenset[str]:
    """`checks` without the overflow-to-infinity ones `finite` leaves out: all
    for False, the operations' own for "aggregates"."""
    from sverify_polars import engine

    if finite is True:
        return checks
    gone = {engine.InfiniteResult.issue}
    if not finite:
        gone.add(engine.InfiniteAggregate.issue)
    return checks - gone


def _kept(
    plan_json: str,
    tables: Mapping[str, Any],
    *,
    finite: Finite,
    rows: Literal["sequence", "multiset"] = "sequence",
) -> Any:
    """The plan's result as a lazy weighted-table handle
    (`sverify._parts.Lazy`): the merge that adds it to the state
    streams it into a file, so it is never collected."""
    from sverify_polars import engine
    from sverify_polars.store import lazy_plan

    guards = _checks(engine.ALL_GUARDS, finite)
    return lazy_plan(engine.to_lazy(plan_json, tables, guards=guards, rows=rows))


#: Why a table the connection holds as Arrow is read as Arrow: it was given
#: as one, or sverify's own reader read it, as for an Iceberg table in an
#: object store other than S3 (#3760).
_GIVEN_AS_ARROW = "an Arrow table, given as one or read by sverify's reader"


def _read_route(con: Any, name: str, session: Any = None) -> tuple[str, str]:
    """How Polars reads table `name` of the connection (`Runtime.read_route`):
    a `Scan` of files without a `where` as a lazy scan
    (`sverify_polars.scan`), any other table through Arrow."""
    from sverify.engines import Native, Scan

    table = con.get(name)
    if isinstance(table, Native) and not isinstance(table, Scan):
        return "arrow", "a table DuckDB holds"
    if not isinstance(table, Scan):
        return "arrow", _GIVEN_AS_ARROW
    if not table.readable():
        return "arrow", "some of its files are gone"
    if table.where is not None:
        return "arrow", "a `where`, which Polars's scan doesn't apply"
    return "native", "Parquet files, scanned lazily"


def _table(con: Any, name: str) -> Any:
    """Table `name` of the connection for Polars, read as `_read_route` says."""
    if _read_route(con, name)[0] == "native":
        return _lazy({name: con.get(name)})[name]
    return con._arrow[name]


def _run_tables(
    plan_json: str,
    tables: Mapping[str, Any],
    *,
    guard_free: bool = False,
    finite: Finite = True,
    rows: Literal["sequence", "multiset"] = "sequence",
) -> Any:
    from sverify_polars import engine

    checks = engine.NO_GUARDS if guard_free else engine.ALL_GUARDS
    return engine.run(plan_json, _lazy(tables), guards=_checks(checks, finite), rows=rows)


def _lazy(tables: Mapping[str, Any]) -> dict[str, Any]:
    """`tables` with each `Scan` (a table read natively, `_read_route`) as
    the lazy scan `_run` reads it by."""
    from sverify.engines import Scan
    from sverify_polars.scan import lazy_scan

    return {t: lazy_scan(v) if isinstance(v, Scan) else v for t, v in tables.items()}


def _fallbacks(plan: Mapping[str, Any], tables: Mapping[str, Any]) -> Sequence[str]:
    from sverify_polars import engine

    return tuple(engine.plan_fallbacks(dict(plan), _lazy(tables)))


def _version() -> str | None:
    import polars

    return polars.__version__


def _read_settings(names: Sequence[str], session: Any) -> dict[str, Any]:
    return {n: os.environ.get(*_ENV[n]) for n in names}


def _restore(setting: Setting) -> str:
    if setting.name == "engine_affinity":
        return 'pl.Config.set_engine_affinity("streaming")'
    return f"set {setting.name} back to {setting.expected[0]!r}"


#: Where the fact is that Polars has no digests.
_NO_STRING_FN = (
    "see https://github.com/AlexanderNenninger/sverify/blob/main/"
    "engines/polars/facts/polars-string-functions-missing.json"
)


class PolarsRuntime(PolarsStore):
    """Polars's runtime: its store and its runs (`sverify.profiles.Runtime`)."""

    version = staticmethod(_version)
    restore = staticmethod(_restore)
    run = staticmethod(_run)
    read_route = staticmethod(_read_route)
    # Running plans needs Polars (`pip install sverify[polars]`), which loads
    # only where a plan runs.
    local = find_spec("polars") is not None
    modules = ("polars", "numpy")
    read_settings = staticmethod(_read_settings)
    refuse_plan = staticmethod(_refuse_plan)
    run_tables = staticmethod(_run_tables)
    fallbacks = staticmethod(_fallbacks)

    @classmethod
    def limits(cls, budget: str) -> str | None:
        # Polars has no memory cap sverify can set (#783).
        return "the memory limit bounds DuckDB and Spark's driver; it does not reach Polars"


def _fired_check(error: BaseException) -> str | None:
    # `RuntimeIssue` is `sverify_polars.expr`'s: where it is not loaded,
    # nothing raised one, and Polars is not imported to say so.
    expr = sys.modules.get("sverify_polars.expr")
    return None if expr is None else expr.fired_check(error)


#: Polars's plugin, registered under the entry-point group `sverify.profiles`.
PLUGIN = ProfilePlugin(
    "polars",
    title="Polars",
    profile=Profile(
        context_refused="polars-current-timestamp-per-query",
        floor_division=True,
        translation="sverify's Polars translation, with shims where Polars differs from the "
        "portable semantics, tested against it",
        settings=SETTINGS,
        guard_free_theorem="Rel.polars_sound_divided",
    ),
    runtime=PolarsRuntime,
    # The variances over a frame, the grouped `var` of each frame's values, and
    # `string_agg` in the window's order (`Windows.framewise`).
    window_functions=frozenset({"variance", "std_dev", "string_agg"}),
    functions=frozenset(
        {
            "array_agg",
            "string_agg",
            "first",
            "last",
            # `arg_min`/`arg_max`, which Lean writes as an ordered `first`.
            "arg_min",
            "arg_max",
            # `[a, b, …]` of computed values: `list_prepend` chains ending in `[]`
            # (polars-list-constructor).
            "list_prepend",
            "quantile_disc",
            "quantile_cont",
            "median",
            "mode",
            # `COVAR_*` and `CORR` of a pair of doubles (polars-cov, polars-corr-2).
            "covar_samp",
            "covar_pop",
            "corr",
            "sverify_pair",
            "regexp_extract",
            "regexp_replace",
        }
    ),
    # Polars has no digests or edit distance, and engine paths compute nothing in Python.
    refuses={
        **{
            fn: (f"Polars has no {fn} (polars-string-functions-missing)", _NO_STRING_FN)
            for fn in ("md5", "sha256", "levenshtein")
        },
        # As on Spark: the date guard is the plan's expanded arithmetic, 27-30 KB of
        # nested CASEs, and Polars computes every copy of a nested operand (#2210):
        # 25 s and +1.3 GB at 2 000 rows, past 4 GB at 10^5 (#2849).
        "sverify_raise": (
            "Polars's evaluation of the date guards outgrows memory (the guard is 30 KB "
            "of nested CASEs, every copy computed: #2210)",
            ISSUE_2849,
        ),
    },
    # Only the integer `%` guard (#2058); the date and RANGE guards stay refused.
    guards=(MIN_MOD_GUARD,),
    fired_check=_fired_check,
)

__all__ = ["PLUGIN", "SETTINGS"]

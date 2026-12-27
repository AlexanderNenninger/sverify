"""Engines and SQL: the lower-level tools under `sverify`'s transforms.

    import sverify as sv
    from sverify.engines import run

    node.refresh(engine="polars")     # or "duckdb", "spark"
    node.to_sql("snowflake")          # or "duckdb", "spark"; report.to_sql too
    con = sv.connect()
    con.create("orders", schema, rows)
    run(con, node.internal_plan, "polars")

Running plans:

* `run` runs a plan in sverify's internal form on DuckDB or Polars
  (`ENGINES`), or on Spark (`"spark"`, or a Spark session configured with
  `sverify_spark.dialect.SPARK_CONF`; `pip install 'sverify[spark]'`), or on
  any engine an installed package registers (`sverify.engines`, by its name,
  through the package's `Runner.run`; its secrets come through
  `sverify.io.Secret`, never as values), over a `Connection`'s tables
  (`sv.connect()` makes one; `con.create`, `con.put` and `con.rows` put
  rows in and read them back). `run_sharded` runs a plan
  shard by shard and combines the results (with `tolerance=True`, a
  `Sharded`: the result and its doubles' distance from Lean's values).
  `run` takes a plan in the checker's written form, as a node holds it
  (`node.internal_plan`); a report runs by `sv.Report.run`. `run_sharded`
  takes a front end's plan, as a report holds it (`report.internal_plan`).
  The two forms differ in the width of integer arithmetic
  (`sverify.engines.plan.written_plan` gives the first from the second), and
  their content is outside the 1.x promise.
  `con.get` gives a table as it is held: an Arrow table, or a `Native`
  table an engine reads where it is (a `Scan`: Parquet files at one version
  of a table, with Iceberg's `EqualityDelete`s), whose members are outside
  the 1.x promise while the native scans move into the engine packages.
* `sv.Report.run` runs the plan a `sv.verify` report checked.

SQL:

* `Node.to_sql` and `Report.to_sql` write the plan a proof checked as SQL
  whose meaning is the proof's, in a dialect named as its engine:
  `"duckdb"`, `"snowflake"` or `"spark"`, or a `Dialect` (an engine
  package's, `sverify_spark.dialect.SPARK`). What a dialect cannot write is
  refused (`UnsupportedError`, the same class as
  `sverify.errors.UnsupportedError`). `Dialect`'s SQL-writing methods
  and subclassing it are outside the 1.x promise.

An engine from outside sverify is an `EnginePlugin`, which its package registers
under the entry-point group `sverify.engines`:

* `Profile`, `SQLFrontEnd`, `Runner` and `Store` are its parts, `Setting` a setting a
  profile assumes, and `Lifted` what a front-end's lift returns. `Finite` says
  which overflows to ±∞ a run checks (`Runner.run`).
* `PLUGIN_API` is the revision of this interface, and `PLUGIN_API_OLDEST` the
  oldest a plugin may be built for (`EnginePlugin.built_for`).
* `plugins` returns the installed engines by name, `installed` registers a
  record for a block, and `dialect_tables` reads a dialect's column types.

A minor release may change the plugin interface after one minor release of
notice (`docs/stability.md`).

The plan layer (`to_sql` of any plan, `substrait_json`, `written_plan`,
`delta_plans`, and the helpers an engine's runner takes a plan with) is
`sverify.engines.plan`, and the parts store an engine's own store builds on
is `sverify.engines.parts`; both are outside the 1.x promise.
"""

from __future__ import annotations

import importlib as _importlib
from typing import TYPE_CHECKING as _TYPE_CHECKING
from typing import Any as _Any

from sverify._plugins import (
    PLUGIN_API,
    PLUGIN_API_OLDEST,
    EnginePlugin,
    Finite,
    Lifted,
    Profile,
    Runner,
    Setting,
    SQLFrontEnd,
    Store,
    dialect_tables,
    installed,
    plugins,
)
from sverify._scan import EqualityDelete, Native, Scan
from sverify._unsupported import UnsupportedError

if _TYPE_CHECKING:
    from sverify.engine import ENGINES, Connection
    from sverify.engine import run_plan as run
    from sverify.partition import Sharded, run_sharded
    from sverify.sql import Dialect

# The names that load the engine registry, imported on first use (PEP 562):
# an engine package imports `Native`, `Scan` and the submodules
# (`sverify.engines.plan`, `sverify.engines.parts`) while sverify loads its
# plugin, before the registry exists.
_LAZY = {
    "ENGINES": ("sverify.engine", "ENGINES"),
    "Connection": ("sverify.engine", "Connection"),
    "run": ("sverify.engine", "run_plan"),
    "Sharded": ("sverify.partition", "Sharded"),
    "run_sharded": ("sverify.partition", "run_sharded"),
    "Dialect": ("sverify.sql", "Dialect"),
}


def __getattr__(name: str) -> _Any:
    if name not in _LAZY:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    module, attr = _LAZY[name]
    value = getattr(_importlib.import_module(module), attr)
    globals()[name] = value
    return value


__all__ = [
    "ENGINES",
    "PLUGIN_API",
    "PLUGIN_API_OLDEST",
    "Connection",
    "Dialect",
    "EnginePlugin",
    "EqualityDelete",
    "Finite",
    "Lifted",
    "Native",
    "Profile",
    "Runner",
    "SQLFrontEnd",
    "Scan",
    "Setting",
    "Sharded",
    "Store",
    "UnsupportedError",
    "dialect_tables",
    "installed",
    "plugins",
    "run",
    "run_sharded",
]

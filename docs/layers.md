# The layers of the Python package

Sverify's Python modules import each other in one order, from the base up
([#730](https://github.com/AlexanderNenninger/sverify/issues/730)). A
module imports from its own layer and the layers below it, and the imports
inside a layer form no cycle. That holds for imports inside a function too:
one there only loads a module late, and is never used to import against
the order. Imports under `if TYPE_CHECKING:` are for annotations and may name
any module. [`python/tests/test_layers.py`](../python/tests/test_layers.py)
holds the order (`LAYERS`) and fails on an import against it. It also
checks that the table below lists the same modules, in the same order.

| Layer | Modules | Job |
|---|---|---|
| base | `_meta`, `_duration`, `_stages`, `_cursor`, `_unsupported`, `_fired`, `_plan_read`, `_stops`, `_user_text`, `_vacuity`, `_lean_tables`, `_functions`, `_case_tables`, `_dialect`, `_decorrelation`, `black_box`, `_engines`, `_support`, `plan_json`, `_enums`, `_to_schema`, `_scan`, `_run_schema`, `_decimals`, `_proof_cache`, `_proof_env`, `_manifests`, `_checker`, `_reply`, `_lean_eval`, `_keys`, `_hashes`, `_weighted`, `_store`, `_parts`, `_hooks`, `_threads`, `_pipe`, `_plugins` | The version and the checker protocol, durations, timings, cursors as JSON, errors, whether an engine's error is a run-time check firing, the checks at an engine's limit, preconditions no row can meet, the engines the plugins name, the snapshot of Lean's tables, the function tables, the values `UPPER` and `LOWER` raise on, where the reference reads DuckDB SQL differently from DuckDB, what a correlated scalar subquery may hold to be decorrelated, the plan JSON both frontends write, the mark of an `ENUM`'s text, the cast of rows to a schema, the schema a plan was verified for, the names 0.9.0 renamed, the reference's decimal types, running `substrait-check`, the one reading of its proofs and transfers, its cache of proofs, the environment settings a proof reads, the engine manifests it loads and Lean's evaluation of plans, key equality for pyarrow matches (one zero, one NaN), the columns behind a hash key, weighted row counts, the state store contract, with its operations on Arrow tables, and the parts of Parquet files Polars and Spark keep a state in, the hooks, work on several threads that a Ctrl-C can stop, `Pipeable`, the plugin interface engines register through |
| frontends | `ibis_substrait`, `sql_lift` | Ibis expressions and DuckDB SQL to Substrait plans |
| writers and engines | `sql` | The SQL dialects and the engines that run a written plan; DuckDB, Polars and Spark are packages of their own (`engines/duckdb/`, `engines/polars/`, `engines/spark/`) |
| checker | `_context`, `engine`, `_engine_settings`, `_builtin` | The context source (D80) read for `CURRENT_TIMESTAMP` and `ibis.now()`, connections, `plan_json`, `run_plan`, delta plans, the engines' settings, sverify's own engines as plugins |
| conditions | `observation`, `counterexample`, `conditions`, `_quarantine`, `_text_conditions` | The table conditions and their checks on data, what a result is observed up to, the counterexample search, the rows a source sets aside |
| report | `routes`, `_margin_input`, `_proposal`, `report`, `_verdict`, `report_json`, `substrait_export`, `_substrait_shims`, `_substrait_ranges` | What a proof found (`Report`, `Issue`, the errors that carry a report), the one report of a checker answer (`verdict`), the routes a plan runs by, a margin check's input, a proposal and its confirmation, the report as JSON and as Substrait |
| transform | `proposers`, `contracts` | The proposers `infer` and `search`, and the conditions `infer` writes; `verify`, inferred preconditions, composition and provenance, `transform` |
| incremental | `_state`, `_retention`, `_exact_sum`, `_linear`, `_semi`, `_touched`, `_joins`, `_needs`, `_lineage`, `incremental`, `_store_checks`, `_refresh_checks` | Incremental views and their state, with the exact state of a maintained aggregate of doubles |
| io | `io` | Delta and Iceberg sources and sinks |
| nodes | `steps`, `nodes`, `sql_model`, `partition`, `asof` | Pipelines: nodes, steps, SQL steps, partitioned and as-of nodes |
| integrations | `odcs`, `openlineage` | Data contracts (ODCS) and OpenLineage events |
| public | `cli`, `testing`, `pytest_plugin`, `display`, `engines`, `errors`, `types`, `sverify` | The public modules and the `sverify` command |

Code imports each name from the module that defines it: `sverify.contracts`
re-exports nothing of `conditions` or `report`
([#2081](https://github.com/AlexanderNenninger/sverify/issues/2081)).

## Where a lower layer needs a higher one

In a few places a lower layer calls a higher one, through `sverify._hooks`, which
imports nothing of sverify at load time; the `sverify` command reaches the
core through it too. `import sverify` loads its public names on first use,
so a hook loads its module by name the first time it is called.

- `_hooks.nodes` (`NodeHooks`): a source's `pipe` and a transform called on
  sources build nodes. `sverify.nodes` registers the hooks.
- `_hooks.export` and `_hooks.report_json`: `Report` writes and reads
  itself as Substrait (`to_substrait`, `substrait_contract`, `from_substrait`) and
  as JSON (`to_json`, `from_json`) through `sverify.substrait_export` and
  `sverify.report_json`.
- `_hooks.lineage`: a refresh with `lineage=` sends its events through
  `sverify.openlineage`.
- `sverify.observation.Tolerant`: the observation's check of a condition
  allows for a tolerance on doubles when the condition is `approx`'s.
  `conditions.Approx` derives from it.

## Readings the frontends share

The Ibis producer, the SQL lift, the SQL writer and the Polars engine read
some constructs the same way. Each such reading is defined in one place
([#731](https://github.com/AlexanderNenninger/sverify/issues/731)).

| Construct | Defined in | Read by |
|---|---|---|
| Decimal types of `+`, `-`, `×`, `SUM`, `AVG` (`Parse.decimalCall`) | `_decimals` | `ibis_substrait/_base.py`, `sql/core/_base.py`, `sverify_polars/expr.py`, `_linear.py`, `report.py` |
| The common type of decimals (`CASE`, `COALESCE`, `IN`) | `_decimals.common` | `ibis_substrait/_base.py`, `sql_lift/_base.py` |
| `BETWEEN`, as `x >= lo AND x <= hi` | `plan_json.between` | `ibis_substrait/core.py`, `ibis_substrait/temporal.py`, `sql_lift/core.py` |
| `IN` lists, and an integer range as `BETWEEN` ([#691](https://github.com/AlexanderNenninger/sverify/issues/691)) | `plan_json.in_values`, `plan_json.int_range` | `ibis_substrait/core.py`, `sql_lift/core.py` |
| `CAST` and `TRY_CAST` | `plan_json.cast_json` | `ibis_substrait/casts.py`, `sql_lift/casts.py` |
| Literals, types, decimal types of values | `plan_json.literal`, `type_json`, `decimal_dtype`, `decimal_type_of` | both frontends |
| A correlated scalar subquery as a left join with its aggregates grouped by the keys ([#813](https://github.com/AlexanderNenninger/sverify/issues/813)) | `_decorrelation` | `ibis_substrait/relations.py`, `sql_lift/parse.py` |

The SQL lift's arithmetic on decimals follows DuckDB (`sql_lift/core.py`,
and `_digits` in `sql_lift/toolkit.py`): a product of two decimals of at most
18 digits has at most 18, and its casts round as the engine profile says
([engine profiles](engine-profiles.md)). Those rules are DuckDB's
semantics, and they stay in the lift. Spark's lift types decimals as Spark
does, in its own translations (`sverify_spark/sql.py`), and both read the
types of `sum` and `avg` from `Surface.decimal_measure`.

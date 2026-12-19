# Add an engine from outside

A package outside this repository can give sverify an engine: a profile to verify plans under, a runtime to run them, a SQL dialect to write or read, or any of the three. This page is for an engine author who has a Python package (and, for a profile, a Lean package) and wants sverify to find it. It takes the entry point, the plugin object and the checks that keep it in step with sverify. The in-tree engines [`sverify-duckdb`](../engines/duckdb/README.md), [`sverify-polars`](../engines/polars/README.md) and [`sverify-spark`](../engines/spark/README.md) register through the same interface, and private plugins use the same API.

The interface gets one minor release of notice: a part that is to go or to change incompatibly is deprecated in one minor release and changed in the next, which bumps `PLUGIN_API`. A new optional part needs neither ([stability](stability.md#the-python-api)).

## Choose what the engine brings

A `ProfilePlugin` is made of parts. Each is optional, and a plugin brings only the ones its engine has ([the plugin's fields](engine-profiles.md#engine-profiles-from-outside)):

- `profile`, a `Profile`: what the engine computes, proved in a Lean package with a checker built over it. With it installed, `verify(semantics="<engine>")` checks under the profile and `sverify.routes.choose` routes plans to the engine;
- `runtime`, a `Runtime` subclass: `sverify.engines.run` runs plans on the engine, a `Connection` takes it when it is `local`, and an incremental view keeps its state there;
- `dialect`: the SQL that `Node.to_sql` and `Report.to_sql` write;
- `sql`, a `SQLFrontEnd`: the SQL that `sverify.sql(dialect=...)` and `sverify check --dialect` read.

An engine with a dialect and no profile gets the portable profile's translation, with no class claimed. [`sverify-fabric`](../engines/fabric/README.md) is that case: a T-SQL front-end, with no profile and no runtime. Nothing bounds such an engine's doubles, so its route is refused where a postcondition holds a double the plan computes or the plan's rows depend on one (#4171). A route is also refused where the plugin's writer refuses the plan (`Dialect.refuse_plan`).

## Register the plugin

Declare the plugin in the package's entry points. The group `sverify.profiles` is the only place sverify looks for engines:

```toml
# skip: a package's pyproject.toml, not a Python example
[project.entry-points."sverify.profiles"]
myengine = "my_package:PLUGIN"
```

[`sverify-duckdb`'s `pyproject.toml`](../engines/duckdb/pyproject.toml) does the same with `duckdb = "sverify_duckdb:PLUGIN"`.

In `my_package/__init__.py`, check the interface before anything else. A build from `main` carries its release's version number, so a version pin cannot tell it from PyPI's sverify, and the check names the mismatch in place of a `TypeError` deep in a run:

```python
# skip: needs a package that installs beside sverify
from sverify import profiles

BUILT_FOR = ...  # sverify.profiles.PLUGIN_API in the release you build against

if getattr(profiles, "PLUGIN_API", None) != BUILT_FOR:
    raise ImportError(
        "my-package needs a sverify of its own build: "
        "install both from the same release (`pip install -U sverify my-package`)"
    )

from sverify.profiles import ProfilePlugin, Setting, SQLFrontEnd

PLUGIN = ProfilePlugin(
    "myengine",
    title="My Engine",
    sql=SQLFrontEnd("myengine", lift_myengine),
)
```

The check and the plugin follow [`sverify_fabric/__init__.py`](../engines/fabric/src/sverify_fabric/__init__.py), the smallest of the in-tree ones. `BUILT_FOR` is the package's own constant, the value of `sverify.profiles.PLUGIN_API` in the sverify release it builds against. Update it when you rebuild against a release that bumps `PLUGIN_API`. [`sverify.profiles.ProfilePlugin`](https://github.com/AlexanderNenninger/sverify/blob/main/python/src/sverify/profiles.py) documents each field in its docstring, and `SQLFrontEnd` says what `lift` takes and returns.

Pin the sverify version the package was built for in its dependencies. An engine has one record. A package's record replaces a built-in one of the same engine whole, as a package that brings Snowflake's profile replaces sverify's own Snowflake writer, so it names every part, its dialect too. Where two installed packages register one engine, sverify warns and refuses the engine's name until one is uninstalled.

## Add a runtime and a dialect

Give the plugin a runtime and a dialect to run and write plans. [`sverify_duckdb`](../engines/duckdb/src/sverify_duckdb/__init__.py) has, among others:

- `runtime`: `DuckDBRuntime`, a subclass of `Runtime`. Its methods keep an incremental view's state on the engine, and its class attributes run plans: `run(con, plan_json, session, *, keep, finite, tie_free)` runs a plan in Lean's written form over a `Connection`'s tables, and `version` and `read_settings` are what a route checks the run against. A runtime that can read its version only on a connection (`version` returns None before) sets `run_version`: given the caller's session, or None for its own connection, which it opens, it returns the version there. A verified run or refresh reads it before anything runs and checks it against the profile. Without a runtime, a view refreshed on the engine is an error;
- `dialect`: a callable without arguments that returns the `sverify.sql.Dialect` that `to_sql` writes (DuckDB's `_dialect` returns `DUCKDB`). The dialect also says whether the engine keeps a result's row order (`rows`) and which context functions it writes natively (`context_native`);
- `profile.settings`: the engine settings the profile assumes (`Setting`), checked before a routed run;
- `functions`, `window_functions`, `refuses` and `guards`: the functions the engine runs that not every engine runs, and the ones it refuses with a reason.

Six methods of `Runtime` have defaults a runtime may override: `read` returns the rows of a table format's files (`Scan`), `ibis` the Ibis backend a connection's own Ibis queries run on, `sink_writer` the writer of a Delta or Iceberg sink's files from the engine's state, `write_files` writes a state's rows as Parquet files into a sink's new directory, `footer_bounds` says for which column types the engine's Parquet footers hold bounds a reader may skip files by, and `limits` a note where the engine cannot apply a memory limit. `footer_bounds` takes at most the types `sverify.profiles.probed_footer_type` accepts, the ones the writer facts probe. DuckDB's runtime overrides the first three. Polars's and Spark's take DuckDB's `read` and `ibis`, and Polars's `limits` says it has no memory cap.

A runtime takes no secrets as values. It lists them in `Runtime.credentials`, and the run passes each as a `Secret` that the runtime resolves when it connects ([credentials](how-to-credentials.md)).

## Add a profile

A profile has a Lean side. The package requires this repository, proves its engine sound, states its entry and builds a checker over `builtinEntries ++ [its entry]`, which the plugin's `Profile` names in `checker`. The template [`docs/templates/engine/`](templates/engine/outside/lakefile.lean) is that package without its engine, and [`DummyEngine.lean`](templates/engine/SubstraitCheckExamples/DummyEngine.lean) is the file to copy. [Engine profiles from outside](engine-profiles.md#engine-profiles-from-outside) walks through the Lean side, and the [Outside engine workflow](../.github/workflows/outside-engine.yml) builds the template outside the workspace.

A `Profile` without a `checker` is checked by sverify's own checker, which has the in-tree engines' profiles; an outside engine names its own. `$SVERIFY_CHECKER` still takes precedence over a plugin's checker.

## Record facts and replays

Sverify reads no facts when it runs. Facts are the evidence the profile is built from, one JSON document each in `<engine>/facts/`, in the format of [`fact.schema.json`](../engines/fact.schema.json) ([what a fact is](https://github.com/AlexanderNenninger/sverify/blob/main/engines/README.md#what-a-fact-is)). A plugin names a fact where a rule depends on one: the profile's `context_fact` for `CURRENT_TIMESTAMP` and `CURRENT_DATE`, `refuses` for a function the engine refuses. The in-tree engines keep their replays beside their facts (`engines/duckdb/replay/`), which the repository's maintainers' tooling reads.

## Test it

Test the plugin in the way the repository's own tests do: [`test_profile_plugins.py`](../python/tests/test_profile_plugins.py) installs a plugin object in place of an entry point and checks that its profile, routes, settings and runtime are used. Installed engines also run under the pytest fixture `sv_engine` ([production](how-to-production.md)).

## Next

The "Plugin API" section of the API reference has each part's docstring.

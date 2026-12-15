# Add an engine from outside

<style>
main table, main .gd-table-scroll > table {
  table-layout: fixed; width: 100% !important; min-width: 0; font-size: 0.85rem;
}
main table th, main table td {
  overflow-wrap: anywhere; white-space: normal; vertical-align: top;
}
main table code { white-space: normal; }
main :not(pre) > code { font-size: 0.875em !important; line-height: inherit; }
main section.level2 {
  border-top: 1px solid var(--bs-border-color, #dee2e6);
  margin-top: 2.25rem; padding-top: 0.75rem;
}
</style>

A package outside this repository can give sverify an engine: a profile to verify plans under, a runtime to run them, a SQL dialect to write or read, or any of the three. This page is for an engine author who has a Python package (and, for a profile, a Lean package) and wants sverify to find it. It takes the entry point, the plugin object and the checks that keep it in step with sverify. The in-tree engines [`sverify-duckdb`](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/README.md), [`sverify-polars`](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/README.md) and [`sverify-spark`](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/README.md) register through the same interface, and private plugins use the same API.

The interface gets one minor release of notice: a part that is to go or to change incompatibly is deprecated in one minor release and changed in the next, which bumps [PLUGIN_API](../reference/profiles.PLUGIN_API.md#sverify.profiles.PLUGIN_API). A new optional part needs neither ([stability](../semantics/stability.md#the-python-api)).


# Choose what the engine brings

A [ProfilePlugin](../reference/profiles.ProfilePlugin.md#sverify.profiles.ProfilePlugin) is made of parts. Each is optional, and a plugin brings only the ones its engine has ([the plugin's fields](engine-profiles.md#engine-profiles-from-outside)):

- [profile](../reference/profiles.ProfilePlugin.md#sverify.profiles.ProfilePlugin.profile), a [Profile](../reference/profiles.Profile.md#sverify.profiles.Profile): what the engine computes, proved in a Lean package with a checker built over it. With it installed, `verify(semantics="<engine>")` checks under the profile and `sverify.routes.choose` routes plans to the engine;
- [runtime](../reference/profiles.ProfilePlugin.md#sverify.profiles.ProfilePlugin.runtime), a [Runtime](../reference/profiles.Runtime.md#sverify.profiles.Runtime) subclass: [sverify.engines.run](../reference/engines.run.md#sverify.engines.run) runs plans on the engine, a [Connection](../reference/engines.Connection.md#sverify.engines.Connection) takes it when it is `local`, and an incremental view keeps its state there;
- [dialect](../reference/types.Reading.md#sverify.types.Reading.dialect): the SQL that [Node.to_sql](../reference/Node.to_sql.md#sverify.Node.to_sql) and [Report.to_sql](../reference/Report.to_sql.md#sverify.Report.to_sql) write;
- [sql](../reference/types.Needed.md#sverify.types.Needed.sql), a [SQLFrontEnd](../reference/profiles.SQLFrontEnd.md#sverify.profiles.SQLFrontEnd): the SQL that `sverify.sql(dialect=...)` and `sverify check --dialect` read.

An engine with a dialect and no profile gets the portable profile's translation, with no class claimed. [`sverify-fabric`](https://github.com/AlexanderNenninger/sverify/blob/main/engines/fabric/README.md) is that case: a T-SQL front-end, with no profile and no runtime. Nothing bounds such an engine's doubles, so its route is refused where a postcondition holds a double the plan computes or the plan's rows depend on one (#4171). A route is also refused where the plugin's writer refuses the plan ([Dialect.refuse_plan](../reference/sql.Dialect.md#sverify.sql.Dialect.refuse_plan)).


# Register the plugin

Declare the plugin in the package's entry points. The group `sverify.profiles` is the only place sverify looks for engines:

``` toml
# skip: a package's pyproject.toml, not a Python example
[project.entry-points."sverify.profiles"]
myengine = "my_package:PLUGIN"
```

[`sverify-duckdb`'s `pyproject.toml`](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/pyproject.toml) does the same with `duckdb = "sverify_duckdb:PLUGIN"`.

In `my_package/__init__.py`, check the interface before anything else. A build from [main](../reference/cli.main.md#sverify.cli.main) carries its release's version number, so a version pin cannot tell it from PyPI's sverify, and the check names the mismatch in place of a `TypeError` deep in a run:

``` python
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

The check and the plugin follow [`sverify_fabric/__init__.py`](https://github.com/AlexanderNenninger/sverify/blob/main/engines/fabric/src/sverify_fabric/__init__.py), the smallest of the in-tree ones. `BUILT_FOR` is the package's own constant, the value of [sverify.profiles.PLUGIN_API](../reference/profiles.PLUGIN_API.md#sverify.profiles.PLUGIN_API) in the sverify release it builds against. Update it when you rebuild against a release that bumps [PLUGIN_API](../reference/profiles.PLUGIN_API.md#sverify.profiles.PLUGIN_API). [`sverify.profiles.ProfilePlugin`](https://github.com/AlexanderNenninger/sverify/blob/main/python/src/sverify/profiles.py) documents each field in its docstring, and [SQLFrontEnd](../reference/profiles.SQLFrontEnd.md#sverify.profiles.SQLFrontEnd) says what [lift](../reference/profiles.SQLFrontEnd.md#sverify.profiles.SQLFrontEnd.lift) takes and returns.

Pin the sverify version the package was built for in its dependencies. An engine has one record. A package's record replaces a built-in one of the same engine whole, as a package that brings Snowflake's profile replaces sverify's own Snowflake writer, so it names every part, its dialect too. Where two installed packages register one engine, sverify warns and refuses the engine's name until one is uninstalled.


# Add a runtime and a dialect

Give the plugin a runtime and a dialect to run and write plans. [`sverify_duckdb`](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/src/sverify_duckdb/__init__.py) has, among others:

- [runtime](../reference/profiles.ProfilePlugin.md#sverify.profiles.ProfilePlugin.runtime): `DuckDBRuntime`, a subclass of [Runtime](../reference/profiles.Runtime.md#sverify.profiles.Runtime). Its methods keep an incremental view's state on the engine, and its class attributes run plans: `run(con, plan_json, session, *, keep, finite, tie_free)` runs a plan in Lean's written form over a [Connection](../reference/engines.Connection.md#sverify.engines.Connection)'s tables, and [version](../reference/types.Reading.md#sverify.types.Reading.version) and `read_settings` are what a route checks the run against. Without a runtime, a view refreshed on the engine is an error;
- [dialect](../reference/types.Reading.md#sverify.types.Reading.dialect): a callable without arguments that returns the [sverify.sql.Dialect](../reference/sql.Dialect.md#sverify.sql.Dialect) that [to_sql](../reference/sql.to_sql.md#sverify.sql.to_sql) writes (DuckDB's `_dialect` returns `DUCKDB`). The dialect also says whether the engine keeps a result's row order ([rows](../reference/io.Fact.md#sverify.io.Fact.rows)) and which context functions it writes natively ([context_native](../reference/sql.Dialect.md#sverify.sql.Dialect.context_native));
- `profile.settings`: the engine settings the profile assumes ([Setting](../reference/profiles.Setting.md#sverify.profiles.Setting)), checked before a routed run;
- [functions](../reference/profiles.ProfilePlugin.md#sverify.profiles.ProfilePlugin.functions), [window_functions](../reference/profiles.ProfilePlugin.md#sverify.profiles.ProfilePlugin.window_functions), [refuses](../reference/profiles.ProfilePlugin.md#sverify.profiles.ProfilePlugin.refuses) and [guards](../reference/sql.Dialect.md#sverify.sql.Dialect.guards): the functions the engine runs that not every engine runs, and the ones it refuses with a reason.

Six methods of [Runtime](../reference/profiles.Runtime.md#sverify.profiles.Runtime) have defaults a runtime may override: [read](../reference/odcs.read.md#sverify.odcs.read) returns the rows of a table format's files ([Scan](../reference/engines.Scan.md#sverify.engines.Scan)), [ibis](../reference/profiles.Runtime.md#sverify.profiles.Runtime.ibis) the Ibis backend a connection's own Ibis queries run on, [sink_writer](../reference/profiles.Runtime.md#sverify.profiles.Runtime.sink_writer) the writer of a Delta or Iceberg sink's files from the engine's state, [write_files](../reference/engines.parts.Backend.md#sverify.engines.parts.Backend.write_files) writes a state's rows as Parquet files into a sink's new directory, [footer_bounds](../reference/profiles.Runtime.md#sverify.profiles.Runtime.footer_bounds) says for which column types the engine's Parquet footers hold bounds a reader may skip files by, and [limits](../reference/profiles.Runtime.md#sverify.profiles.Runtime.limits) a note where the engine cannot apply a memory limit. [footer_bounds](../reference/profiles.Runtime.md#sverify.profiles.Runtime.footer_bounds) takes at most the types [sverify.profiles.probed_footer_type](../reference/profiles.probed_footer_type.md#sverify.profiles.probed_footer_type) accepts, the ones the writer facts probe. DuckDB's runtime overrides the first three. Polars's and Spark's take DuckDB's [read](../reference/odcs.read.md#sverify.odcs.read) and [ibis](../reference/profiles.Runtime.md#sverify.profiles.Runtime.ibis), and Polars's [limits](../reference/profiles.Runtime.md#sverify.profiles.Runtime.limits) says it has no memory cap.

A runtime takes no secrets as values. It lists them in `Runtime.credentials`, and the run passes each as a [Secret](../reference/io.Secret.md#sverify.io.Secret) that the runtime resolves when it connects ([credentials](../examples/how-to-credentials.md)).


# Add a profile

A profile has a Lean side. The package requires this repository, proves its engine sound, states its entry and builds a checker over `builtinEntries ++ [its entry]`, which the plugin's [Profile](../reference/profiles.Profile.md#sverify.profiles.Profile) names in [checker](../reference/profiles.Profile.md#sverify.profiles.Profile.checker). The template [`docs/templates/engine/`](https://github.com/AlexanderNenninger/sverify/blob/main/docs/templates/engine/outside/lakefile.lean) is that package without its engine, and [`DummyEngine.lean`](https://github.com/AlexanderNenninger/sverify/blob/main/docs/templates/engine/SubstraitCheckExamples/DummyEngine.lean) is the file to copy. [Engine profiles from outside](engine-profiles.md#engine-profiles-from-outside) walks through the Lean side, and the [Outside engine workflow](https://github.com/AlexanderNenninger/sverify/blob/main/.github/workflows/outside-engine.yml) builds the template outside the workspace.

A [Profile](../reference/profiles.Profile.md#sverify.profiles.Profile) without a [checker](../reference/profiles.Profile.md#sverify.profiles.Profile.checker) is checked by sverify's own checker, which has the in-tree engines' profiles; an outside engine names its own. `$SVERIFY_CHECKER` still takes precedence over a plugin's checker.


# Record facts and replays

Sverify reads no facts when it runs. Facts are the evidence the profile is built from, one JSON document each in `<engine>/facts/`, in the format of [`fact.schema.json`](https://github.com/AlexanderNenninger/sverify/blob/main/engines/fact.schema.json) ([what a fact is](https://github.com/AlexanderNenninger/sverify/blob/main/engines/README.md#what-a-fact-is)). A plugin names a fact where a rule depends on one: the profile's [context_fact](../reference/profiles.Profile.md#sverify.profiles.Profile.context_fact) for `CURRENT_TIMESTAMP` and `CURRENT_DATE`, [refuses](../reference/profiles.ProfilePlugin.md#sverify.profiles.ProfilePlugin.refuses) for a function the engine refuses. The in-tree engines keep their replays beside their facts (`engines/duckdb/replay/`), which the repository's maintainers' tooling reads.


# Test it

Test the plugin in the way the repository's own tests do: [`test_profile_plugins.py`](https://github.com/AlexanderNenninger/sverify/blob/main/python/tests/test_profile_plugins.py) installs a plugin object in place of an entry point and checks that its profile, routes, settings and runtime are used. Installed engines also run under the pytest fixture `sv_engine` ([production](../examples/how-to-production.md)).


# Next

The "Plugin API" section of the API reference has each part's docstring.

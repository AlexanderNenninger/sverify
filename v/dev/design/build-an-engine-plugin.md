# Build an engine plugin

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

In this tutorial you build `sverify-toysql`, a package that gives sverify a new engine. The engine reads its own SQL dialect, Toy SQL, and runs plans on DuckDB, for which it requires a token. Once you install the package, `sverify.sql(query, dialect="toysql")` reads Toy SQL into a plan, the checker verifies it, and [Report.run](../reference/Report.run.md#sverify.Report.run) runs it on the engine.

You need Python 3.12 or later. In a new environment, install sverify and pytest:

``` bash
# skip: installs from PyPI
pip install "sverify[duckdb]" pytest
```

Your package pins the minor release of sverify you build it against, which `python -c "import sverify; print(sverify.__version__)"` prints. For the profile, you also need Git and Lean's toolchain manager, [elan](https://github.com/leanprover/elan), since a profile is proved.

The finished package is [`docs/templates/engine/toysql/`](https://github.com/AlexanderNenninger/sverify/tree/main/docs/templates/engine/toysql) in sverify's repository. CI installs it, runs its tests and runs this page's examples ([`test_engine_plugin_tutorial.py`](https://github.com/AlexanderNenninger/sverify/blob/main/python/tests/test_engine_plugin_tutorial.py)), so the output after each step is what sverify prints. [Engine profiles from outside](engine-profiles.md#engine-profiles-from-outside) explains how a plugin fits sverify's design, and the [API reference](../reference/)'s Plugin API section states every field.


# Laying out the package

Toy SQL has DuckDB's syntax, and its `/` of two integers truncates, where DuckDB's gives a double. Its engine runs plans on DuckDB. The package has three modules, one for each part of the plugin, and a test file:

``` text
sverify-toysql/
├── pyproject.toml
├── src/sverify_toysql/
│   ├── __init__.py    # the plugin
│   ├── dialect.py     # the SQL front-end
│   └── runner.py      # the runner
└── tests/test_toysql.py
```

Write `pyproject.toml`. Sverify finds engines in the entry-point group `sverify.engines` and nowhere else, so declare the plugin there:

``` toml
# pyproject.toml
[project]
name = "sverify-toysql"
version = "0.1.0"
description = "Toy SQL as an engine of sverify, run on DuckDB: an example"
requires-python = ">=3.12"
# The minor release `BUILT_FOR` names (`PLUGIN_API`): a plugin pins it.
dependencies = ["sverify[duckdb]>=0.14.0.dev0,<0.15"]

[project.entry-points."sverify.engines"]
toysql = "sverify_toysql:PLUGIN"

[build-system]
requires = ["hatchling>=1.27"]
build-backend = "hatchling.build"

[tool.hatch.build.targets.wheel]
packages = ["src/sverify_toysql"]
```

The entry point's name, `toysql`, is the engine's name: sverify skips a record whose entry point has another name, with an [EnginePluginWarning](../reference/errors.EnginePluginWarning.md#sverify.errors.EnginePluginWarning). Where the engine is first used, sverify checks the functions the record refuses and the SQL dialect it names, and refuses a name it does not know. Its value names the plugin object, `PLUGIN`, which you write in `__init__.py` after the dialect.


# Reading the dialect

A front-end turns the dialect's text into a plan. Sverify parses the text with SQLGlot first, to find the tables a query reads, so the dialect needs a SQLGlot class. SQLGlot has none for Toy SQL, so subclass the closest one, DuckDB's. SQLGlot registers the class `Toysql` as the dialect `toysql`.

The lift, `lift_toysql(query, schemas, semantics)`, takes the query, the Ibis schemas of the tables it reads and the name of the semantics to read it under. It returns a [Lifted](../reference/engines.Lifted.md#sverify.engines.Lifted): the plan, with its output schema. Toy SQL reads a short list of constructs. Each of them means in Toy SQL what it means in DuckDB's SQL, so the lift passes the text to DuckDB's front-end. The lift refuses every other construct, `/` among them, since Toy SQL's `/` differs from DuckDB's.

Write `src/sverify_toysql/dialect.py`:

``` python
# src/sverify_toysql/dialect.py
"""Toy SQL's dialect: its SQLGlot class and the lift of its text to a plan."""

from collections.abc import Mapping
from typing import Any

import sqlglot
import sqlglot.expressions as exp
from sqlglot.dialects.duckdb import DuckDB
from sverify import engines
from sverify.engines import Lifted
from sverify.errors import UnsupportedError


class Toysql(DuckDB):
    """Toy SQL: DuckDB's syntax, with a `/` of integers that truncates."""


#: The constructs Toy SQL reads, by SQLGlot node: names, literals, logic,
#: comparisons and integer `+`, `-` and `*`, each as DuckDB computes it.
READS = (
    exp.Select, exp.From, exp.Where, exp.Table, exp.TableAlias, exp.Alias,
    exp.Identifier, exp.Column, exp.Star, exp.Paren, exp.Literal, exp.Null,
    exp.Boolean, exp.And, exp.Or, exp.Not, exp.Is, exp.EQ, exp.NEQ, exp.LT,
    exp.LTE, exp.GT, exp.GTE, exp.Add, exp.Sub, exp.Mul, exp.Neg,
)  # fmt: skip


def lift_toysql(query: str, schemas: Mapping[str, Any], semantics: str) -> Lifted:
    """Toy SQL `query` lifted to a plan over the Ibis schemas `schemas`.

    Every construct it reads means in Toy SQL what it means in DuckDB's SQL,
    so DuckDB's front-end lifts the text: under `"toysql"` as DuckDB computes
    it, the engine Toy SQL runs on, and under `"portable"` as the reference
    does. Off the list, `/` among them, it refuses.
    """
    tree = sqlglot.parse_one(query, read="toysql")
    for node in tree.walk():
        if not isinstance(node, READS):
            raise UnsupportedError(
                f"Toy SQL does not read {node.sql('toysql')!r} yet; it reads names, "
                "literals, logic, comparisons and integer +, - and *"
            )
    reading = {"toysql": "duckdb", "portable": "portable"}.get(semantics)
    if reading is None:
        raise ValueError(f"Toy SQL reads semantics 'toysql' or 'portable', not {semantics!r}")
    duckdb_sql = engines.plugins()["duckdb"].sql
    assert duckdb_sql is not None
    return duckdb_sql.lift(tree.sql("duckdb"), schemas, reading)
```

Call the lift on its own first. The package isn't installed yet, so start Python in the package's folder with `src` on its path:

``` bash
# skip: starts an interactive Python
PYTHONPATH=src python
```

``` python
import ibis
from sverify.errors import UnsupportedError
from sverify_toysql.dialect import lift_toysql

schemas = {"orders": ibis.schema({"id": "int64", "amount": "int64"})}
lifted = lift_toysql("SELECT id, amount + 1 AS next FROM orders", schemas, "portable")
print(lifted.schema.names)
# ('id', 'next')
try:
    lift_toysql("SELECT amount / 2 AS half FROM orders", schemas, "portable")
except UnsupportedError as e:
    print(e)
# Toy SQL does not read 'amount / 2' yet; it reads names, literals, logic, comparisons and integer +, - and *
```

The front-end decides what the SQL means, so it is part of the [trusted base](trusted-base.md): the checker proves the plan the lift gives it. [`SQLFrontEnd`](../reference/) states what the lift must keep and what sverify checks around it.


# Registering the plugin

The plugin is an [EnginePlugin](../reference/engines.EnginePlugin.md#sverify.engines.EnginePlugin), in `src/sverify_toysql/__init__.py`. Its interface has a revision number, [PLUGIN_API](../reference/engines.PLUGIN_API.md#sverify.engines.PLUGIN_API). Read it in the sverify you build against:

``` python
from sverify.engines import PLUGIN_API

print(PLUGIN_API)
# 21
```

Write `src/sverify_toysql/__init__.py`. The record states that revision as a number of its own, [built_for](../reference/engines.EnginePlugin.md#sverify.engines.EnginePlugin.built_for):

``` python
# src/sverify_toysql/__init__.py
from sverify.engines import EnginePlugin, SQLFrontEnd

from sverify_toysql.dialect import lift_toysql

#: `sverify.engines.PLUGIN_API` in the release this package is built against.
BUILT_FOR = 21

PLUGIN = EnginePlugin(
    engine="toysql",
    title="Toy SQL",
    sql=SQLFrontEnd("toysql", lift_toysql, assumes="Toy SQL 0.1.0"),
    built_for=BUILT_FOR,
)
```

Sverify loads the plugin where [built_for](../reference/engines.EnginePlugin.md#sverify.engines.EnginePlugin.built_for) lies between [PLUGIN_API_OLDEST](../reference/engines.PLUGIN_API_OLDEST.md#sverify.engines.PLUGIN_API_OLDEST) and [PLUGIN_API](../reference/engines.PLUGIN_API.md#sverify.engines.PLUGIN_API). Outside that range, or without [built_for](../reference/engines.EnginePlugin.md#sverify.engines.EnginePlugin.built_for), it skips the plugin with an [EnginePluginWarning](../reference/errors.EnginePluginWarning.md#sverify.errors.EnginePluginWarning) that names the plugin, its revision and the range sverify takes.

[SQLFrontEnd](../reference/engines.SQLFrontEnd.md#sverify.engines.SQLFrontEnd)'s first argument is the dialect's SQLGlot name, which users pass as `dialect=`. [assumes](../reference/types.Reading.md#sverify.types.Reading.assumes) names the engine version the reading depends on. The interface changes with a minor release's notice ([stability](../semantics/stability.md#the-python-api)).

Install the package, in the environment you run sverify in:

``` bash
# skip: installs the package
pip install -e .
```

Sverify reads the entry points once per process. To try a record in a running process, such as a notebook, register it for a block instead: inside `with engines.installed(PLUGIN):` the record counts as installed, engine lists included. Sverify keeps a lifted query until a record, a manifest file or the checker changes, so a lift gives one plan for one query, schema and semantics. In a new Python process, check that sverify finds the plugin:

``` python
from sverify import engines

print(engines.plugins()["toysql"].title)
# Toy SQL
```

Now `sverify.sql` reads Toy SQL, and [verify](../reference/verify.md#sverify.verify) checks the plan. `amount + 1` overflows at the top of `int64`, so the query needs a precondition on `amount`:

``` python
import ibis
import sverify as sv

schemas = {"orders": ibis.schema({"id": "int64", "amount": "int64"})}
query = "SELECT id, amount + 1 AS next FROM orders WHERE amount > 0"
orders = ibis.table(schemas["orders"], name="orders")
step = sv.sql(query, dialect="toysql", tables={"orders": orders})
report = sv.verify(step, tables=schemas, requires={"orders": ["amount < 1000"]})
print(report)
# proved
# Each run checks on the data:
#   orders: amount < 1000
# Notes:
#   sql read by sverify-toysql 0.1.0 (toysql), reading Toy SQL 0.1.0
# Known about the output:
#   id: any integer or NULL
#   next: an integer in [2, 1000]
```

The report names the package that read the SQL and what its reading assumes.

A query outside the dialect fails with the lift's error:

``` python
from sverify.errors import UnsupportedError

try:
    sv.sql("SELECT amount / 2 AS half FROM orders", dialect="toysql", tables={"orders": orders})
except UnsupportedError as e:
    print(e)
# Toy SQL does not read 'amount / 2' yet; it reads names, literals, logic, comparisons and integer +, - and *
```


# Running plans on the engine

A runner runs plans on the engine, and a store keeps an incremental pipeline's state there. An engine that keeps no state names no store, and sverify refuses a refresh on it. Toy SQL uses DuckDB's store, and DuckDB's runner with two fields of its own: the function that runs a plan and the secrets the function takes. It keeps DuckDB's version: an engine that runs on another reports that engine's version, and sverify compares it with the versions the profile's facts were probed at before each verified run.

A runner takes no secret as a value. It lists each in [credentials](../reference/Node.credentials.md#sverify.Node.credentials), by the name the configuration looks it up by. Each run passes [run](../reference/Report.run.md#sverify.Report.run) a [Secret](../reference/io.Secret.md#sverify.io.Secret), which it reads when it connects ([credentials](../examples/how-to-credentials.md)). A name the configuration does not list is an environment variable, so `toysql-token` reads `TOYSQL_TOKEN`.

Write `src/sverify_toysql/runner.py`:

``` python
# src/sverify_toysql/runner.py
"""Toy SQL's runner: DuckDB's, which also requires a token."""

from collections.abc import Mapping
from dataclasses import replace
from typing import Any

from sverify_duckdb import PLUGIN as DUCKDB


def run_toysql(
    con: Any, plan_json: str, session: Any, *, credentials: Mapping[str, Any], **run: Any
) -> Any:
    """Runs a plan on Toy SQL's engine, over the tables of `con`.

    A runner reads its secrets when it connects. Toy SQL's engine is DuckDB in
    this process, so it only reads the token, which raises where none is
    configured, and runs the plan as DuckDB's runner does.
    """
    credentials["token"].value()
    return DUCKDB.runner.run(con, plan_json, session, **run)


#: DuckDB's runner, which also requires a token. It reports DuckDB's version, which the profile's
#: facts were probed at.
RUNNER = replace(
    DUCKDB.runner,
    run=run_toysql,
    # The secret `run_toysql` takes, by the name the configuration looks it
    # up by: `toysql-token`, by default the variable `TOYSQL_TOKEN`.
    credentials={"token": "toysql-token"},
)
```

An engine of your own builds a [`Runner`](../reference/), whose only required field is [run](../reference/Report.run.md#sverify.Report.run). To keep state, it subclasses [sverify.engines.Store](../reference/engines.Store.md#sverify.engines.Store) and implements [merge](../reference/engines.Store.md#sverify.engines.Store.merge); `sverify_duckdb.WeightedSQL` implements the operations that group rows, in DuckDB's SQL: `class MyStore(WeightedSQL, Store)`. The API reference lists each field and method with its default. Where only a connection tells the engine's version, as with a warehouse, set [run_version](../reference/engines.Runner.md#sverify.engines.Runner.run_version) to read it there: sverify refuses a verified run on an engine whose version it cannot read, since it checks the version against the profile's before the run. If the engine's profile states settings, [read_settings](../reference/engines.Runner.md#sverify.engines.Runner.read_settings) returns the value of each one in the session the next run uses, and opens that session if it must: sverify refuses a verified run that relies on a setting it got no value for. In `__init__.py`, import the runner and DuckDB's plugin, and replace `PLUGIN` with one that names the runner and the store:

``` python
# src/sverify_toysql/__init__.py
from sverify_duckdb import PLUGIN as DUCKDB

from sverify_toysql.runner import RUNNER

PLUGIN = EnginePlugin(
    engine="toysql",
    title="Toy SQL",
    sql=SQLFrontEnd("toysql", lift_toysql, assumes="Toy SQL 0.1.0"),
    runner=RUNNER,
    store=DUCKDB.store,
    built_for=BUILT_FOR,
)
```

Sverify runs a verified plan on an engine whose profile says how the proof reaches it, so the first run comes after the next step.


# Adding a profile

So far, sverify verifies Toy SQL plans under the portable semantics, the reference that no engine owns. A profile states what the engine itself computes, so that `verify(semantics="toysql")` checks a plan under the engine's own behaviour. A profile has a Lean side: a Lean package that proves the engine's run sound and prints the engine's [manifest](engine-profiles.md#an-engines-manifest), one JSON file with everything the checker needs to know about the engine. Your package ships that file, and sverify's own checker loads it. Steps that give Toy SQL a profile and a lowering of its own are coming ([\#4912](https://github.com/AlexanderNenninger/sverify/issues/4912)); until then, its profile is DuckDB's under another name.

Toy SQL's Lean side is [`ToyEngine.lean`](https://github.com/AlexanderNenninger/sverify/blob/main/docs/templates/engine/SubstraitCheckExamples/ToyEngine.lean). It names DuckDB's engine `toysql`, proves its run sound from DuckDB's proof and writes the checker's entry from that proof; [a profile's Lean side](engine-profiles.md#a-profiles-lean-side) walks through it and states every field of the entry. An engine of its own brings its own table, lowering and proof, starting from [`DummyEngine.lean`](https://github.com/AlexanderNenninger/sverify/blob/main/docs/templates/engine/SubstraitCheckExamples/DummyEngine.lean).

Build the package [`docs/templates/engine/outside/`](https://github.com/AlexanderNenninger/sverify/tree/main/docs/templates/engine/outside), as the [Outside engine workflow](https://github.com/AlexanderNenninger/sverify/blob/main/.github/workflows/outside-engine.yml) does, and write the manifest beside the module. `$SVERIFY` is a checkout of sverify's repository at the tag of the release you installed, such as `v0.13.2`:

``` bash
# skip: builds a Lean package, which takes minutes
mkdir outside && cd outside
cp $SVERIFY/docs/templates/engine/outside/{lakefile.lean,Main.lean} $SVERIFY/lean-toolchain .
cp $SVERIFY/docs/templates/engine/SubstraitCheckExamples/*.lean .
```

In `lakefile.lean`, replace [main](../reference/cli.main.md#sverify.cli.main) in the requirement by the same tag. A manifest that names a theorem holds for the sverify it was built against, and the checker of another release refuses it. Then build:

``` bash
# skip: builds a Lean package, which takes minutes
lake update && lake build
lake run manifest toysql > ../src/sverify_toysql/toysql.json
```

Print the manifest again for each release of sverify your package supports.

This build takes sverify's generated proofs as checked, which keeps it quick, and the checker then counts the manifest's proofs as tests. Build the manifest you release with them checked ([a profile's Lean side](engine-profiles.md#a-profiles-lean-side) shows the option). A proof of your own that rests on `sorry` fails either build.

Toy SQL's profile is DuckDB's under another name, with the manifest you printed. In `__init__.py`, import what the profile needs and replace `PLUGIN` once more:

``` python
# src/sverify_toysql/__init__.py
from dataclasses import replace
from pathlib import Path

#: Toy SQL's manifest, which `lake run manifest toysql` prints for one release of
#: sverify. Without the file, sverify refuses the engine and names the path.
MANIFEST = Path(__file__).with_name("toysql.json")

PLUGIN = EnginePlugin(
    engine="toysql",
    title="Toy SQL",
    sql=SQLFrontEnd("toysql", lift_toysql, assumes="Toy SQL 0.1.0"),
    runner=RUNNER,
    store=DUCKDB.store,
    built_for=BUILT_FOR,
    profile=replace(
        DUCKDB.profile,
        manifest=MANIFEST,
        translation="DuckDB's lowering and SQL writer: Toy SQL runs on DuckDB",
    ),
)
```

The manifest states the engine's versions, which functions it runs and which settings its facts hold under. From this step on, sverify refuses the engine where the file is missing. Restart Python, and list the settings:

``` python
from sverify.engines.plan import settings_of

print(settings_of("toysql")[0].name)
# default_null_order
```

Connect to the engine and run a verified query. Without a token, the run stops before it reaches the engine:

``` python
import pyarrow as pa
import sverify as sv
from sverify.errors import SecretError

query = "SELECT id, amount + 1 AS next FROM orders WHERE amount > 0"

con = sv.connect("toysql")
con.put("orders", pa.table({"id": [1, 2, 3], "amount": [5, 0, -2]}))
step = sv.sql(query, dialect="toysql", tables={"orders": con.table("orders")})
report = sv.verify(step, requires={"orders": ["amount < 1000"]})
try:
    report.run(con)
except SecretError as e:
    print(e)
# secret 'toysql-token': not found (it stands for 'env:TOYSQL_TOKEN')
```

Set the token, here in the environment, and run again:

``` python
import os

os.environ["TOYSQL_TOKEN"] = "a-token"
print(report.run(con).to_pylist())
# [{'id': 1, 'next': 6}]
```

In production, name the token's place in `[tool.sverify.secrets]` ([naming credentials](../examples/how-to-credentials.md#naming-credentials-in-the-configuration)).

Then verify under the engine's own semantics:

``` python
step = sv.sql(query, dialect="toysql", semantics="toysql", tables={"orders": con.table("orders")})
bound = {"orders": ["amount < 1000"]}  # without it, amount + 1 may overflow
report = sv.verify(step, requires=bound, semantics="toysql")
print(report.meaning.semantics, report.meaning.verdict)
# toysql proved
```

An engine with behaviour of its own needs a profile resting on that engine's facts, the evidence of what it computes ([what a fact is](https://github.com/AlexanderNenninger/sverify/blob/main/engines/README.md#what-a-fact-is)).


# Testing the plugin

Test each construct the lift reads, each refusal with its message, and a run with and without the token. Write `tests/test_toysql.py`. Its imports and two of its tests:

``` python
# tests/test_toysql.py
import duckdb
import ibis
import pyarrow as pa
import pytest
import sverify as sv
from sverify import engines
from sverify.errors import EngineVersionError, SecretError, UnsupportedError
from sverify_toysql.dialect import lift_toysql

SCHEMAS = {"orders": ibis.schema({"id": "int64", "amount": "int64"})}
QUERY = "SELECT id, amount + 1 AS next FROM orders WHERE amount > 0"


def test_toysql_refuses_what_it_does_not_read() -> None:
    with pytest.raises(UnsupportedError, match=r"Toy SQL does not read 'amount / 2'"):
        lift_toysql("SELECT amount / 2 AS half FROM orders", SCHEMAS, "portable")
    with pytest.raises(ValueError, match="not 'spark'"):
        lift_toysql(QUERY, SCHEMAS, "spark")


def test_a_run_reads_the_token(monkeypatch: pytest.MonkeyPatch) -> None:
    con = sv.connect("toysql")  # type: ignore[arg-type]
    con.put("orders", pa.table({"id": [1, 2, 3], "amount": [5, 0, -2]}))
    step = sv.sql(QUERY, dialect="toysql", tables={"orders": con.table("orders")})
    report = sv.verify(step, requires={"orders": ["amount < 1000"]})
    monkeypatch.delenv("TOYSQL_TOKEN", raising=False)
    with pytest.raises(SecretError, match="TOYSQL_TOKEN"):
        report.run(con)
    monkeypatch.setenv("TOYSQL_TOKEN", "a-token")
    assert report.run(con).to_pylist() == [{"id": 1, "next": 6}]
```

The [whole file](https://github.com/AlexanderNenninger/sverify/blob/main/docs/templates/engine/toysql/tests/test_toysql.py) also verifies a query under `semantics="toysql"`. Run the tests:

``` bash
# skip: runs the package's tests
pytest tests
```

``` text
collected 9 items

tests/test_toysql.py .........                                           [100%]

============================== 9 passed in 2.05s ===============================
```

Toy SQL uses DuckDB's store. If your plugin brings a store of its own, test it with [`sverify.testing.assert_store`](../reference/):

``` python
from sverify import engines
from sverify.testing import assert_store

store = engines.plugins()["toysql"].store
assert store is not None
assert_store(store)
```

It runs the operations that group, match and read rows on small tables with NaN, -0.0, NULL and nested values, and its error lists each operation that differs from sverify's model.

[assert_store](../reference/testing.assert_store.md#sverify.testing.assert_store) doesn't run [merge](../reference/engines.Store.md#sverify.engines.Store.merge), which adds each change to the state. [`sverify.testing.assert_refresh`](../reference/) does: it refreshes small pipelines on the engine through inserts, deletes, updates and a restart, and compares each with a full recompute. It takes the engine's name or a session of it, since [merge](../reference/engines.Store.md#sverify.engines.Store.merge) runs on the engine:

``` python
from sverify.testing import assert_refresh

assert_refresh("toysql")
```

Its error names each pipeline that differs and the change that it got wrong.


# Fixing common errors

- `sverify.sql: dialect must be 'duckdb', ..., not 'toysql'`: no installed plugin reads the dialect. Install the package, and check that its entry point is in the group `sverify.engines` and that [SQLFrontEnd](../reference/engines.SQLFrontEnd.md#sverify.engines.SQLFrontEnd)'s first argument is the name you pass.
- An [EnginePluginWarning](../reference/errors.EnginePluginWarning.md#sverify.errors.EnginePluginWarning) that the plugin is built for another plugin interface: its [built_for](../reference/engines.EnginePlugin.md#sverify.engines.EnginePlugin.built_for) lies outside the range this sverify takes. Install a sverify release that takes it, or build the package against this one.
- An [EnginePluginWarning](../reference/errors.EnginePluginWarning.md#sverify.errors.EnginePluginWarning) that the entry point did not load: the plugin raised on import. The warning names the error.
- An [EnginePluginWarning](../reference/errors.EnginePluginWarning.md#sverify.errors.EnginePluginWarning) that the record states a field as another type: the warning names the field and the type it takes. Correct the record.
- An [EnginePluginWarning](../reference/errors.EnginePluginWarning.md#sverify.errors.EnginePluginWarning) that two packages both register the engine: uninstall one of them. Until then, sverify refuses the engine's name.
- `sverify.sql: semantics must be 'portable', not 'toysql'; toysql's package brings no checker profile for it`: verify under `semantics="portable"`, or add a profile ([Adding a profile](#adding-a-profile)).
- `PluginConflictError: the manifest of the engine 'toysql' ... is refused`: the message ends with the reason. For `cannot read`, print the manifest into the package. For `header.model`, it was built against another release of sverify: print it with the one you installed ([Adding a profile](#adding-a-profile)).
- `Unknown dialect 'toysql'` from SQLGlot: the SQLGlot class is not imported. Import it in the module the entry point names.


# Next

You have an engine package that reads its own SQL, verifies it under the portable semantics and its own profile, and runs it once a token is set. From here:

- [a profile's Lean side](engine-profiles.md#a-profiles-lean-side) explains the Lean package a profile of your engine's own needs;
- the [API reference](../reference/)'s Plugin API section states every field of [EnginePlugin](../reference/engines.EnginePlugin.md#sverify.engines.EnginePlugin), [Profile](../reference/engines.Profile.md#sverify.engines.Profile), [Runner](../reference/engines.Runner.md#sverify.engines.Runner), [Store](../reference/engines.Store.md#sverify.engines.Store), [Setting](../reference/engines.Setting.md#sverify.engines.Setting) and [SQLFrontEnd](../reference/engines.SQLFrontEnd.md#sverify.engines.SQLFrontEnd);
- a [dialect](../reference/types.Reading.md#sverify.types.Reading.dialect) field writes verified plans as your dialect's SQL, with a subclass of [sverify.engines.Dialect](../reference/engines.Dialect.md#sverify.engines.Dialect) such as [DuckDB's writer](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/src/sverify_duckdb/dialect.py);
- `sverify check query.sql --dialect toysql` checks a `.sql` file in your dialect ([the command line](../examples/how-to-command-line.md)).

# Add a SQL dialect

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

A package of your own can teach sverify to read another SQL dialect. With the package installed, `sverify.sql(query, dialect="<name>")` and `sverify check query.sql --dialect <name>` read the dialect's SQL into a plan, and the checker verifies that plan. You build such a package here, for a toy dialect, with its tests.

You need a Python package that depends on sverify, and the rules of your dialect: what each construct you read computes on your engine. [Add an engine from outside](how-to-engine-from-outside.md) covers what every plugin shares, such as the entry point and the [PLUGIN_API](../reference/profiles.PLUGIN_API.md#sverify.profiles.PLUGIN_API) check.

The plugin interface gets one minor release of notice: a part that is to go or to change incompatibly is deprecated in one minor release and changed in the next, which bumps [PLUGIN_API](../reference/profiles.PLUGIN_API.md#sverify.profiles.PLUGIN_API). A new optional part needs neither ([stability](../semantics/stability.md#the-python-api)). Check [PLUGIN_API](../reference/profiles.PLUGIN_API.md#sverify.profiles.PLUGIN_API) when the plugin loads.

The examples run in order (`python/tests/test_readme.py`).


# Choosing what the plugin brings

A dialect plugin is a [ProfilePlugin](../reference/profiles.ProfilePlugin.md#sverify.profiles.ProfilePlugin) whose [sql](../reference/types.Needed.md#sverify.types.Needed.sql) field is a [SQLFrontEnd](../reference/profiles.SQLFrontEnd.md#sverify.profiles.SQLFrontEnd) ([`sverify/profiles.py`](https://github.com/AlexanderNenninger/sverify/blob/main/python/src/sverify/profiles.py) documents each field). The front-end has four fields:

- [read](../reference/odcs.read.md#sverify.odcs.read): the dialect's name. It is SQLGlot's `read=` name for the text and the name users pass as `dialect=` and `--dialect`;
- [lift](../reference/profiles.SQLFrontEnd.md#sverify.profiles.SQLFrontEnd.lift): the function that turns the text into a plan, described in [Writing the lift](#writing-the-lift);
- [assumes](../reference/types.Reading.md#sverify.types.Reading.assumes): the engine version and settings the reading assumes, which every report names after the front-end;
- [types](../reference/types.Counterexample.md#sverify.types.Counterexample.types): Ibis's type mapper of the dialect, which reads the type names of a schema file (`sverify check FILE.sql --schema`). `None` reads them as `sverify.verify(tables=)` does.

A front-end alone verifies under the portable profile, `semantics="portable"`. Verifying under the engine's own semantics also needs a [profile](../reference/profiles.ProfilePlugin.md#sverify.profiles.ProfilePlugin.profile), with a Lean package behind it ([Add a profile](how-to-engine-from-outside.md#add-a-profile)). Writing a verified plan back as the dialect's SQL needs a [dialect](../reference/types.Reading.md#sverify.types.Reading.dialect) ([Writing plans back as SQL](#writing-plans-back-as-sql)).

[`sverify-fabric`](https://github.com/AlexanderNenninger/sverify/blob/main/engines/fabric/README.md) is a front-end with no profile, writer or runtime. Its plugin is three lines of [`sverify_fabric/__init__.py`](https://github.com/AlexanderNenninger/sverify/blob/main/engines/fabric/src/sverify_fabric/__init__.py).


# Naming the dialect in SQLGlot

Sverify parses the text with SQLGlot before the lift sees it: to find the tables a query reads, and in `sverify check`, to split a file into statements. If SQLGlot has no dialect for yours, subclass the closest one, since [read](../reference/odcs.read.md#sverify.odcs.read) must name a dialect SQLGlot knows. Name the class after the dialect: SQLGlot registers `Toysql` as `toysql`.

The toy dialect of this guide, Toy SQL, has DuckDB's syntax, and its `/` of two integers truncates:

``` python
import sqlglot
from sqlglot.dialects.duckdb import DuckDB


class Toysql(DuckDB):
    """Toy SQL: DuckDB's syntax, with a `/` of integers that truncates."""


print(sqlglot.parse_one("SELECT id FROM orders", read="toysql").sql("toysql"))
# SELECT id FROM orders
```


# Writing the lift

`lift(query, schemas, semantics)` takes the query text, the Ibis schemas of the tables it reads (by table name) and the name of the semantics to read it under. It returns the lifted query, a [`sverify.profiles.Lifted`](https://github.com/AlexanderNenninger/sverify/blob/main/python/src/sverify/profiles.py). [plan](../reference/io.Stored.md#sverify.io.Stored.plan) and [schema](../reference/Node.schema.md#sverify.Node.schema) are required, and the other fields default to claiming nothing:

- [plan](../reference/io.Stored.md#sverify.io.Stored.plan): the Substrait plan, as protobuf JSON;
- [schema](../reference/Node.schema.md#sverify.Node.schema): the output's Ibis schema;
- [differences](../reference/profiles.Lifted.md#sverify.profiles.Lifted.differences): where the reading differs from DuckDB's, empty for none;
- [context](../reference/profiles.Lifted.md#sverify.profiles.Lifted.context): the types of the context columns the plan reads (`CURRENT_TIMESTAMP`, `CURRENT_DATE`), `None` for none;
- [partial_sums](../reference/profiles.Lifted.md#sverify.profiles.Lifted.partial_sums): the partial sums the plan states, which a report names, empty for none.

The in-tree front-ends build their lift on sverify's shared lift, `sverify.sql_lift.lift`, with a `Surface` that describes the dialect: [`sverify_duckdb.sql`](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/src/sverify_duckdb/sql.py) and [`sverify_fabric.sql`](https://github.com/AlexanderNenninger/sverify/blob/main/engines/fabric/src/sverify_fabric/sql.py) do. The shared lift is a toolkit outside the 1.x promise and can change in any minor release, so a package that uses it pins the minor release.

Toy SQL keeps to public names. It reads a short list of constructs, which mean in Toy SQL what they mean in DuckDB's SQL, and hands the text to DuckDB's front-end under the portable semantics. Every construct off the list is refused. `/` is one of them, since its meaning in Toy SQL differs from DuckDB's:

``` python
from collections.abc import Mapping
from typing import Any

import sqlglot.expressions as exp
from sverify import profiles
from sverify.errors import UnsupportedError
from sverify.profiles import Lifted

#: The constructs Toy SQL reads, by SQLGlot node: names, literals, logic,
#: comparisons and integer `+`, `-` and `*`, each as DuckDB computes it.
READS = (
    exp.Select, exp.From, exp.Where, exp.Table, exp.TableAlias, exp.Alias,
    exp.Identifier, exp.Column, exp.Star, exp.Paren, exp.Literal, exp.Null,
    exp.Boolean, exp.And, exp.Or, exp.Not, exp.Is, exp.EQ, exp.NEQ, exp.LT,
    exp.LTE, exp.GT, exp.GTE, exp.Add, exp.Sub, exp.Mul, exp.Neg,
)  # fmt: skip


def lift_toysql(query: str, schemas: Mapping[str, Any], semantics: str) -> Lifted:
    """Toy SQL `query` lifted to a plan over the Ibis schemas `schemas`."""
    if semantics != "portable":
        raise ValueError(f"Toy SQL reads semantics='portable' only, not {semantics!r}")
    tree = sqlglot.parse_one(query, read="toysql")
    for node in tree.walk():
        if not isinstance(node, READS):
            raise UnsupportedError(f"Toy SQL does not read {node.sql('toysql')!r} yet")
    duckdb_sql = profiles.plugins()["duckdb"].sql
    return duckdb_sql.lift(tree.sql("duckdb"), schemas, semantics)
```

Call the lift on its own first:

``` python
import ibis

schemas = {"orders": ibis.schema({"id": "int64", "amount": "int64"})}
lifted = lift_toysql("SELECT id, amount + 1 AS next FROM orders", schemas, "portable")
print(lifted.schema.names)
# ('id', 'next')
try:
    lift_toysql("SELECT amount / 2 AS half FROM orders", schemas, "portable")
except UnsupportedError as e:
    print(e)
# Toy SQL does not read 'amount / 2' yet
```


# Registering the plugin

Check the interface before anything else, as [Register the plugin](how-to-engine-from-outside.md#register-the-plugin) explains, and state the plugin. `BUILT_FOR` is the value of [sverify.profiles.PLUGIN_API](../reference/profiles.PLUGIN_API.md#sverify.profiles.PLUGIN_API) in the sverify release you build against:

``` python
# skip: BUILT_FOR is your package's own constant
from sverify.profiles import PLUGIN_API

if PLUGIN_API != BUILT_FOR:
    raise ImportError("sverify-toysql needs the sverify it was built for")
```

``` python
from sverify.profiles import ProfilePlugin, SQLFrontEnd

PLUGIN = ProfilePlugin(
    "toysql",
    title="Toy SQL",
    sql=SQLFrontEnd("toysql", lift_toysql, assumes="Toy SQL 1.0"),
)
```

Then register it in your package's `pyproject.toml`:

``` toml
# skip: a package's pyproject.toml, not a Python example
[project.entry-points."sverify.profiles"]
toysql = "sverify_toysql:PLUGIN"
```

Sverify reads the entry points once per process and finds the front-end by its [read](../reference/odcs.read.md#sverify.odcs.read) name.


# Reading SQL with the plugin

Install your package, editable or not (`pip install -e .`), and sverify finds the plugin by its entry point. Run the plugin's tests in that environment.

This page has no package to install, so its examples stand in for one: `installed()` adds the toy's entry point to the ones `sverify.profiles` reads and clears the cache of installed plugins. Your tests need none of it.

``` python
import contextlib
from importlib.metadata import entry_points

import pytest


class ToyEntryPoint:
    name, value = "toysql", "sverify_toysql:PLUGIN"

    def load(self):
        return PLUGIN


@contextlib.contextmanager
def installed():
    found = [*entry_points(group=profiles.GROUP), ToyEntryPoint()]
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(profiles, "entry_points", lambda group: found)
        profiles.plugins.cache_clear()
        try:
            yield
        finally:
            profiles.plugins.cache_clear()
```

With the plugin installed, `sverify.sql` reads Toy SQL, and [verify](../reference/verify.md#sverify.verify) checks the plan:

``` python
import sverify as sv

query = "SELECT id, amount FROM orders WHERE amount > 0 OR NOT (id <> 3)"
with installed():
    orders = ibis.table(schemas["orders"], name="orders")
    step = sv.sql(query, dialect="toysql", tables={"orders": orders})
    report = sv.verify(step, tables=schemas)
    print(report.verdict)
    # proved
```

The printed report names the package that read the SQL and what its reading assumes (`sql read by sverify-toysql 0.1.0 (toysql), reading Toy SQL 1.0`), since the front-end decides what the SQL means. A query outside the dialect fails with the lift's own error:

``` python
with installed():
    try:
        sv.sql("SELECT amount / 2 AS half FROM orders", dialect="toysql", tables={"orders": orders})
    except UnsupportedError as e:
        print(e)
    # Toy SQL does not read 'amount / 2' yet
```

The command line reads a `.sql` file in the dialect, with the schemas of its tables in the dialect's type names. Once the package is installed:

``` bash
# skip: needs the plugin installed as a package
sverify check query.sql --dialect toysql --schema schemas.json
```


# Meeting the front-end's contract

The front-end decides what the SQL means, so it is part of the [trusted base](trusted-base.md): the checker proves the plan it is given, and nothing checks the plan against the text. Sverify holds up its side:

- it finds the front-end by its [read](../reference/odcs.read.md#sverify.odcs.read) name, and refuses a dialect no installed plugin reads, naming those that are installed;
- it passes the lift only the schemas of the tables the query reads;
- it reads your dialect's text under your engine's semantics or [portable](../reference/types.Postcondition.md#sverify.types.Postcondition.portable) only, and refuses any other before the lift runs: `semantics="duckdb"` never reaches your lift. Of those two it accepts only one it can verify under, so `semantics="toysql"` fails too, saying that Toy SQL's package brings no profile;
- it names the front-end's package, version and [assumes](../reference/types.Reading.md#sverify.types.Reading.assumes) in every report;
- it keeps one record per engine: if two installed packages register `toysql`, it warns and refuses the name, and if your plugin fails to load, only `toysql` fails ([Register the plugin](how-to-engine-from-outside.md#register-the-plugin)).

Your lift keeps the rest:

- for every query it lifts, the plan's value under the portable semantics is what your engine computes for the text. Where the two differ, the lift translates the construct into one whose reference value is the engine's, or refuses it. [`sverify_fabric.sql`](https://github.com/AlexanderNenninger/sverify/blob/main/engines/fabric/src/sverify_fabric/sql.py) lists each construct it reads with the engine fact behind it;
- it refuses with [UnsupportedError](../reference/errors.UnsupportedError.md#sverify.errors.UnsupportedError), naming the construct and what to write instead;
- it reads the semantics sverify passes or refuses it with `ValueError`: a lift may refuse [portable](../reference/types.Postcondition.md#sverify.types.Postcondition.portable), or its own engine's. Toy SQL brings no profile, so it reads [portable](../reference/types.Postcondition.md#sverify.types.Postcondition.portable) only;
- [assumes](../reference/types.Reading.md#sverify.types.Reading.assumes) names every engine version and setting the reading depends on;
- [types](../reference/types.Counterexample.md#sverify.types.Counterexample.types) maps each type name to the Ibis type your engine gives it. `INT8` is a `BIGINT` in DuckDB and a `TINYINT` in Spark ([`SQLFrontEnd.types`](https://github.com/AlexanderNenninger/sverify/blob/main/python/src/sverify/profiles.py)).


# Writing plans back as SQL

[Node.to_sql](../reference/Node.to_sql.md#sverify.Node.to_sql) and [Report.to_sql](../reference/Report.to_sql.md#sverify.Report.to_sql) write a verified plan as SQL through the [dialect](../reference/types.Reading.md#sverify.types.Reading.dialect) of an installed plugin. Toy SQL brings none, so a verified Toy SQL query is written as another installed dialect's SQL:

``` python
with installed():
    try:
        report.to_sql("toysql")
    except ValueError as e:
        print(e)
    # unknown dialect 'toysql'; expected one of ('duckdb', 'snowflake', 'spark') or a Dialect
    print(report.to_sql("duckdb").startswith("SELECT"))
    # True
```

A writer is a subclass of [sverify.engines.Dialect](../reference/engines.Dialect.md#sverify.engines.Dialect), returned by the plugin's [dialect](../reference/types.Reading.md#sverify.types.Reading.dialect) field. Its SQL-writing methods can change in a minor release too ([stability](../semantics/stability.md#the-python-api)). Another dialect's writer is sound for your engine only if your engine computes that dialect's SQL as its own engine does. Toy SQL's `/` rules out DuckDB's writer. [`sverify_duckdb/dialect.py`](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/src/sverify_duckdb/dialect.py) is a complete writer.


# Testing the plugin

Test each construct the lift reads against your engine: run the query on the engine and through sverify, and compare the rows. Here DuckDB stands in for the Toy SQL engine:

``` python
import duckdb
import pyarrow as pa

rows = pa.table({"id": [1, 2, 3], "amount": [30, -5, None]})
with installed():
    con = sv.connect()
    con.create("orders", schemas["orders"], [(1, 30), (2, -5), (3, None)])
    verified = sorted(tuple(r.values()) for r in report.run(con).to_pylist())

engine = duckdb.connect()
engine.register("orders", rows)
print(verified == sorted(engine.sql(query).fetchall()))
# True
```

Write the other tests in the same way:

- every construct in the lift's list, with NULLs and the edge values of each type, through the engine and through sverify;
- every refusal, with its message: a construct outside the list, a semantics the lift does not read;
- the plugin's registration in a fresh process, with [sverify.profiles.plugins()](../reference/profiles.plugins.md#sverify.profiles.plugins) listing it;
- a `sverify check` of a `.sql` file and its schema file, in the dialect's type names.

[`engines/fabric/tests/`](https://github.com/AlexanderNenninger/sverify/blob/main/engines/fabric/tests/test_sql_lift_tsql.py) has a test of each kind for T-SQL.


# Fixing common errors

- `dialect must be 'duckdb', ..., not 'toysql'`: no installed plugin reads the dialect. Install the package, and check that its entry point is in the group `sverify.profiles` and that [read](../reference/odcs.read.md#sverify.odcs.read) is the name you pass.
- A [ProfilePluginWarning](../reference/errors.ProfilePluginWarning.md#sverify.errors.ProfilePluginWarning) that the entry point did not load: the plugin raised on import, often the [PLUGIN_API](../reference/profiles.PLUGIN_API.md#sverify.profiles.PLUGIN_API) check. Install sverify and your package from the same release.
- A [ProfilePluginWarning](../reference/errors.ProfilePluginWarning.md#sverify.errors.ProfilePluginWarning) that two packages register the engine: uninstall one of them. Until then, sverify refuses the name.
- `semantics must be 'duckdb' or 'portable' or 'spark', not 'toysql'`: your plugin brings no profile, so plans are verified under `semantics="portable"`.
- `Unknown dialect 'toysql'` from SQLGlot: the SQLGlot dialect class is not imported. Import it in the module the entry point names.


# Next

You have a plugin that reads Toy SQL and a test that compares its plans with the engine. To verify under your engine's own semantics, or to write and run plans on it, add a profile, a writer or a runtime to the same plugin ([Add an engine from outside](how-to-engine-from-outside.md)).

[`docs/templates/engine/toysql/`](https://github.com/AlexanderNenninger/sverify/tree/main/docs/templates/engine/toysql) is this plugin with a profile and a runtime, for an engine that runs on DuckDB ([An engine that runs on another engine](engine-profiles.md#an-engine-that-runs-on-another-engine)).

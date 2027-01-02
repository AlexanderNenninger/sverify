# Snowflake

`sverify-snowflake` writes a proved plan as Snowflake SQL, which you run in your account.

## When you need it

You need Snowflake's package to:

- write a proved plan as Snowflake SQL (`to_sql("snowflake")`), without a connection;
- check a query written in Snowflake SQL (`sv.sql(query, dialect="snowflake")`), also without one;
- verify under Snowflake's own semantics (`semantics="snowflake"`);
- check a dbt-snowflake project ([Check a Snowflake project](how-to-dbt.md#check-a-snowflake-project));
- try a plan on a Snowflake connection, over tables you upload.

Snowflake keeps no pipeline state for sverify, so `node.refresh(engine="snowflake")` is refused. Refresh the node on another engine, or schedule the written SQL yourself.

## Install

```bash
# skip: installs software on the reader's machine
pip install 'sverify[snowflake]'   # with the Snowflake connector
pip install sverify-snowflake      # writes and reads Snowflake SQL and verifies, without the connector
```

`sverify[snowflake]` installs `sverify-snowflake[run]`, which requires `snowflake-connector-python>=4.8,<5`. The package is released with sverify at the same version and registers its `EnginePlugin` in the entry-point group `sverify.engines`. `sverify[all]` leaves it out.

Snowflake upgrades an account by itself, so the profile covers a range of versions. A run on a version in the range that the profile wasn't checked on warns (`EngineVersionWarning`), and a run outside the range is refused. [The package's README](../engines/snowflake/README.md#snowflake-versions) has the range, and says how behaviour change bundles are handled.

## Write a plan as Snowflake SQL

Describe your table, verify the query, and write the SQL:

```python
import ibis
import sverify as sv
from ibis import _

orders = ibis.table({"ID": "int64", "AMOUNT": "int64"}, name="ORDERS")
report = sv.verify(orders.filter(_.AMOUNT > 10).select("ID", "AMOUNT"))
print(report.to_sql("snowflake"))
# SELECT s1."c0" AS "ID", s1."c1" AS "AMOUNT" FROM (SELECT s2."c0" AS "c0", s2."c1" AS "c1" FROM (SELECT "ID" AS "c0", "AMOUNT" AS "c1" FROM "ORDERS") AS s2 WHERE (10 < s2."c1")) AS s1
```

The SQL quotes every name as you wrote it. Snowflake stores a name created without quotes in upper case, so describe such a table in upper case, as above. `node.to_sql("snowflake")` writes a node's plan the same way.

Nothing checks the preconditions on the data that you run the SQL on. Where a proof rests on an assumption about the data, the SQL starts with a comment that names it ([Engines and SQL](how-to-engines-and-sql.md#engines-and-sql)).

The SQL assumes that:

- time columns are `TIMESTAMP_NTZ`;
- text columns have no collation;
- the session has the [settings](#settings) below.

## Run a plan on a connection

`report.run(con, "snowflake")` uploads the plan's tables from `con`, a sverify connection, as temporary tables of a Snowflake session. It runs the SQL there, returns the rows and drops the tables. This suits small tables and tests. For a table that is already in Snowflake, run the written SQL.

```python
# skip: needs a Snowflake account
report.run(con, "snowflake")  # the connector's connection: $SNOWFLAKE_CONNECTION_NAME, or its default
report.run(con, session)      # a snowflake.connector connection of your own
```

## What sverify proves on Snowflake

Sverify proves the contract from the plan, whichever engine runs it. Tests, and no theorem, check the SQL that it writes for Snowflake ([what a proved engine run covers](trusted-base.md#what-a-proved-engine-run-covers)).

The tests in this repository compare the SQL's results with the portable semantics on [fakesnow](https://github.com/tekumara/fakesnow), which emulates Snowflake on DuckDB. They check the SQL and say nothing about Snowflake's behaviour. The package's evidence is private, so the ledgers and the [realizability table](realizability.md) leave Snowflake out.

## Known engine differences

Where Snowflake computes something else than the portable semantics, the SQL makes up for it or stops:

- `/` rounds to six decimals, so integer division and remainder are written with `MOD`, and truncate.
- Integers are `NUMBER(38,0)`, and the SQL raises where a result leaves the 64-bit range.
- Casting a double to an integer truncates, and raises outside the 64-bit range.
- Timestamps are `TIMESTAMP_NTZ(6)`, in microseconds.
- Weeks and days of the week use the ISO functions, whatever the session's `WEEK_START`.
- Every sort key says where its NULLs go.

[Engine profiles](engine-profiles.md#snowflake) has more on the SQL.

## Settings

A run refuses a session whose parameters differ from these, and a connection that sverify opens gets them:

| Parameter | Value |
|---|---|
| `DATE_INPUT_FORMAT`, `TIMESTAMP_INPUT_FORMAT`, `TIME_INPUT_FORMAT` | `AUTO` |
| `QUOTED_IDENTIFIERS_IGNORE_CASE` | `FALSE` |
| `DEFAULT_NULL_ORDERING` | `LAST` |
| `TIMESTAMP_TYPE_MAPPING` | `TIMESTAMP_NTZ` |
| `WEEK_START`, `WEEK_OF_YEAR_POLICY` | `0` |
| `ROWS_PER_RESULTSET` | `0` |

Before you run the written SQL yourself, compare them with `SHOW PARAMETERS` in your session.

## Limits

- Refused on Snowflake: the square root, exponential, logarithm and trigonometric functions of doubles, `%` of doubles, and bit shifts.
- `string_agg` (`LISTAGG`) is refused, since Snowflake gives an empty string over no values where the portable semantics gives NULL.
- Snowflake has no interval type, so an interval can't be a result column.
- Snowflake tables have no row order. Under `rows="sequence"`, a `LIMIT` is refused, and so is a window over ties unless the report is `deterministic`.
- A run doesn't upload binary columns or timestamps in nanoseconds.
- Sverify reads part of Snowflake SQL ([what it reads](portable-semantics.md#what-the-sql-lift-reads)) and refuses the rest by name.

The SQL that sverify writes for Snowflake is in the 1.x promise, and reading Snowflake SQL isn't ([Stability in 1.x](stability.md#engines)). The other engines are [DuckDB](engine-duckdb.md), [Polars](engine-polars.md) and [Spark](engine-spark.md); [Engines and installs](engines.md) compares all of them.

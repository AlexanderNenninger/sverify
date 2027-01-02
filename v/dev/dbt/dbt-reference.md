# What sverify-dbt reads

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

Sverify-dbt reads a dbt project's compiled SQL, its data tests and its enforced contracts, and checks each model with [sverify](../index.md). [Checking a dbt project](how-to-dbt.md) walks through a check.


# Adapters

Sverify-dbt reads a project whose adapter has a SQL front-end in an installed sverify profile. The front-end is [sverify.engines.EnginePlugin.sql](../reference/engines.EnginePlugin.md#sverify.engines.EnginePlugin.sql), matched by the manifest's `adapter_type`. Sverify-dbt refuses any other adapter and names the ones it reads. Sverify ships three:

| Adapter | Read as | Verified under | Column types of a model |
|----|----|----|----|
| `duckdb` (dbt-duckdb) | DuckDB's SQL | DuckDB's profile (`semantics="duckdb"`) | DuckDB's, from a scratch database |
| `spark` (dbt-spark) | Spark's SQL, through the Spark lift | Spark's profile (`semantics="spark"`) | the lift's, as Spark names them |
| `snowflake` (dbt-snowflake) | Snowflake's SQL, through the Snowflake lift | Snowflake's profile (`semantics="snowflake"`) | the lift's, or the contract's ([Snowflake projects](#snowflake-projects)) |

A dbt-spark project needs Spark's front-end beside sverify-dbt (`pip install sverify-dbt sverify-spark`). Its lift runs without a JVM. The Spark lift reads the SQL as Spark 4.3 does, under the settings of [Spark's profile](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/README.md). It refuses a function that no Spark fact covers yet ([\#3499](https://github.com/AlexanderNenninger/sverify/issues/3499)).

A test is proved only from the verdict on its adapter's engine ([F375](https://github.com/AlexanderNenninger/sverify/blob/main/docs/ledger.md#f375)). Under DuckDB's profile sverify gives that verdict for each test. Under Spark's and Snowflake's, a test keeps the portable route's verdict where the engine's profile leaves no option of the model open (`Report.meaning`). Where it leaves one open, such as the order of a sum over doubles, a test is proved if that option reaches no column the test reads and doesn't decide which rows the model has ([\#6507](https://github.com/AlexanderNenninger/sverify/issues/6507)). The other tests are not proved, with the reason `profile_open` and the open options. If the engine raises an error at an open option, the model's build fails, and a note on the model says so.

On Spark and Snowflake, sverify-dbt checks a test's own SQL only within a subset. A test's own SQL is an `expression_is_true` expression, a [where](../reference/sql.Dialect.md#sverify.sql.Dialect.where) or a `check` constraint. The subset is columns, literals, comparisons, `AND`, `OR`, `NOT`, `IS`, `IN`, `BETWEEN`, `+`, `-`, `*` and `coalesce`. Those read alike in DuckDB's SQL, the language of sverify's conditions. The engine's SQL front-end reads each condition on a row too, and one it refuses isn't checked, such as a text compared with a number. dbt still runs any other.

A dbt-snowflake project needs `sverify-snowflake` beside sverify-dbt. No check connects to Snowflake ([Snowflake projects](#snowflake-projects)).

Sverify-dbt refuses the `databricks` adapter, because Databricks SQL's defaults differ from the settings Spark's profile reads. An engine plugin from outside adds an adapter by registering a SQL front-end whose dialect is the adapter's name ([\#2450](https://github.com/AlexanderNenninger/sverify/issues/2450), [Build an engine plugin](../design/build-an-engine-plugin.md)).


# DuckDB projects

Sverify-dbt reads the SQL under DuckDB's defaults for `default_null_order`, `default_order`, `integer_division`, `error_on_division_by_zero`, `ieee_floating_point_ops`, `default_collation` and `scalar_subquery_error_on_multiple_rows`. Where a hook names one of them, and doesn't just set it to the default, every model is refused. A model whose input declares a column with a collation, such as `varchar collate nocase`, is refused too.

Sverify-dbt doesn't connect to your database, and DuckDB's catalog lists such a column as `VARCHAR`. So it can't see a collation that the YAML leaves out, or a setting from `profiles.yml`, and its proofs assume there is none. To find such columns, run `SELECT sql FROM duckdb_tables() WHERE sql ILIKE '%collate%'` in the database.


# Snowflake projects

Install Snowflake's front-end, then [compile the project and check it](how-to-dbt.md#check-a-snowflake-project):

``` bash
# skip: installs software on the reader's machine
pip install sverify-dbt sverify-snowflake dbt-snowflake
```


## Column types

Snowflake's `target/catalog.json` lists every number as `NUMBER`, without precision and scale. Sverify-dbt doesn't take that for `NUMBER(38,0)`, since the column may hold `0.5`. For such a column the YAML's `data_type` counts, if it is a number with its precision and scale, or one of `int`, `integer`, `bigint`, `smallint`, `tinyint` and `byteint`:

``` yaml
sources:
  - name: raw
    tables:
      - name: orders
        columns:
          - name: id
            data_type: number(38,0)
          - name: amount
            data_type: number(12,2)
```

A model that uses a column without a full type is refused. The refusal names the column, and lists every column of the table that lacks one. A model may still select such a column in a CTE and leave it out of its result. Every other type but a timestamp's precision comes from the catalog, and a full type there wins over the YAML's.

This query prints the YAML of a table's numbers. Run it in the table's database, with your schema and table:

``` sql
SELECT '          - name: ' || LOWER(column_name) || CHR(10)
    || '            data_type: number(' || numeric_precision || ',' || numeric_scale || ')' AS yaml
FROM information_schema.columns
WHERE table_schema = 'PUBLIC' AND table_name = 'ORDERS' AND data_type = 'NUMBER'
ORDER BY ordinal_position
```

For a project with many sources, let `dbt docs generate` write the numbers' types in full instead. Put this file into the project's `macros` directory. It replaces the query by which dbt-snowflake reads the columns, for sources and models alike:

``` sql
{% macro snowflake__get_catalog(information_schema, schemas) %}
  {% set where = snowflake__get_catalog_schemas_where_clause_sql(schemas) %}
  {{ return(catalog_with_digits(information_schema, where)) }}
{% endmacro %}

{% macro snowflake__get_catalog_relations(information_schema, relations) %}
  {% set where = snowflake__get_catalog_relations_where_clause_sql(relations) %}
  {{ return(catalog_with_digits(information_schema, where)) }}
{% endmacro %}

{% macro catalog_with_digits(information_schema, where) %}
  {% set query %}
    with tables as (
      {{ snowflake__get_catalog_tables_sql(information_schema) }}
      {{ where }}
    ),
    columns as (
      select
        table_catalog as "table_database",
        table_schema as "table_schema",
        table_name as "table_name",
        column_name as "column_name",
        ordinal_position as "column_index",
        iff(
          data_type = 'NUMBER',
          'NUMBER(' || numeric_precision || ',' || numeric_scale || ')',
          data_type
        ) as "column_type",
        comment as "column_comment"
      from {{ information_schema }}.columns
      {{ where }}
    )
    {{ snowflake__get_catalog_results_sql() }}
  {% endset %}
  {{ return(run_query(query)) }}
{% endmacro %}
```

The macros it calls are dbt-snowflake 1.12's. It has not been run on a Snowflake account yet.

The catalog also leaves out the precision of a timestamp. `TIMESTAMP_NTZ` alone is read with nanoseconds, Snowflake's default, and few functions of such a column are read. If a source's column has no digits finer than a microsecond, say so with a `data_type` of `timestamp_ntz(6)` or a lower precision:

``` yaml
          - name: placed_at
            data_type: timestamp_ntz(6)
```

The proofs are wrong if the column does hold finer digits. Two times that Snowflake tells apart would then be one in the proof, so a test of a model that compares, joins or groups on the column may be reported as proved and still fail. The report names this assumption on each model that reads the column, and gives a test to add to it:

``` yaml
            data_tests:
              - dbt_utils.expression_is_true: {arguments: {expression: "= cast(placed_at as timestamp_ntz(6))"}}
```

With this test in place, a run of `dbt build` stops at such a value, and the report no longer names the assumption. If the catalog gives a finer precision than the YAML, a model that uses the column is refused.

Sverify-dbt trusts the types you write, as it trusts the catalog. Nothing else compares them with the table.


## Contracts

dbt-snowflake compares only the kind of a contract's type with the model's, such as number or text. Snowflake then converts the values to the declared types when dbt creates the table. Sverify-dbt reads a declared type as follows:

- The type the model's column has meets the contract. `number` alone is `NUMBER(38,0)` in a contract, since that is what the created table gets.
- Another kind of type is a contract issue, as it is for dbt.
- A number with other digits isn't compared yet, and a note says so. The same goes for text with a length, such as `varchar(50)` or `char`, which is `char(1)`, a timestamp with another precision, and a `COUNT`. The table may hold converted values, such as rounded ones. So the model's proved tests hold for its SELECT only: `dbt build` still runs them, and models downstream don't assume them. A type the front-end doesn't read, such as `VARIANT`, is treated alike.

To let `dbt build` skip a model's proved tests, declare the model's own types. Models downstream read a contracted table at its declared types. A contracted view has its SELECT's types.

A contract's column name is in upper case unless it has `quote: true`. A table with two columns whose names differ only in case is refused. So is a model that has a name, such as `id`, which one of its inputs has only in another case, such as a column `"id"` made with a quoted name. sverify takes a source's names from `target/catalog.json`, or from its YAML, where a column in lower or mixed case needs `quote: true`. A test of such a column needs `quote: true` too, or `quote_columns: true` where the test names several columns: without it, dbt's query asks for the upper-case name, and sverify leaves the test to dbt. The same holds the other way round: with `quote_columns: true`, a test of `[status]` asks for `"status"`, which a model with `STATUS` doesn't have.


## Parameters

The front-end reads the SQL under Snowflake's defaults for `DATE_INPUT_FORMAT`, `QUOTED_IDENTIFIERS_IGNORE_CASE`, `DEFAULT_NULL_ORDERING`, `TIMESTAMP_TYPE_MAPPING`, `WEEK_START` and `WEEK_OF_YEAR_POLICY`, and with no collation on the columns. Sverify-dbt can't see your account's parameters. To check them, run `SHOW PARAMETERS` in the session dbt uses. Where one of the project's hooks (`on-run-start`, `on-run-end`, `pre-hook` or `post-hook`) names one of these parameters or `DEFAULT_DDL_COLLATION`, and doesn't just set it to the default, every model is refused. Sverify-dbt reads a hook's text as written, so it misses a parameter that a macro sets.


## What is read

`+`, `-`, `*`, `/`, `SUM` and `AVG` of numbers and `TRIM` are read, and `%`, some window functions, other text functions and semi-structured data are refused by name so far ([\#3262](https://github.com/AlexanderNenninger/sverify/issues/3262)). `sverify-dbt check` lists each refused model with its reason.

`UPPER` and `LOWER` are read, but which character they give for each letter is not stated in sverify's profile of Snowflake yet. So a test is not proved, with the reason `profile_open`, where it reads a column that comes from one, or where a filter, a join or a `GROUP BY` uses one. `dbt build` runs those tests. The other tests of the model are checked as usual. The models that read it are checked as usual, from its tests. The same goes for `SUBSTR`: the profile leaves open what it gives at positions past 32 bits, and sverify doesn't yet rule that out where the positions are small constants.

A `SUM(…) OVER (…)` could have too many digits, so it needs two bounds on the table it reads: a `dbt_utils.accepted_range` with a `min_value` and a `max_value` on the column it adds up, and a `dbt_expectations.expect_table_row_count_to_be_between` with a `max_value`. Where the column's type has few digits, such as `number(12,2)`, the row count is enough. Without them, a test that reads the sum is not proved, and no test is where a filter or a join uses it. The reason is `profile_open` too. With them, an `accepted_range` of the sum can be proved, but its `not_null` isn't yet unless a filter drops the NULLs. `COUNT`, `MIN`, `MAX` and the ranking functions over a window don't have this limit.

A number has at most 38 digits, and a Snowflake integer column may hold all of them. So the tests of a model with `quantity + 1` are proved only where a bound rules out a 39th digit: a `dbt_utils.accepted_range` with a `min_value` and a `max_value` on `quantity`, or a column type of fewer digits. `/` and `AVG` have 6 more digits after the point than the number divided, so `quantity / 2` needs such a bound too.

A model may stamp its rows with `current_timestamp()`, `getdate()` or `localtimestamp`. The stamp is an output only: a test that compares it isn't checked, and a model that filters on it, casts it or sorts by it is refused. A model that groups its rows takes the stamp in a `SELECT` after the grouping. `current_date` is read as a date. `sysdate()` is refused.

A model may also pass on a column of type `TIMESTAMP_TZ`, `TIMESTAMP_LTZ`, `TIME`, `VARIANT`, `OBJECT`, `ARRAY` or `BINARY`, and test it with `IS NULL`. `COUNT` of it is read too, but not of a `VARIANT`, `OBJECT` or `ARRAY`. Its `not_null` test can be proved. A JSON null in a `VARIANT` isn't NULL to that test, in sverify as in Snowflake. A column of another type sverify doesn't read, such as `GEOGRAPHY`, may be in a source, but a model that selects it into its result is refused. So is a model that selects a number whose type is given without precision and scale.


# How a project becomes contracts

Each model is checked on its own, the way dbt builds it. Its compiled SQL is [sverify.verify](../reference/verify.md#sverify.verify)'s query over its [ref](../reference/io.Secret.md#sverify.io.Secret.ref)s and [source](../reference/io.Sink.md#sverify.io.Sink.source)s, under the engine's profile ([adapters](#adapters)). The column types of a [ref](../reference/io.Secret.md#sverify.io.Secret.ref) or [source](../reference/io.Sink.md#sverify.io.Sink.source) come from `target/catalog.json` when `dbt docs generate` wrote one. Without it they come from the `data_type`s in the YAML, a seed's `column_types` among them. A seed's columns are those of its CSV, so it needs a type for each of them. The project doesn't build a source's table, so every result assumes that a source has the types stated for it, and that its table doesn't change between its tests and the models that read it. A table that another job writes while `dbt build` runs is outside what a skip rests on. A source over a table the project builds itself is [another case](#materializations). Each version of a versioned model is an input of its own. A model's own types are the engine's types for its SQL. A date or timestamp a model reads is taken to lie in the portable profile's dates, 0001-01-01 to 9999-12-31 ([temporal](../semantics/portable-semantics.md#temporal)); dbt reads the inputs, so nothing checks it.

- The tests on what a model reads are its preconditions ([requires](../reference/ContractedTransform.md#sverify.ContractedTransform.requires)). `dbt build` runs them first and skips the models downstream of a failure, so they hold whenever the model runs. A test with severity `warn`, or with thresholds (`error_if`, `fail_calc`), lets the build go on, and counts only once it is proved.
- The model's own tests are its postconditions (`ensures`). A proved test holds on every run whose inputs pass their tests, as long as the engine computes as its profile states ([what is trusted](../design/trusted-base.md)).
- An enforced contract (`contract: {enforced: true}`) is checked before dbt's own check at build time. Its columns and types are compared with the model's result. Its constraints (`not_null`, [unique](../reference/unique.md#sverify.unique), `primary_key`, `check`) are postconditions.

A proved test rests on the theorems `contract_sound_profile` and `keys_sound_profile`, applied to the model's SQL as sverify reads it ([the proof map](https://github.com/AlexanderNenninger/sverify/blob/main/docs/proofs.md)). How sverify reads SQL, and DuckDB's match to its profile, rest on tests ([what is trusted](../design/trusted-base.md)).

Only tests, and the constraints of an enforced contract that sverify proves, carry from one model to the next. A key that sverify proves of a model's result, but that neither a test nor an enforced constraint states, is unknown to the models downstream. Add the test, and the key carries.

When the proof needs a precondition that no test states, such as a bound that rules out an overflow, the model's tests stay unproved. The report lists the test to add under [needs](../reference/Report.needs.md#sverify.Report.needs) (sverify's [Report.needs](../reference/Report.needs.md#sverify.Report.needs)), as YAML for the input's column. `sverify-dbt suggest` prints these tests as a properties file. A test for a versioned model or another package's relation is a comment that says where it would go, since pasted as written it could land on the wrong model.


# Tests sverify-dbt reads

| Test | Condition on each row |
|----|----|
| `not_null`, `dbt_expectations.expect_column_values_to_not_be_null` | `c IS NOT NULL` |
| `dbt_expectations.expect_column_values_to_be_null` | `c IS NULL` |
| `accepted_values` | `c IS NULL OR c IN (...)` |
| `dbt_expectations.expect_column_values_to_be_in_set` | `c IN (...)`, a NULL fails it |
| `dbt_expectations.expect_column_values_to_not_be_in_set` | `c IS NULL OR c NOT IN (...)` |
| `dbt_utils.accepted_range`, `dbt_expectations.expect_column_values_to_be_between` | `c IS NULL OR (c >= min AND c <= max)`, strict where the test says; a bound that is a column or expression reads `coalesce(..., TRUE)`, as dbt keeps the rows where no comparison is FALSE. A bound of `accepted_range` with an `AND`, `OR` or `NOT` outside parentheses stays with dbt, whose query negates only a part of it |
| `dbt_utils.not_accepted_values` | `c IS NULL OR c NOT IN (...)` |
| `dbt_utils.not_empty_string` | `c IS NULL OR trim(c) <> ''`; with `trim_whitespace: false`, `c IS NULL OR c <> ''` |
| `dbt_expectations.expect_column_values_to_match_regex[_list]` | `c IS NULL OR regexp_matches(c, re)`, joined by `match_on` (any: `OR`, all: `AND`) |
| `dbt_expectations.expect_column_values_to_match_like_pattern[_list]` | `c IS NULL OR c LIKE p`, joined the same way |
| `dbt_expectations.expect_column_values_to_not_match_regex[_list]`, `…_not_match_like_pattern[_list]` | `c IS NULL OR NOT (a AND b …)` for `match_on: any`, `NOT (a OR b …)` for `all`, where `a`, `b` are the regex or `LIKE` atoms |
| `dbt_expectations.expect_column_value_lengths_to_equal`, `…_to_be_between` | `c IS NULL OR length(c) …`, strict (`>`, `<`) where `strictly` is set; `coalesce(..., TRUE)` for a bound that is a column or expression |
| `dbt_expectations.expect_column_pair_values_A_to_be_greater_than_B`, `…_values_to_be_equal` | `coalesce(A > B, TRUE)`, `coalesce(A = B, TRUE)`; `>=` for the first where `or_equal` is set |
| `dbt_utils.expression_is_true` | `coalesce(expression, TRUE)`, on the rows that meet its [condition](../reference/io.Fact.md#sverify.io.Fact.condition) (dbt-utils before 1.0) |
| [unique](../reference/unique.md#sverify.unique), `dbt_expectations.expect_column_values_to_be_unique` | a key (`sv.unique`) |
| `dbt_utils.unique_combination_of_columns`, `dbt_expectations.expect_compound_columns_to_be_unique` | a key over the columns |
| `relationships` | a foreign key (`sv.references`), as a precondition only |
| `dbt_constraints.primary_key` | each column `IS NOT NULL`, and a key over the columns |
| `dbt_constraints.unique_key` | a key over the columns |
| `dbt_constraints.foreign_key` | a foreign key over the columns, as a precondition only |

A NULL passes each test, as in dbt, except `not_null`, `primary_key` and dbt-expectations' set test, which fail on it. `expect_column_values_to_be_null` fails on a non-NULL. A test's [where](../reference/sql.Dialect.md#sverify.sql.Dialect.where) config and dbt-expectations' `row_condition` limit the condition to the rows they keep. A test with an argument that sverify-dbt doesn't know, from a later version of a package say, is left to dbt, and the report names the argument.

dbt's [unique](../reference/unique.md#sverify.unique) lets NULLs repeat, while a key counts them as one value. A [unique](../reference/unique.md#sverify.unique) test is therefore a precondition only on a column that a `not_null` test covers too. dbt_constraints' `unique_key` groups its columns, so NULLs are one key there, as in a key. It needs no `not_null` test.

The [unique](../reference/unique.md#sverify.unique) test of a hash, such as a key from `dbt_utils.generate_surrogate_key`, isn't proved by a test of the columns it is computed from: two values can have the same hash. Its reason says so, and names those columns where the model has them all. A test of those columns may be proved, but it doesn't replace the key's own.


# Materializations

- A table or view is checked.
- An incremental model is checked as its full refresh, as `dbt compile --full-refresh` renders it. Sverify-dbt takes its `is_incremental()` block to only filter that query. A plain `dbt compile` after a `dbt run` renders the block, which reads `{ this }`. Sverify-dbt refuses that model and asks for `--full-refresh`. It also refuses a model that reads `{ this }` elsewhere, since its rows depend on those of the run before. A filter that does not read `{ this }` it cannot see, so always compile with `--full-refresh`.
- An incremental model's tests are never skippable (`--selectors`). An incremental run, whatever its strategy, can write rows the full refresh does not give: a [merge](../reference/engines.Store.md#sverify.engines.Store.merge) that updates some columns, a NULL in a `delete+insert` key, rows of an older model version ([\#3694](https://github.com/AlexanderNenninger/sverify/issues/3694)). Its proved tests are listed as proved of its SELECT, and `dbt build` still runs them.
- The tests of a model that reads an incremental model, directly or through other models, are never skippable ([\#6481](https://github.com/AlexanderNenninger/sverify/issues/6481)). An incremental run inserts into the table that is there, which keeps its old column types under `on_schema_change: ignore` (dbt's default) and `append_new_columns`. Sverify-dbt proves the reader's tests over the types of the incremental model's current SQL, or of its contract, so a proved test can fail on the older table. The tests are listed as proved of the reader's SELECT, with a note that names the incremental model, and `dbt build` still runs them. The same goes for the readers of a model whose materialization is overridden or is one sverify-dbt doesn't know: only the default [table](../reference/Node.table.md#sverify.Node.table) and [view](../reference/engines.parts.PartsState.md#sverify.engines.parts.PartsState.view) make the relation anew in each build.
- A model that reads a refused model is checked over the types the project states for the refused one: the types of its enforced contract if it's a [table](../reference/Node.table.md#sverify.Node.table), else those in `target/catalog.json`, else the YAML's `data_type`s if every column has one. Of the refused model's tests, only the ones whose failure stops `dbt build` are assumed ([\#6497](https://github.com/AlexanderNenninger/sverify/issues/6497)).
  - Over an enforced contract on a [table](../reference/Node.table.md#sverify.Node.table), the reader's proved tests are skippable, since dbt creates the table with the contract's types. This holds where the adapter is known to do so, on DuckDB and Snowflake.
  - Over the catalog or the YAML, the reader's tests, and those of every model after it, are listed as proved of its SELECT, and `dbt build` still runs them. The catalog describes the last build, and nothing checks the YAML. An enforced contract on a [table](../reference/Node.table.md#sverify.Node.table) in between ends this for the models after it.
  - A catalog that lacks a column of the refused model's YAML is too old, and isn't used.
  - If the project states no types, or the refused model is ephemeral, its readers are refused too.
- The tests of a model that reads a seed or a snapshot, directly or through other models, are never skippable either, with or without `target/catalog.json` ([\#6491](https://github.com/AlexanderNenninger/sverify/issues/6491)). A plain `dbt build` loads a seed into the table that is there, which keeps its old column types when `column_types` changes, and dbt never makes a snapshot's table anew. A catalog describes the table of an earlier build.
- On DuckDB, two settings of a seed bring the skips back for its readers: `full_refresh: true` in its config, and a type in `column_types` for each column of its CSV, by the CSV's exact names. dbt then makes the table anew in each build, and sverify-dbt reads the types from `column_types`, before the catalog's. A project or package that overrides dbt's `seed` materialization, or the macros that create a seed's table, gets no skips back this way. For a whole project, set `+full_refresh: true` under `seeds:` in `dbt_project.yml`. On Snowflake and Spark this doesn't bring them back yet, and nothing does for a snapshot but a contract on a model in between.
- The tests of a model that reads a source over a table the project builds itself, with a seed, a model or a snapshot, are never skippable either, nor are those of the models after it ([\#6511](https://github.com/AlexanderNenninger/sverify/issues/6511)). dbt's graph has no edge from the node that writes the table to the source, so dbt may test the source on the old table and build the new one afterwards. Read the table with [ref()](../reference/io.Secret.md#sverify.io.Secret.ref) instead. Sverify-dbt compares the names of the database, the schema and the table without their case, and takes one that is missing as equal, for the target the project was compiled for.
- The same holds for a source that reads a file, or that a dbt-duckdb plugin loads, where the project has a model that writes files ([\#6525](https://github.com/AlexanderNenninger/sverify/issues/6525)). On DuckDB that is an enabled model with the materialization `external`, or with one that dbt-duckdb doesn't have. Sverify-dbt doesn't compare the locations, so it marks the readers of every such source. Reading the model with [ref()](../reference/io.Secret.md#sverify.io.Secret.ref) instead ends this case; the tests of an `external` model's readers run in `dbt build` all the same.
- An enforced contract on a model materialized as [table](../reference/Node.table.md#sverify.Node.table) brings the skips back for the models that read it, on DuckDB and Snowflake: dbt creates the table with the contract's types or fails the build. The contract has to match the model, and the model's own tests still run. On Spark a contract doesn't bring them back.
- A model with a materialization other than table, view, incremental or ephemeral is checked as its SELECT. The materialization may change the table before dbt tests it, so its proved tests are listed as proved of its SELECT, and `dbt build` still runs them.
- A test isn't skippable where its proof assumes that a `SUM` fits its type or that a double stays finite, on any engine ([\#6342](https://github.com/AlexanderNenninger/sverify/issues/6342)). dbt doesn't check the assumption, and the engine may give a value instead of an error. A double past its range is an infinity on DuckDB and Spark. A proved test that reads neither the sum nor the double holds all the same and stays skippable, unless a filter, a join, a group key, a `DISTINCT` or a sort with a `LIMIT` reads it ([\#6353](https://github.com/AlexanderNenninger/sverify/issues/6353)). The other tests are listed as proved of its SELECT, with a note that names each assumption, and `dbt build` still runs them. A contract's constraint proved the same way is no precondition downstream, since dbt runs no test for it. Tests that rule it out make them skippable: an `accepted_range` on the columns the model reads, and for a `SUM` a cap on the rows too. An `AVG` of integers or decimals counts as a `SUM`. No test rules it out for `stddev_samp`, `var_samp` and `corr`, so a test that reads one always runs.
- A pre-hook or post-hook of any node keeps the proved tests of every model it may run before, and so does an enabled Python model. A test stays skippable only where each node with a hook, and each Python model, reads the test's model, directly or through other models: dbt starts such a node after that model's tests ([\#4036](https://github.com/AlexanderNenninger/sverify/issues/4036)). So one hook on the last model of a chain leaves the skips of the models before it, and a hook on every model leaves none. dbt runs a node's hooks right before and after it, after the tests of its inputs, and a hook may write to any relation, such as a table another model reads ([\#3801](https://github.com/AlexanderNenninger/sverify/issues/3801)). A Python model's code gets dbt's connection and may do the same, and sverify-dbt doesn't read it ([\#6525](https://github.com/AlexanderNenninger/sverify/issues/6525)). A model of a package counts too, and an enforced contract doesn't bring the skips back. The report lists each Python model, and each hook with its node, and the tests as proved of their SELECT. An `on-run-start` or `on-run-end` hook doesn't count: dbt runs it once, before the first node or after the last.
- Where a project or package overrides the [table](../reference/Node.table.md#sverify.Node.table) or `incremental` materialization, sverify-dbt doesn't rely on what the default one guarantees: a contract's `not_null` constraint is no guarantee, and a model whose contract lists the columns in another order than its SELECT is refused.
- Of what else may write to a relation during the build, sverify-dbt sees only the hooks and the Python models. It doesn't see a statement a model's Jinja runs (`run_query`), a materialization that writes to another relation, or another job that loads a source while the build runs. Nor does it see that a source is a view someone made by hand over a table or file the project writes. A row loaded after the source's tests reaches the models untested.
- A test proved of a SELECT only is a precondition downstream only where it blocks `dbt build` (severity error, no threshold).
- An ephemeral model is inlined, so its readers are read through it. It prints a note, and sverify-dbt leaves the tests on it to dbt, which runs them.
- A snapshot is an input only. dbt adds columns of its own to it (`dbt_scd_id`, `dbt_updated_at`, `dbt_valid_from` and `dbt_valid_to`, under the names its config gives), so a model that reads one needs `target/catalog.json` from `dbt snapshot` and `dbt docs generate`: the YAML never lists them, and sverify-dbt refuses the model without it ([\#4527](https://github.com/AlexanderNenninger/sverify/issues/4527)).
- A table with an enforced contract has the contract's column order, as dbt creates it, and the SELECT's order is only the query's. A contract's constraints hold of the relation downstream only where it is its SELECT (a table or view), or where the table's DDL enforces them (a table's `primary_key`, and a `not_null` stated on the column). dbt leaves a `not_null` stated on the model out of the DDL, and on Spark it builds a Parquet table with a NULL under each of them. On Snowflake, only the column's `not_null` is trusted. A view enforces none, and an incremental model's table may not have them ([\#4518](https://github.com/AlexanderNenninger/sverify/issues/4518), [\#4526](https://github.com/AlexanderNenninger/sverify/issues/4526)).
- A Python model is refused.


# Limits

- Generic data tests only. Singular tests and unit tests (`given`/`expect`) are listed as not checked. A singular test that reads several models is listed once, under the project.
- A generic test is read as the macro dbt runs for it: dbt's own, or dbt_utils', dbt_expectations' or dbt_constraints'. A test macro of the project or another package, or the project's `default__test_<name>` or `<adapter>__test_<name>`, leaves the test to dbt. A `dispatch:` setting in `dbt_project.yml` that puts another package first is not read ([\#3700](https://github.com/AlexanderNenninger/sverify/issues/3700)).
- A model is refused, with the reason named, where:
  - sverify cannot read its SQL, such as `WITH RECURSIVE`;
  - it reads a table that is no [ref](../reference/io.Secret.md#sverify.io.Secret.ref) or [source](../reference/io.Sink.md#sverify.io.Sink.source);
  - its inputs have no column types.

  The report lists the reasons it finds. To look for the next one, sverify-dbt reads the SQL again with a `NULL` in place of what it couldn't read. It leaves out a reason that only its own `NULL`s may cause, and it stops where it can't go on without them, at a refusal of a join, say. So there may be more.
- Sverify tracks a column's strings while they are few (up to 64). It learns them from constants, `IN` lists, `=` and `<>` filters, `CASE`, `COALESCE` and `UNION ALL`, and proves `accepted_values` from them. Sverify does not track what is inside a string (`LIKE`, regexes, lengths). Those tests are proved where the same test holds upstream and the column passes through ([the contracts guide](../examples/how-to-contracts.md)).
- Sverify reads no regex flags, so a regex test with `flags` is not checked.


# Replay of dbt's own suites

`python -m sverify_dbt.replay` builds these projects with dbt on DuckDB:

- the integration projects of dbt-utils 1.4.1 and dbt-expectations 0.10.10;
- the projects of the pytest classes in dbt-tests-adapter 1.20.0;
- the projects of dbt-core v1.12.6's functional tests with tests or contracts (constraints, contracts, data tests, incremental schema tests, primary keys, schema tests, sources).

It checks them with sverify-dbt. It records every test, and every constraint of an enforced contract, beside dbt's own result in [`dbt/replay/`](https://github.com/AlexanderNenninger/sverify/tree/main/dbt/replay) ([\#859](https://github.com/AlexanderNenninger/sverify/issues/859)). No test that sverify-dbt proves fails in dbt's run.

| Source                   | Proved | Not proved | Not checked | Refused | Inputs |
|--------------------------|--------|------------|-------------|---------|--------|
| dbt-utils 1.4.1          | 1      | 8          | 52          | 15      | 37     |
| dbt-expectations 0.10.10 | 0      | 18         | 24          | 115     | 0      |
| dbt-tests-adapter 1.20.0 | 41     | 11         | 99          | 9       | 13     |
| dbt-core v1.12.6         | 44     | 26         | 32          | 30      | 34     |

These projects test macros more than they model data. Most of their tests compare two relations or match patterns with flags, which sverify-dbt leaves to dbt by design. Most of dbt-expectations' models cast to float32 or use `random()`. The Lean model does not cover float32 ([\#417](https://github.com/AlexanderNenninger/sverify/issues/417)). Every refusal and test not checked names its issue or the reason it is by design ([`constructs.json`](https://github.com/AlexanderNenninger/sverify/blob/main/dbt/replay/constructs.json)). dbt-core's refusals are mostly tables its suite creates outside dbt, which no [ref()](../reference/io.Secret.md#sverify.io.Secret.ref) or [source()](../reference/io.Sink.md#sverify.io.Sink.source) names.

Each ledger lists under `unextracted` what the replay leaves out: classes whose fixtures need a running warehouse, abstract bases, and projects dbt itself refuses, with dbt's error. Most of those dbt-core projects are invalid on purpose. CI's `dbt` job replays the suites. The job fails if a test that sverify-dbt proves fails in dbt's own run.


# Next

[Checking a dbt project](how-to-dbt.md) runs a check and skips the proved tests. [The measurements](dbt-measurements.md) give the tests proved and the test queries skipped on public projects.

# Checking a dbt project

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

Sverify-dbt proves a dbt project's data tests and model contracts before the models run. It also lists the tests `dbt build` may skip. Follow these steps if you have a DuckDB project (dbt-duckdb), a Spark project (dbt-spark) or a Snowflake project (dbt-snowflake) and want to see which of its tests hold on every run. You need a compiled project, a Python 3.12 environment and a few minutes. The examples use DuckDB. You check a Spark project the same way ([adapters](dbt-reference.md#adapters)), and a Snowflake project once its YAML has the scale of each number ([check a Snowflake project](#check-a-snowflake-project)).

Sverify-dbt is a prototype, as sverify is. Its proofs and code still need a human audit before anyone relies on their results.


# Install

Sverify-dbt is published with sverify at the same version. Its import fails if the two versions differ ([`sverify_dbt/__init__.py`](https://github.com/AlexanderNenninger/sverify/blob/main/dbt/src/sverify_dbt/__init__.py)).

``` bash
# skip: installs software on the reader's machine
pip install sverify-dbt dbt-duckdb
```


# Check a project

Compile the project, then check it. The catalog gives sverify-dbt each column's type. With `--full-refresh`, the compiled SQL of an incremental model reads its inputs in place of `{ this }`:

``` bash
# skip: needs a dbt project
dbt docs generate
dbt compile --full-refresh
sverify-dbt check .
```

If `target/catalog.json` is missing, sverify-dbt takes types from each column's `data_type` in the YAML. It refuses a model whose inputs have no type. It also refuses an incremental model whose compiled SQL reads its own table, `{ this }`, as a compile after the model has run renders it without `--full-refresh`. An incremental model that does not read `{ this }` is checked as its full refresh, with a note ([materializations](dbt-reference.md#materializations)). Compile with `--full-refresh` whenever the project has run.

The sample project [`examples/shop`](https://github.com/AlexanderNenninger/sverify/blob/main/dbt/examples/shop/README.md) covers each outcome. Its check prints, for five of its models:

``` text
stg_orders (models/staging/stg_orders.sql)
  proved before the model runs (dbt build may skip them):
    not_null(order_id)
    unique(order_id)
    not_null(customer_id)
    accepted_values(status)
    dbt_utils.accepted_range(amount)

customer_revenue_by_category (models/marts/customer_revenue_by_category.sql)
  not proved (dbt build still runs them):
    dbt_utils.accepted_range(books): it holds in sverify's portable semantics, and DuckDB sets nan_creation, float_overflow differently, which the proof does not cover yet, and may compute other values at sum_order
  contract: columns and types match
    primary_key(customer_id): proved
  note: two runs may give different results: rows may tie where the query picks among them, or DuckDB picks a value the semantics leaves open. A test that depends on it is not proved

orders_with_city (models/marts/orders_with_city.sql)
  proved before the model runs (dbt build may skip them):
    not_null(order_id)
    unique(order_id)

org_depth (models/marts/org_depth.sql)
  refused: sverify cannot check it: WITH RECURSIVE is not supported yet (#320)

subscription_arr (models/marts/subscription_arr.sql)
  proved before the model runs (dbt build may skip them):
    dbt_utils.accepted_range(arr)
```

A test compares each model's block with a real run ([`test_check.py`](https://github.com/AlexanderNenninger/sverify/blob/main/dbt/tests/test_check.py)). Read the output model by model:

- `stg_orders`: five tests are proved. `dbt build` may skip them.
- `customer_revenue_by_category`: the `books` range is not proved, because DuckDB leaves the order of a sum of doubles open. `dbt build` still runs it. The contract matches, and its `primary_key` is proved, since the key reads no sum.
- `org_depth`: the model is refused, and the message names the construct.


# Check a Snowflake project

Sverify reads only a small part of Snowflake SQL so far, so expect many refused models at first. A refused model does no harm: dbt runs its tests as before.

1.  Install sverify's packages beside dbt-snowflake, in the environment dbt runs in. You need Python 3.12 or later, on macOS or Linux:

    ``` bash
    # skip: installs software on the reader's machine
    pip install sverify-dbt sverify-snowflake dbt-snowflake
    ```

2.  Write the precision and scale of the sources' numbers in the YAML, such as `data_type: number(12,2)`. Snowflake's catalog leaves them out, and a model that uses such a column is refused. [A query](dbt-reference.md#column-types) prints the YAML of a table's numbers for you to paste. For a timestamp without digits finer than a microsecond, write `data_type: timestamp_ntz(6)`. The proofs are wrong if the column does hold finer digits, so add [the test that checks it](dbt-reference.md#column-types).

3.  Let dbt write its files, then check them:

    ``` bash
    # skip: needs a dbt project
    dbt docs generate
    dbt compile --full-refresh
    sverify-dbt check .
    ```

The two `dbt` commands connect to Snowflake with your dbt profile, as they always do. `sverify-dbt check` doesn't: it reads the project's files, `target/manifest.json` and `target/catalog.json` among them, and works on your machine. It needs no Snowflake login, sends nothing anywhere and uses no warehouse. It writes a file only with `--selectors`.

To start small, check one model and the models above it with `sverify-dbt check . --select stg_orders`.


## What is refused today

A model is refused if its SQL uses one of these. A model that reads a refused one is checked over the column types that `target/catalog.json` or the refused model's YAML states, and refused only if they state none. `dbt build` keeps running its proved tests, unless the refused model has an enforced contract and is a table ([details](dbt-reference.md#materializations)). The report names the first construct that stopped each model:

- `%`, `FLOOR` and other number functions but `ABS`, `ROUND`, `GREATEST` and `LEAST`, `DIV0NULL`, `/` of a number with more than 6 digits after the point, `ROUND` of a `FLOAT` or to more places than the number has, arithmetic on a `FLOAT`, and a product of more than 12 digits after the point;
- `SUM` and `AVG` of a `FLOAT`, `AVG` over a window, `COUNT_IF`, `LISTAGG`, `ARRAY_AGG`, and `MIN` or `MAX` of text;
- window functions such as `NTILE`, `AVG` and `RATIO_TO_REPORT` over a window, and `LAG` and `LEAD` with a number as the default, such as `LAG(amount, 1, 0)`. `ROW_NUMBER`, `RANK`, `DENSE_RANK`, `FIRST_VALUE`, `LAST_VALUE`, `COUNT`, `SUM`, `MIN` and `MAX` are read, with `ROWS` frames, but no `RANGE` frame, no `IGNORE NULLS`, and no `SUM` of a column of more than 19 digits, such as an `INTEGER`. A test that depends on a `SUM` over a window is proved only where [a range and a row count](dbt-reference.md#what-is-read) bound the sum;
- text functions such as `INITCAP`, `REPLACE`, `LEFT`, `SPLIT_PART` and the `REGEXP` ones, `ILIKE`, and `LIKE` with an `ESCAPE` or a pattern from a column. `||`, `CONCAT`, `TRIM`, `LENGTH`, `CONTAINS`, `STARTSWITH`, `ENDSWITH`, `MD5`, `SHA2` and other `LIKE`s are read. So are `UPPER`, `LOWER` and `SUBSTR`, but [no test that depends on them is proved](dbt-reference.md#what-is-read);
- date functions such as `LAST_DAY`, `WEEKOFYEAR` and `YEAROFWEEK`, `TO_DATE` of a text column or with a format, `DATEDIFF` in another unit than days, `DATEADD` other than of a constant number of days to a `DATE`, and `SYSDATE()`. `DATE_TRUNC` of a `DATE` is read to a month or a week only, and of a timestamp from a second to a year, but not to a week. `YEAR`, `MONTH`, `DAY`, `DAYOFYEAR` and `DAYOFWEEKISO` are read, and `DAYOFWEEK`, `WEEK` and `WEEKISO` of a `DATE`. So are `DATE_PART` and `EXTRACT` of these parts. `CURRENT_DATE` is read, and so is `CURRENT_TIMESTAMP` as a load stamp: an output column that the model doesn't filter on, cast or sort by, in a `SELECT` without `GROUP BY` or `DISTINCT` ([details](dbt-reference.md#what-is-read));
- a function or a cast to `DATE` of a `TIMESTAMP_NTZ` or `TIMESTAMP` column without a precision, which has nanoseconds. Such a column may be passed on, compared with another one, grouped by, counted, or be the argument of `MIN` and `MAX`. A `DATE` column doesn't have this limit. A column that a source's YAML gives as `timestamp_ntz(6)` doesn't either;
- casts of a text column to a number, date or timestamp, `TRY_CAST`, and a cast of a column to `VARCHAR(20)` or another length;
- `FLATTEN`, a path into a `VARIANT` such as `payload:id`, and functions, casts and comparisons of a `VARIANT`, `OBJECT`, `ARRAY`, `BINARY`, `TIME`, `TIMESTAMP_TZ` or `TIMESTAMP_LTZ` column. A model may pass such a column on and test it with `IS NULL`;
- `DECODE` and `NVL2`;
- `PIVOT`, `TABLESAMPLE`, recursive CTEs, `ASOF JOIN` and user-defined functions.

[The SQL sverify reads](../semantics/portable-semantics.md#what-the-sql-lift-reads) lists what is read of Snowflake SQL: joins, CTEs, `GROUP BY`, `QUALIFY`, `ROW_NUMBER`, `RANK`, `LAG`, `LEAD`, `COUNT` and `SUM` over a window, `DATEADD` and `DATEDIFF` of days, `DATE_TRUNC`, `YEAR`, `MONTH`, `/`, `AVG`, `ROUND`, `CASE`, `COALESCE`, casts between numbers and more. [\#3262](https://github.com/AlexanderNenninger/sverify/issues/3262) tracks the rest.


## Why a test can stay unproved

- **A `FLOAT` that is compared.** The tests of a model stay unproved if it compares a `FLOAT` column: in `GROUP BY`, `DISTINCT`, `UNION`, a join or a filter. Snowflake's profile leaves `zero_sign` open there. A `FLOAT` column that the model doesn't use, or that it selects without comparing it, changes nothing.
- **A sum or product that may have too many digits.** The tests of a model with `quantity + 1` are proved only where a bound on `quantity` rules out a result of more than 38 digits ([how to state one](dbt-reference.md#what-is-read)).
- **A division whose divisor may be 0.** Snowflake raises there. The tests of a model with `amount / quantity` or `DIV0(amount, quantity)` are proved only where a bound on `quantity` rules out 0, such as a `dbt_utils.accepted_range` with `min_value: 1`. `amount / 100`, `amount / NULLIF(quantity, 0)` and `CASE WHEN quantity = 0 THEN … ELSE amount / quantity END` need none.
- **A missing test on the input.** The proof of a `not_null` or [unique](../reference/unique.md#sverify.unique) test often needs the same test on the source's column. `sverify-dbt suggest .` prints the tests to add.
- **A key made by `MD5`.** Two texts can have the same hash, so the [unique](../reference/unique.md#sverify.unique) test of a surrogate key, such as `dbt_utils.generate_surrogate_key` makes, always runs. Its `not_null` test can be proved, and so can the tests of the other columns. A `dbt_utils.unique_combination_of_columns` test of the columns the key is made from can be proved too, where the model selects them. It doesn't replace the key's own test.
- **An ephemeral model.** Its tests are left to dbt.


# Skip the proved tests

Run the check with `--selectors`, then exclude the selector from `dbt build`. `--selectors` adds a selector named `sverify_proved` to the project's `selectors.yml` and keeps the selectors already there:

``` bash
# skip: needs a dbt project
sverify-dbt check . --selectors
dbt build --exclude selector:sverify_proved
```

A test that `dbt build` may skip holds on every run whose inputs pass their tests, as long as the project's engine (DuckDB here) computes as its profile states ([what is trusted](../design/trusted-base.md)). Under Spark's profile a test the portable route proves can stay unproved where Spark's profile leaves an option open that the test depends on, with the reason `profile_open` ([adapters](dbt-reference.md#adapters)).

Some proofs assume something of the data: that a `SUM` fits its type, or that an aggregate of doubles stays finite. On Spark that goes for arithmetic on doubles too. sverify checks that when it runs a query itself, but dbt doesn't. DuckDB returns a wider integer for an integer `SUM` there and an infinity for a double, and the build goes on. The selector therefore leaves out the tests whose proof relies on it, and `dbt build` still runs them. Those are the tests that read the sum or the double and, where a filter, a join, a key or a sort with a `LIMIT` reads it, every test on the rows. The report lists these tests as proved of the model's SELECT, with a note that names the assumption. An `accepted_range` test on the columns the model reads can rule it out, for a `SUM` together with a cap on the rows, and the tests become skippable. On jaffle_shop, every proved test is skipped once ranges are declared ([measurements](dbt-measurements.md#jaffle_shop-with-source-assumptions), [materializations](dbt-reference.md#materializations)).

The selector holds for the SQL it was checked against, and only in a build that tests the inputs first. Write it in the same job as the build, right before it:

- Check the compile of the same target and vars that `dbt build` uses. `dbt build` compiles again, and `var()`, `env_var()`, `target` and introspecting macros can give other SQL.
- Build the upstream models and their tests too. In a partial build, select them with `+`: `dbt build --select +orders --exclude selector:sverify_proved`. Without them, a model may run on inputs that fail their tests.
- Don't commit the `sverify_proved` selector. One written for an earlier compile can name tests that no longer hold.
- Make sure that nothing but the build itself changes a relation's rows while it runs, such as a job loading a source. Sverify-dbt sees pre-hooks, post-hooks and Python models, but not every other writer ([materializations](dbt-reference.md#materializations)). Read a table the project builds itself with [ref()](../reference/io.Secret.md#sverify.io.Secret.ref), not as a source.

[The measurements](dbt-measurements.md) give the saving on two public projects: [jaffle_shop](dbt-measurements.md#jaffle_shop-with-source-assumptions) and Cal-ITP's warehouse.


# Add the tests that let it prove more

Run `sverify-dbt suggest` to print the tests that would let sverify prove more. It prints them as a dbt properties file, each with its reason as a comment. To write it to a file, use the shell: `sverify-dbt suggest . > suggested.yml`. Merge the YAML into the project by hand. Tighten any bound where your data allows ([what sverify proves of the shop project](https://github.com/AlexanderNenninger/sverify/blob/main/dbt/examples/shop/PROOF-STATUS.md) shows one).

``` bash
# skip: needs a dbt project
sverify-dbt suggest .
```


# Set the options of `check`

Sverify-dbt reads `target/manifest.json` from the project's directory (`.` by default).

| Option | What it does |
|----|----|
| `--select MODEL ...` | Reports on these models; their upstream models are checked too. Not with `--selectors`, which needs the whole project |
| `--format text\|json\|github\|sarif\|junit` | How to print the result (default [text](../reference/types.Needed.md#sverify.types.Needed.text)): `json` is the document of [`sverify check --format json`](https://github.com/AlexanderNenninger/sverify/blob/main/python/src/sverify/schemas/cli.schema.json), with each model as an item; [github](../reference/cli.github.md#sverify.cli.github) is one annotation per finding on the model's file, [sarif](../reference/cli.sarif.md#sverify.cli.sarif) a code-scanning log, [junit](../reference/cli.junit.md#sverify.cli.junit) a suite per model |
| `--selectors [FILE]` | Adds the selector `sverify_proved` to `FILE` (default `selectors.yml`, relative to the project) |
| `--counterexamples N` | Small inputs to try per unproved test (default 200; 0 skips the search) |
| `--timeout SECONDS` | Seconds for the whole project check (default `$SVERIFY_TIMEOUT`, else no limit) |
| `--memory-limit SIZE` | DuckDB's memory limit, such as `2GB` (default `$SVERIFY_MEMORY_LIMIT`) |
| `--fail-on` | When to exit 1: [contract](../reference/io.Sink.md#sverify.io.Sink.contract) (the default), [unproved](../reference/Report.unproved.md#sverify.Report.unproved), [refused](../reference/types.Route.md#sverify.types.Route.refused) or `never`; see below |
| `--target-path` | The target directory, if not `target` |

`suggest` takes `--select` and `--target-path`.


## Exit codes

`check` uses the exit codes of `sverify check` ([`sverify.cli.ExitCode`](https://github.com/AlexanderNenninger/sverify/blob/main/python/src/sverify/cli/_common.py)). They run from the best to the worst:

| Code | Meaning |
|----|----|
| 0 | Nothing failed the `--fail-on` level |
| 1 | Something is not proved at that level |
| 2 | Usage: no manifest, an unknown model, an adapter no installed profile reads |
| 3 | A model is refused under `--fail-on refused`, or the check is unsupported |
| 5 | Past `--timeout` or `--memory-limit` |
| 8 | An error, such as a missing checker or an I/O failure, with its message on stderr |

`--fail-on` sets what exits 1:

- [contract](../reference/io.Sink.md#sverify.io.Sink.contract): a contract that does not match, an enforced constraint not proved, or a refused model whose enforced contract sverify could not check;
- [unproved](../reference/Report.unproved.md#sverify.Report.unproved): all of that, any test not proved, any test not checked on a model that is not refused, and any project-level test that was never checked;
- [refused](../reference/types.Route.md#sverify.types.Route.refused): all of that, and exit 3 for a refused model, when nothing exits 1 first;
- `never`: always 0.

With `--format json`, `exit` is what `--fail-on` decided and [status](../reference/Node.status.md#sverify.Node.status) is what was proved. After an exit 0, [status](../reference/Node.status.md#sverify.Node.status) is [proved](../reference/types.Postcondition.md#sverify.types.Postcondition.proved) only if every test and constraint is, and `ok` if the project has none. It's `not_proved` if one isn't, and `unsupported` if the only thing missing is a model that sverify can't read.

Each refused model has its reasons under `blockers`; [refused](../reference/types.Route.md#sverify.types.Route.refused) is the first. If a model is refused because of another one, `cause` is the unique id of the model where that starts. Fix the causes that the most models share first.


# Map the verdicts to dbt tests

Sverify-dbt checks each model on its own, the way dbt builds it, under DuckDB's profile ([how a project becomes contracts](dbt-reference.md#how-a-project-becomes-contracts)).

| In dbt | In sverify | Verdicts |
|----|----|----|
| A test on what a model reads (a [ref](../reference/io.Secret.md#sverify.io.Secret.ref) or a [source](../reference/io.Sink.md#sverify.io.Sink.source)) | A precondition, [requires](../reference/ContractedTransform.md#sverify.ContractedTransform.requires) | Not reported: `dbt build` runs it first and skips the models downstream of a failure |
| A test on the model | A postcondition, `ensures` | [proved](../reference/types.Postcondition.md#sverify.types.Postcondition.proved), `not_proved` or `not_checked` |
| An enforced contract's columns and types | Compared with the model's result | `columns and types match`, or each mismatch |
| An enforced contract's constraints (`not_null`, [unique](../reference/unique.md#sverify.unique), `primary_key`, `check`) | Postconditions | [proved](../reference/types.Postcondition.md#sverify.types.Postcondition.proved), `not_proved` or `not_checked` |

The verdicts of a test ([`result.py`](https://github.com/AlexanderNenninger/sverify/blob/main/dbt/src/sverify_dbt/result.py)):

- [proved](../reference/types.Postcondition.md#sverify.types.Postcondition.proved): the test holds on every run whose inputs pass their tests, and `dbt build` may skip it. Where the proof assumes something that dbt doesn't check, or the table dbt builds may hold rows the SELECT does not give, the report lists the test as proved of its SELECT, and `dbt build` still runs it: beside a `SUM`, an `AVG` or a statistic such as `stddev_samp` that no test bounds, on an incremental model, on a model with another materialization than table, view or ephemeral, and on a model that a pre-hook, a post-hook or a Python model of the project may run before ([materializations](dbt-reference.md#materializations)).
- `not_proved`: it may fail, or sverify lacks a precondition. The report gives the reason, a counterexample where the search finds one, and the tests on the inputs under which it would hold. `dbt build` still runs it.
- `not_checked`: sverify-dbt leaves the test to dbt. Examples are a singular test, a unit test, a test of the model as a whole, or a regex test with flags.
- Refused: sverify-dbt does not read the model at all, and names the construct that stops it. Examples are `WITH RECURSIVE`, a Python model, or a table that is no [ref](../reference/io.Secret.md#sverify.io.Secret.ref) or [source](../reference/io.Sink.md#sverify.io.Sink.source). Its tests are not checked.

A test with severity `warn`, or with thresholds (`error_if`, `fail_calc`), lets the build go on, so it counts as a precondition only once it is proved. [The tests it reads](dbt-reference.md#tests-sverify-dbt-reads) lists the dbt, dbt_utils, dbt_expectations and dbt_constraints tests sverify-dbt reads and the condition each states.


# Run the check in CI

Give the [check action](https://github.com/AlexanderNenninger/sverify/blob/main/distribution/github-action/README.md) the project's directory as its target. The action uploads the SARIF and lists the tests `dbt build` may skip in the job summary. [`examples/jaffle_shop_ci`](https://github.com/AlexanderNenninger/sverify/blob/main/dbt/examples/jaffle_shop_ci/README.md) runs it on jaffle_shop.


# Check from Python

``` python
# skip: needs a compiled dbt project at path/to/project
import sverify_dbt

result = sverify_dbt.check("path/to/project")
print(result)
result["stg_orders"].by_status("proved")
result.write_selectors("path/to/project/selectors.yml")
```

The public names are in `sverify_dbt.__all__` ([`__init__.py`](https://github.com/AlexanderNenninger/sverify/blob/main/dbt/src/sverify_dbt/__init__.py)).

The agent skill `sverify-patterns`, in `sverify/skills/`, has the SQL form of common patterns, each with the contract it proves. The patterns are deduplicating, sessionizing, reconciling, funnels, slowly changing dimensions, running balances and gap filling. Each SQL form runs through `sv.sql` as a dbt model's body does.


# Limits

- Generic data tests only. Singular tests and unit tests (`given`/`expect`) are listed as not checked.
- A model is refused where sverify cannot read its SQL (`WITH RECURSIVE`), where it reads a table that is no [ref](../reference/io.Secret.md#sverify.io.Secret.ref) or [source](../reference/io.Sink.md#sverify.io.Sink.source), where its inputs have no column types, and for Python models.
- Sverify tracks the strings of a column while they are few (up to 64). Tests on what is inside a string (`LIKE`, regexes, lengths) are proved where the same test holds upstream and the column passes through ([the contracts guide](../examples/how-to-contracts.md)). A regex test with `flags` is not checked.
- A table or view is checked. An incremental model is checked as its full refresh, and its tests are never skippable. Nor are the tests of a model that reads one, or a seed or a snapshot, directly or through other models, since the stored table may have older column types. On DuckDB, `full_refresh: true` and a type for each column bring the skips back for a seed. Nor are the tests whose proof assumes something that dbt doesn't check ([skip the proved tests](#skip-the-proved-tests)). The same goes for the tests of a model that a pre-hook, a post-hook or a Python model of the project may run before: any but one on a model that reads it. An ephemeral model is inlined, and a snapshot is an input only ([materializations](dbt-reference.md#materializations)).
- Only tests carry from one model to the next. A key that sverify proves of a model's result, but that no test states, is unknown downstream.
- A model whose proof needs a precondition no test states, such as a bound that rules out an overflow, stays unproved. The report names the test to add.
- Sverify-dbt reads the `snowflake` adapter with sverify-snowflake installed ([what is refused](#what-is-refused-today)). It reads the `duckdb` and `spark` adapters too, each at the version its facts probe ([DuckDB's facts](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/README.md), [Spark's facts](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/README.md)). Spark's lift reads fewer functions than DuckDB's ([\#3499](https://github.com/AlexanderNenninger/sverify/issues/3499)). On Spark, a test's own SQL is checked within a small subset ([adapters](dbt-reference.md#adapters)). An engine plugin adds other adapters ([\#2450](https://github.com/AlexanderNenninger/sverify/issues/2450)).

The replay of dbt-utils, dbt-expectations, dbt-tests-adapter and dbt-core's functional tests records every outcome beside dbt's own result. No test that sverify-dbt proves fails in dbt's run ([the replay](dbt-reference.md#replay-of-dbts-own-suites)).


# Next

[The tour's eighth notebook](https://github.com/AlexanderNenninger/sverify/blob/main/docs/notebooks/08_dbt.py) walks through a counterexample and its fix in a small dbt project. [Checking without running](../examples/how-to-command-line.md) covers `sverify check`, whose formats and exit codes `sverify-dbt check` shares.

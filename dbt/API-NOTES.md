# Notes on sverify's API, from building sverify-dbt

Sverify-dbt uses only what `sverify` exports, as an outside user would:

- `sv.verify` on a SQL string with `tables=`, `requires=`, `ensures=`,
  `semantics=` and `on_inferred="error"`, then the `Report`;
- `sverify.errors`: `UnsupportedError` with its `construct`, `issue` and
  `hint`, `ConditionError` and `MemoryLimitError`;
- `sverify.cli`: `ExitCode`, `budget`, and the `github`, `junit` and `sarif`
  formats (#3387);
- `sverify.engines`: `plugins` and `EnginePlugin`, to read SQL in the
  adapter's dialect (#2450).

Each numbered note says what happened, what sverify-dbt did about it, and a
proposed change. The numbered notes date from `main` at the 0.5.0 release
(b87a8963); the tables and the sections after the notes track `main`. The VS
Code extension keeps its own notes in `vscode/UX-NOTES.md`.

The repros run in `dbt/` with `uv run python`, after `import ibis, sverify as sv,
sverify.engines`; they show the behaviour before substrait-lean#685.

## Public API gaps

Gaps in what sverify exports, with the signature sverify-dbt wanted. The
first group is closed in [substrait-lean#685](https://github.com/AlexanderNenninger/sverify/pull/685) (issue [substrait-lean#177](https://github.com/AlexanderNenninger/sverify/issues/177)), each a small
documented addition with tests (substrait-lean's `python/tests/test_report_data.py` and
`test_sql_lift_core.py`) and sverify-dbt now uses it. The second group is
larger, for an issue each.

Closed in substrait-lean#685:

| Note | Addition |
|---|---|
| 1 | `sverify.errors.Unsupported(ValueError)`, the base of every refusal (the lift's, the producer's, the SQL writer's, the Polars translator's); `sverify.engines.Unsupported` was the same class until 1.0 removed that name (#881) |
| 4 | `CheckedCondition.reason -> Literal["observation", "not_a_key", "ties", "always_false", "may_be_false", "may_be_null", "not_proved_kind", "unknown"] \| None` |
| 5 | `Report.needs -> list[Needed]`, `Needed(table, column, op, value, sql, label, code, issue)`, `code` being the Python for `requires` (`_.qty != 0`) for an editor's quick fix (`sverify.report.Needed`) |
| 13 | `verify(tables={"t": {"id": "BIGINT", "s": "VARCHAR NOT NULL"}})`: DuckDB's type names beside Ibis's (`sverify.contracts.input_schema`) |
| 16 | The SQL lift reads `x IS [NOT] TRUE` and `x IS [NOT] FALSE` |
| 19 | `CheckedCondition.condition`: the condition as given in `ensures` |
| 22 | The checker's pipes close when it stops |

Closed since:

| Note | Issue | Addition |
|---|---|---|
| 11 | [substrait-lean#704](https://github.com/AlexanderNenninger/sverify/issues/704) | `Report.output` types a column `nullable=False` where the checker proves it never NULL, and `Report.facts: dict[str, ColumnFacts]` holds `nullable`, `lower` and `upper` as data, with the old text as `str()` (ruling 184; no value set yet) |
| 17 | [substrait-lean#708](https://github.com/AlexanderNenninger/sverify/issues/708) | A finite value set per string column in the range analysis, up to 64 strings |
| — | [substrait-lean#3196](https://github.com/AlexanderNenninger/sverify/issues/3196) | `sverify.threshold(cond, passes=, fails=, none_failing=, empty=)`: whether a test with `error_if` or `warn_if` passes when no row fails it, and so is proved by its strict condition (`mapping.test_conditions`) |
| — | [substrait-lean#3197](https://github.com/AlexanderNenninger/sverify/issues/3197) | `sverify.DATASET_KINDS`: the kinds of check on a model as a whole, each with its refusal and reason code (`mapping_tables.TABLE_LEVEL`, `TestResult.reason`) |
| — | [substrait-lean#3681](https://github.com/AlexanderNenninger/sverify/issues/3681) | `UnsupportedError.reads_clock`: whether the refused construct reads the clock, so a constant for the run's time can replace it; sverify-dbt then gives `run_started_at` as the hint (`check._refusal`) |

Landed after substrait-lean#685, from the checklist [substrait-lean#692](https://github.com/AlexanderNenninger/sverify/issues/692):

| Note | Issue | Release | Added |
|---|---|---|---|
| 2 | [substrait-lean#699](https://github.com/AlexanderNenninger/sverify/issues/699) | 0.9.0 | `class ConditionError(Unsupported)` with `.condition` and `.reason`, raised before the proof; or `CheckedCondition.status == "unreadable"` and the rest proved |
| 3 | [substrait-lean#700](https://github.com/AlexanderNenninger/sverify/issues/700) | 0.9.0 | `Unsupported.construct: str \| None` (`"function md5"`, `"WITH RECURSIVE"`) and `Unsupported.sql: str \| None`, set at each refusal site of the lift and the producer |
| 6 | [substrait-lean#701](https://github.com/AlexanderNenninger/sverify/issues/701) | 0.9.0 | `CheckedCondition.needs: tuple[str, ...]`, the needed preconditions its proof used, and `proved` False when it is not empty; needs the checker to report which conditions used which inferred bound |
| 7, 8 | [substrait-lean#687](https://github.com/AlexanderNenninger/sverify/issues/687), [substrait-lean#702](https://github.com/AlexanderNenninger/sverify/issues/702) | 0.5.0 | `Issue.shown` from the user's SQL only; no domain error under `semantics="duckdb"` where DuckDB completes the operation |
| 14 | [substrait-lean#706](https://github.com/AlexanderNenninger/sverify/issues/706) | 0.9.0 | `tables` keys qualified as DuckDB resolves names (`"shop.main.orders"`) |
| 18 | [substrait-lean#441](https://github.com/AlexanderNenninger/sverify/issues/441) | 0.9.0 | Exact signs through double products, quotients and sums of non-negatives (Lean's float bounds) |
| 21 | [substrait-lean#710](https://github.com/AlexanderNenninger/sverify/issues/710) | 0.9.0 | `Report.engine_version`, and a warning from `run` when the installed engine is another |
| — | [substrait-lean#688](https://github.com/AlexanderNenninger/sverify/issues/688) | 0.5.0 | `CheckedCondition.suggested` as `Needed`-like records too: sverify-dbt writes a dbt test from each (`mapping.needed_test`) |

Still open:

| Note | Issue | Wanted |
|---|---|---|
| 9, 10 | [substrait-lean#703](https://github.com/AlexanderNenninger/sverify/issues/703) | No assumed `SUM` under `semantics="duckdb"` where DuckDB widens the type, and `Report.output` with DuckDB's types |
| 12 | [substrait-lean#705](https://github.com/AlexanderNenninger/sverify/issues/705) | `Report.ensured -> dict[str, list[Condition]]` (keys, NOT NULL, bounds of the result), in the form `requires` takes, to chain `verify` calls |
| 15 | [substrait-lean#707](https://github.com/AlexanderNenninger/sverify/issues/707) | `sv.unique(*cols, nulls="distinct")`, a key that lets NULLs repeat (needs a key kind in Lean's `Rel.keys`) |
| 20 | [substrait-lean#709](https://github.com/AlexanderNenninger/sverify/issues/709) | `sverify.sql_schema(query, tables, semantics="portable") -> ibis.Schema`, the lift's output schema without a proof (a new top-level name) |

### Names taken from outside the public API

`test_public_api.py` records them in `PRIVATE`; the check also reads the Python of the check action
(`distribution/github-action/action.yml`).

| Name | Used by | Wanted |
|---|---|---|
| `sverify.cli._formats.merge_sarif` | the check action, to merge the SARIF logs of its targets into one run | A public `sverify.cli.merge_sarif`, or `sverify check` taking dbt projects (#4530, Q77) |
| `Condition._violating` (a method) | `dbt/tests/test_dbt_constraints.py`, to count the rows that break a key or a foreign key | A public check of rows against a condition (#4530, Q78); a test only, so no name is recorded in `PRIVATE` |

## Errors

### 1. `sverify.engines.Unsupported` is not what `verify` raises

`sv.verify` raises `sverify.plan_json.Unsupported` for SQL the lift cannot
read. The public `sverify.engines.Unsupported` is `sverify.sql.Unsupported`,
another class, so `except sverify.engines.Unsupported` lets every refusal
through.

```python
t = ibis.schema({"x": "int64"})
try:
    sv.verify("with recursive c as (select 1 as x) select * from c", tables={"t": t})
except sverify.engines.Unsupported:
    print("caught")  # never: sverify.plan_json.Unsupported escapes
```

Sverify-dbt catches `ValueError`, the base of both
([check.py](src/sverify_dbt/check.py), `_verify`).

Proposed: one `Unsupported`, exported from `sverify.errors`, that every
refusal raises (the lift, the producer, the checker), with the others as
aliases of it.

Closed in substrait-lean#685: `sverify.errors.Unsupported`, now `UnsupportedError`; 1.0 removed `sverify.engines.Unsupported` (#881). Sverify-dbt still catches `ValueError`, since a bad condition raises one too (note 2).

### 2. A bad condition and an unreadable query raise the same error

A condition on a column the result does not have (`ensures=["zz > 1"]`)
raises `Unsupported("cannot resolve the SQL's names: Column 'zz' could not
be resolved")`, as an unreadable query does, and a condition sverify cannot
read (`IS NOT FALSE`) refuses the whole call. A caller with twenty
conditions cannot tell which one failed, or whether the query did.

Sverify-dbt checks test columns against the result's columns first, then, on
an error, verifies the query with no conditions, then each condition on its
own, to find those that fail: up to one checker call per condition
(`_verify`).

Proposed: `verify` reads every condition before it proves anything, and
raises `ConditionError` (a subclass of `ValueError`) with the condition and
the reason (done in #699); or it reports an unreadable condition in the report
(`CheckedCondition.status = "unreadable"`) and proves the rest.

### 3. Refusals name the construct only as truncated SQL

`dbt_utils.generate_surrogate_key` compiles to `md5(...)`, which the SQL
lift refuses with `MD5(CAST(order_items.order_id AS TEXT) || '-' ||
COALESCE... is not supported yet`. The function is the first word of a
70-character prefix of the expression; a tool that wants to say "md5 is not
supported" has to parse the message.

Sverify-dbt rephrases the message with a regex (`_refusal`).

Proposed: `Unsupported` has structured fields: `construct`
(`"function md5"`, `"WITH RECURSIVE"`), `sql` (the fragment) and, where
there is one, an issue link. `str(e)` stays as it is.

## Reports and their wording

### 4. `CheckedCondition.why` is worded for a Python user

An unproved key says "the preconditions do not make it a key: add
sv.unique('order_id') on the input it comes from to requires". A dbt user
writes tests, and has no `requires` or `sv.unique`. The reason exists only
as this sentence and as `value` (`"not shown to be a key"`,
`"TRUE, FALSE or NULL"`).

Sverify-dbt rewrites the reason from `value`, matching its strings
(`_why`), which breaks when the wording changes.

Proposed: `CheckedCondition.reason`, an enum (`not_a_key`, `may_be_false`,
`may_be_null`, `ties`, `observation`, `needs_precondition`), with `why` the
current text built from it, so that a frontend phrases it in its own terms.

Closed in substrait-lean#685: `CheckedCondition.reason`; sverify-dbt words each reason from it (`_WHY`).

### 5. `Report.needed` (now `Report.needs`) gives Ibis code; the SQL and the column are hidden

With `on_inferred="error"`, `report.needed` is `{"subscriptions":
["(_.mrr < 7 * 10**17)"]}`: Ibis code, which a SQL or dbt user cannot
paste. The SQL is in `report.inferred`, as an `Inferred`, a `str` subclass
sverify does not export, whose `text` attribute matches the label. The
column, the operator and the bound are in neither. `needs_lines()` writes
advice for the Python API ("declare it in requires", "`subscriptions.filter(...)`
first", "on_inferred='warn' or 'silent' assumes it").

Sverify-dbt pairs `needed` with `inferred` through `Inferred.text` and writes a
`dbt_utils.accepted_range` from the column, comparison and bound of each
([mapping.py](src/sverify_dbt/mapping.py), `needed_test`).

Proposed: `Report.needed` (or a new `Report.needs`) as a list of
`Needed(table, column, op, bound, sql, label, issue)`, with `issue` the
`Issue` it rules out (today `inferred_from[label]`).

Closed in substrait-lean#685: `Report.needs`; sverify-dbt writes the dbt test from its column, `op` and `value` (`mapping.dbt_test`).

### 6. A condition proved with a needed precondition reads as proved

Under `on_inferred="error"`, `Report.verdict` is `unproved` when `needed` is not
empty, but each `CheckedCondition.proved` stays True for a condition whose
proof used the inferred bound. A tool that reads the conditions one by one
reports them as proved.

Sverify-dbt marks every test unproved when `report.needed` is not empty
(`_read`), which also marks the tests that did not need the bound.

Proposed: `CheckedCondition.needs`, the needed preconditions its proof used
(empty when none), and `proved` False when it is not empty under
`on_inferred="error"`.

### 7. `Issue.shown` shows the plan's internals

A query `select o.customer_id, sum(i.qty * i.price) ...` reports

```
may fail: domain error: IF ((qty = 0) AND ((price = infd) OR (price = -infd))) THEN NaNd ELSE ...
hint: `sum(qty)` is inside an AND or OR (`&`, `|`), and DuckDB and Polars evaluate both operands ...
```

`infd`, `NaNd` and the `IF` come from the plan, and `Issue.expr` has `$6`.
The query has no AND or OR; the hint follows `under_and_or=True` on the
`SUM`, which the guard sverify adds for NaN sets.

Proposed: `Issue.shown` written from the user's SQL (the `qty * price` of
the first issue), the guard's internal expression left out, and
`under_and_or` set only for an AND or OR of the user's.

### 8. Under `semantics="duckdb"`, double arithmetic "may fail"

```python
t = ibis.schema({"r": "float64", "p": "float64"})
sv.verify("select r * p as y from t", tables={"t": t}, semantics="duckdb").errors
# [Issue(kind='domain error', shown='r * p', ...)]
```

DuckDB gives NaN for `0 * inf` and `inf` for `1.0 / 0.0`, without an error,
and `semantics="duckdb"` is documented as "NaN and ±inf included". Either
the issue is a false positive under this profile, or the docs should say
which operations still raise. To confirm.

Sverify-dbt lists these as "may fail at run time".

Proposed: under `semantics="duckdb"`, no domain error for an operation
DuckDB completes; or a field on `Issue` that says under which profile it
raises.

### 9. `Report.assumed` assumes a job that dbt does not run

`select x, sum(y) as s from t group by x` assumes "SUM of sum(y) fits 64
bits in every group (inferred; checked on the data while the job runs,
which raises if it does not)". Under dbt, DuckDB runs the SQL itself, and
DuckDB's `SUM` of a `BIGINT` is a `HUGEINT`, so it cannot overflow 64 bits
(see 10).

Sverify-dbt prints the assumption as it is.

Proposed: under `semantics="duckdb"`, a `SUM` follows DuckDB's widening and
assumes nothing; elsewhere, `Issue` says who checks the assumption (the
sverify job, or the engine).

## Schemas and types

### 10. `Report.output` has the plan's types, not DuckDB's

Under `semantics="duckdb"`, `report.output` for `sum(cents)`, with `cents`
an `INTEGER`, is `Int64`; DuckDB gives `HUGEINT`. A dbt contract that
declares `bigint` passes against `report.output` and fails at `dbt build`
(`tests/test_check.py`, `test_contract_mismatch_and_inputs_without_types`).

Sverify-dbt asks DuckDB for the result's types (`DESCRIBE` of the
compiled SQL over empty tables) and checks contracts against those, noting
where sverify's type differs (`_contract`).

Proposed: under `semantics="duckdb"`, `Report.output` has DuckDB's types (or
a `Report.engine_output`), and `sverify` documents where its plan's type
and the engine's differ.

### 11. Proved NOT NULL columns are nullable in `Report.output`

Every column of `report.output` is `nullable=True`, `count(*)` included,
though `report.facts["c"]` is "an integer ≥ 1". The proved facts are
strings only.

Sverify-dbt proves `c IS NOT NULL` as a condition instead of reading it.

Closed by [substrait-lean#704](https://github.com/AlexanderNenninger/sverify/issues/704)
(ruling 184): `Report.output` types a column `nullable=False` where the
checker proves it never NULL, and `report.facts["c"]` is a `ColumnFacts`
(`nullable`, `lower`, `upper`), whose `str()` is the text above. A string's
value set is not part of it yet. Sverify-dbt can read
`report.facts[c].nullable` in place of its added `c IS NOT NULL`.

### 12. Facts proved of one model do not reach the next

`verify` checks one query. What it proves of the result beyond the
`ensures` (a key, a bound, NOT NULL) is in `facts` as text, so a caller
cannot pass it on as `requires` to the query that reads the result.
Sverify's own answer is fusion (`Node.pipe`), which sverify-dbt cannot use:
dbt builds and tests each model on its own, and an upstream test that
`dbt build` runs (a precondition downstream) has no place in the middle of a
fused pipeline.

Sverify-dbt passes on only tests: a key that sverify proves of a model but
that no test states is unknown downstream (see the README).

Proposed: `Report.ensured`, the conditions the checker proves of the result
(keys, NOT NULL, bounds, value sets), in the form `requires` takes, so a
caller can chain `verify` calls; or `requires` in the middle of a fused
pipeline, for a node whose output is checked at run time.

### 13. `tables=` takes Ibis types, and `verify` reads DuckDB's SQL

`ibis.schema({"a": "bigint"})` fails (`integer`, `hugeint` and `text`
too), so a SQL user who knows the table as DuckDB declares it has to
translate each type to Ibis's names.

Sverify-dbt creates each input as an empty DuckDB table and reads its
schema through Ibis's DuckDB backend (`ibis.duckdb.from_connection(...)`).

Proposed: `tables=` accepts DuckDB type names (`{"orders": {"id": "BIGINT"}}`,
or a `CREATE TABLE` column list), parsed with the query's `dialect`.

Closed in substrait-lean#685: `tables=` takes DuckDB's type names; sverify-dbt passes DuckDB's `DESCRIBE` of each input.

### 14. Inputs must be bare names

dbt's compiled SQL reads `"shop"."main"."orders"`; `verify` refuses it
("only the inputs' tables can be read") and `tables` keys are bare names.
The refusal is safe, but every caller with schemas has to rewrite the SQL.

Sverify-dbt rewrites each relation with SQLGlot to a name of its own,
keeping the alias (`_rewrite`).

Closed in substrait-lean#706: `tables` keys may be qualified (`"shop.main.orders"`),
matched as DuckDB resolves names (catalog, schema, table, with the defaults
`memory` and `main`).

## Conditions

### 15. No key that lets NULLs repeat

dbt's `unique` test, and a SQL `UNIQUE` constraint, let several rows have
NULL; `sv.unique` counts NULLs as one value (`Runtime.duplicate_keys`:
"NULLs equal"). Proving `sv.unique` implies dbt's test, but assuming it
from dbt's test is unsound for a nullable column.

Sverify-dbt assumes a `unique` test only where a `not_null` test covers the
column ([mapping.py](src/sverify_dbt/mapping.py), `_unique`).

dbt_constraints' `primary_key` and `unique_key` need no such guard: the
package's test (1.0.10) groups by the columns, which counts NULLs as one
key, so each maps to `sv.unique` as it is, and `primary_key` adds a NOT
NULL condition for each column. Its `foreign_key` skips a row with a NULL in
any of its columns, as `sv.references` does (`_constraint_key`,
`_references`, #3194).

Proposed: `sv.unique(*cols, nulls="distinct")`, a key over the rows with no
NULL in `cols`, which `Rel.keys_sound` can use for joins on those columns.

### 16. `IS [NOT] TRUE` and `IS [NOT] FALSE` are not read

dbt's tests let NULL pass, and the natural condition is `expr IS NOT
FALSE`. Sverify refuses it ("IS FALSE is not supported; only IS [NOT] NULL
is").

Sverify-dbt writes `coalesce((expr), TRUE)`.

Proposed: read `IS [NOT] TRUE/FALSE` (it is `coalesce` with a constant).

Closed in substrait-lean#685: the lift reads `IS [NOT] TRUE/FALSE`.

### 17. Strings are known only by the exact condition

On a string column, sverify proves a condition only from the same condition:

```python
t = ibis.schema({"s": "string"})
v = lambda q, req, ens: (
    sv.verify(q, tables={"t": t}, semantics="duckdb", requires={"t": req}, ensures=ens)
    .ensures[0]
    .proved
)
v("select 'a' as s from t", [], ["s = 'a'"])  # False
v("select s from t where s <> 'c'", ["s IN ('a', 'b', 'c')"], ["s IN ('a', 'b')"])  # False
v("select s from t", ["s IN ('a', 'b')"], ["s IS NULL OR s IN ('a', 'b')"])  # False
v("select s from t", ["s IN ('a', 'b')"], ["s IN ('a', 'b')"])  # True
```

`accepted_values` is dbt's most common test after `not_null` and `unique`,
and four of the seven unproved tests of the sample project are this case:
a status filtered from a wider set, a tag that is a constant in each branch
of a `UNION ALL`, a quarter named by a constant.

Proposed: a finite set of values in the range analysis for strings (and
other types compared only by equality), through constants, `IN`, `=`, `<>`,
`COALESCE`, `CASE` and `UNION ALL`. A key over a `UNION ALL` whose
branches differ in a constant column follows from it too (the sample's
`unique_combination_of_columns(region, quarter)`).

### 18. The sign of a product of doubles is lost

```python
t = ibis.schema({"q": "int64", "x": "float64"})
sv.verify(
    "select q * x as y from t",
    tables={"t": t},
    semantics="duckdb",
    requires={"t": ["q >= 1 AND q <= 10", "x >= 0 AND x <= 10"]},
    ensures=["y >= 0"],
).facts["y"]
# 'a double > -8.881784197001252e-14 and < 100.00000000000009'
```

A product of two non-negative doubles is non-negative in IEEE 754, but the
rounding error widens the bound below 0, so `y >= 0` and the sample's
`accepted_range(books, min 0)` over `sum(qty * price)` stay unproved.

Proposed: keep a bound exact where rounding cannot cross it (the sign of a
product or quotient, 0 as a bound of a sum of non-negatives).

## Smaller points

### 19. `CheckedCondition` holds the label, not the condition

To pair a result with the condition passed, sverify-dbt matches
`CheckedCondition.label` against the SQL string or `Unique.label`. Proposed:
`CheckedCondition.condition`, the object as given.

Closed in substrait-lean#685: `CheckedCondition.condition`; sverify-dbt pairs results with its conditions by it.

### 20. No schema of a query without a proof

Sverify-dbt needs a model's result columns before it builds the `ensures`
(to leave out a test on a missing column, see 2), and gets them from
DuckDB. Proposed: `sverify.sql_schema(query, tables, semantics=...)`, the
lift's output schema (the internal `sql_model_schema`).

### 21. Which DuckDB the profile describes

`semantics="duckdb"` models DuckDB at the versions of the engine facts; dbt
runs whatever DuckDB is installed. Proposed: `Report.engine_version` (the
version the profile was characterized at) and a warning from `run` and
`check_inputs` when the installed DuckDB is another.

### 22. The checker's pipes leak at exit

A script that calls `verify` and exits with warnings on prints
`ResourceWarning: unclosed file <_io.BufferedWriter name=4>` from
`sverify/engine.py:522`: the `substrait-check --serve` process's pipes are
not closed. Proposed: close them in the `atexit` handler.

Closed in substrait-lean#685: `_Checker.close` closes the pipes.


## From `sverify-dbt suggest`

### 23. Suggestions for unproved postconditions are rare and unstructured

`sverify-dbt suggest` turns `Report.needs` and `CheckedCondition.suggested`
into dbt tests. On the sample project, `needs` gave the one test that
mattered (`mrr`'s upper bound), and `suggested` was empty for all nine
tests left unproved. Their blockers are string value sets, keys through
`UNION ALL`, signs of double products and range joins, where sverify
suggests nothing (`examples/shop/PROOF-STATUS.md`). Where it does suggest
something, `suggested` holds conditions, so sverify-dbt parses their SQL
(`mapping.needed_test`, now from the `Needed`'s fields). Each `Needed` is also one side of a bound, so a
column with both sides gets two `accepted_range` tests where a user writes
one.

Proposed: `CheckedCondition.suggested` as `Needed` records, as
[substrait-lean#688](https://github.com/AlexanderNenninger/sverify/issues/688)
asks, and a `Needed` per column with both sides (`lower`, `upper`).
The weakest-precondition search of
[substrait-lean#663](https://github.com/AlexanderNenninger/sverify/issues/663)
would give suggestions for more kinds of postcondition.

### sverify's `Report.proved` is gone

`Report.verdict` (`sverify.Verdict`: `proved`, `proved_with_checks`, `unproved`) replaces `Report.proved` with no alias. For one name per concept, `CheckResult.proved` (the list of tests proved before any model runs) is now `CheckResult.proved_tests`. `CheckedCondition.proved` stays a boolean.

### `Report.output` types a decimal as the reference does

`Report.output` gives a decimal column the precision and scale the checker types it with (`SUM` is `DECIMAL(min(38, p + 10), s)`, `AVG` is `DECIMAL(min(38, p + 4), s + 4)`), where it gave Ibis's. The contract check compares `Report.output` with DuckDB's type for the compiled SQL, so a model that sums a decimal now has the note "sverify's plan has type DECIMAL(20,2), and DuckDB's SQL gives DECIMAL(38,2)". The note is true: dbt's own SQL builds DuckDB's native type, and the contract check keeps using DuckDB's.

### sverify-dbt writes its formats and bounds its run with `sverify.cli` (#3387)

`sverify-dbt check --format github|sarif|junit` passes its findings to `sverify.cli.github`, `sarif` and `junit`, the writers `sverify check` uses, and `--timeout` and `--memory-limit` run under `sverify.cli.budget`. Those four are the public names the change adds to `sverify.cli`, the smallest set that lets sverify-dbt import no underscore name:

- `github(findings)` and `sarif(findings, *, version, tool="sverify")` take findings that have their `file` (and `line`); `sarif` names the tool, so the log says `sverify-dbt`.
- `junit(suites)` takes the cases of each suite, with a `status` of `passed`, `failed` or `skipped`.
- `budget(timeout, *, default_timeout, on_hard_stop)` is a context manager for the time budget: it reads `SVERIFY_TIMEOUT` as `sverify check` does, raises `ValueError` for a bad one, and ends the block with `TimeoutError` past it. The memory limit is `SVERIFY_MEMORY_LIMIT`, which sverify-dbt sets from `--memory-limit`. sverify-dbt passes `default_timeout=0.0`, because a project check has no time limit unless asked. `budget` is the watchdog of a command-line entry point: a finite budget off the main thread is a `RuntimeError`, not a block with no deadline (#4952).

`sverify._duckdb.memory_limit_error` is gone: sverify-dbt reads DuckDB's `OutOfMemoryException` itself. The finding codes' text no longer needs `sverify.cli._explain`, since the writers use it. `Needed` has the column, comparison and bound, so `mapping.needed_test` no longer parses the SQL, and `Postcondition.why` already says why a profile left a condition open, so the private `_profile_why` is not read. `tests/test_public_api.py` lists the names sverify-dbt takes from outside the public API, which [Names taken from outside the public API](#names-taken-from-outside-the-public-api) explains.

### sverify's 1.0 names (#2345, ruling 263)

sverify-dbt reads one name the 1.0 naming sweep changed: `sverify.types.CheckedCondition`, the type of `Report.ensures`' items, is `sverify.types.Postcondition`, with the same fields (`reason`, `why`, `needs`, `condition`, `proved`). `check.py`, `mapping.py` and `result.py` follow. The other renames (`Lenses`, a route's `taken` and `why`, `SinkWrite.inserts`, the sink record's `semantics`) are not read here.

### sverify-dbt's own 1.0 names (#891 2.6)

sverify-dbt's result types changed before the 1.0 freeze:

- A status is `sverify_dbt.result.Status`, snake_case: `"pending"`, `"proved"`, `"not_proved"` or `"not_checked"`.
- `sverify_dbt.Needed` is `NeededTest`, with `why` where it said `because`. A `Needed` in the tables above (note 5 and substrait-lean#688) is sverify's, `sverify.types.Needed`. `Suggestion.because` is `Suggestion.why` too: `why` is words (ruling 264).
- `TestResult`, `NeededTest`, `ContractIssue`, `ModelResult`, `CheckResult` and `Suggestion` take keyword arguments only.
- `CheckResult.tests` and `.relations`, the manifest's nodes, are internal: `_tests` and `_relations`.

### Adapters other than DuckDB read sverify's SQL front-ends (#2450)

sverify-dbt finds the engine behind a manifest's `adapter_type` among `sverify.engines.plugins()`: the plugin whose `EnginePlugin.sql.read` is the adapter's name (`sverify_dbt/adapters.py`). Its dialect parses the compiled SQL, `sv.sql(dialect=…, semantics=plugin.engine, tables=…)` lifts it, and `sv.verify` checks that expression under `semantics=plugin.engine`. No name was added to sverify: `sverify.engines.plugins` and `EnginePlugin.sql` (`read`, the dialect; `types`, its type mapper) were public already, and `tests/test_public_api.py` now counts `sverify.engines` among the public modules. A plugin from outside (Snowflake's, #3262) adds an adapter by registering a front-end named after it.

`verify`'s SQL conditions are DuckDB's SQL whatever the transformation's dialect (ruling 502): a condition states a fact about data, not engine code. sverify-dbt writes the conditions it builds in DuckDB's SQL, and reads a test's own SQL (`expression`, `where`, a `check` constraint) in the adapter's dialect within a subset that means the same in both (`mapping._PORTABLE`), leaving any other unchecked.

### Type names are read by `sverify.engines.dialect_tables` (#4943)

An adapter other than DuckDB reads the type names of the YAML and the catalog with `dialect_tables(dialect, {name: types})`, the reading `verify(sql, dialect=…, tables=…)`, `sverify check` and the OpenLineage reader use, and refuses a name the dialect lacks. It still lifts each model once with `sv.sql` and passes `verify` that expression: the check needs the model's column types before its contract, and each further `verify` of the model would lift it again. A model's readers take the lift's own column types, not their names read back: Ibis writes `TIMESTAMP` for a Spark timestamp without a zone, which reads back as an instant.

### A refusal's hint is a field (#3580)

A refusal keeps its hint, the rewrite it suggests, as `UnsupportedError.hint`, beside `construct` and `issue`; the SQL lift and the Ibis producer set it. sverify-dbt replaces the lift's hint for a clock function (`CURRENT_TIME`, `NOW()`) with dbt's `run_started_at` from that field, where it matched the message with a regular expression.

`sv.sql` raises the lift's refusal again as `sverify.sql.Unsupported`, with its `construct`, `sql`, `hint` and `issue` ([substrait-lean#3682](https://github.com/AlexanderNenninger/sverify/issues/3682)), so the adapters that lift through `sv.sql` read the same fields as the DuckDB adapter.

### A condition's label is `sverify.label` (#4003)

Before #4935, sverify-dbt matched a condition with its key in `ConditionError.errors` by `sverify.label(cond)`, which takes a SQL string or a condition. sverify exports it for this: a table condition's own `label` became `_label` with the rest of its machinery (ruling 180), and the text a condition is reported under had no public name.

### A condition error says where each failure is (#4935, #4945)

`ConditionError.failures` lists each unreadable condition as a `sverify.errors.ConditionFailure`: its side (`requires` or `ensures`), its input table, its position in the list it was given in, its label and its error (ruling 495). sverify-dbt drops exactly those conditions, an input's by its table and position and a test's by its position among the conditions it passed, so a condition of the same text elsewhere stays assumed. `ConditionError.errors` stays, keyed by label, derived from `failures`.

`references(...).check_types` raises `sverify.errors.ConditionTypeError`, a `TypeError`, for columns whose types do not compare. sverify-dbt catches that class, where it matched the words "which do not compare". It words every other refusal from `UnsupportedError.why`, the reason, and `hint`, what to do instead, which now holds the general exit too, where it split the message at "is not supported" (#4945). sverify added `why` for this.

### A condition says whether it relies on an assumed issue (#6353)

`Postcondition.without_assumed` is true where a proved condition holds whatever happens at the report's assumed issues (`Report.assumed`), under the engine's own semantics. dbt checks none of those issues, so sverify-dbt leaves a proved test out of the build only where the report assumes nothing or each of the test's conditions is `without_assumed`. The checker decides it, and sverify-dbt derives nothing. sverify added the field for this.

### A condition has its verdict under the engine's own profile (#6507)

`Postcondition.meaning` is a `sverify.types.ConditionMeaning`: whether the condition is proved under the profile of `Report.meaning`, and which open options reach it. Where the profile leaves an option open, sverify-dbt proves a test from these verdicts, one per condition of the test, and names the options in the reason of a test they leave open. Before, one open option left every test of a model unproved. sverify added the field for this.

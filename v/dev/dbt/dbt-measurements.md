# Measurements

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

Sverify measured [sverify-dbt](how-to-dbt.md) on public dbt projects for the 1.0 evidence gate ([\#1487](https://github.com/AlexanderNenninger/sverify/issues/1487)). It measured two projects with `measure.py` in November 2026, and [nine with `real_projects.py`](#nine-projects-with-real_projectspy) on 2026-12-12. Each `measure.py` run reports the models sverify-dbt reads, the declared tests it proves, and the test queries that `sverify_proved` leaves out of a run.

[`dbt/scripts/measure.py`](https://github.com/AlexanderNenninger/sverify/blob/main/dbt/scripts/measure.py) fetches each project at a pinned commit into a temporary directory, and never vendors it. It runs on homelab (`homelab-run --detach`), because Cal-ITP's project is large:

``` text
cd dbt
uv run python scripts/measure.py jaffle_shop
uv run python scripts/measure.py calitp
uv run python scripts/measure.py calitp --types scripts/measure_types/calitp.yml --origins catalog declared
uv run python scripts/measure.py jaffle_shop --overlay scripts/measure_overlays/jaffle_shop.yml
uv run python scripts/measure.py jaffle_shop --overlay scripts/measure_overlays/jaffle_shop_no_range.yml
uv run python scripts/measure.py calitp --types scripts/measure_types/calitp.yml --origins catalog declared --transpile
```

dbt 1.12.6 and the DuckDB adapter ran every measurement. A project written for another warehouse was parsed as DuckDB SQL.


# Projects measured

| Project | Commit | Warehouse it targets | Data in the run |
|----|----|----|----|
| [dbt-labs/jaffle_shop](https://github.com/dbt-labs/jaffle_shop) (the classic project) | `fd7bfac` | DuckDB-compatible | its seeds, built with `dbt build` |
| [Cal-ITP/data-infra](https://github.com/Cal-ITP/data-infra), `warehouse/` | `546e354` | BigQuery | none: compiled only |

The classic jaffle_shop is measured in place of its successor, [dbt-labs/jaffle-shop](https://github.com/dbt-labs/jaffle-shop), which needs dbt 2. [GitLab's analytics project](https://gitlab.com/gitlab-data/analytics) went private, and now redirects to a sign-in. Cal-ITP's warehouse is the public project closest to it in size: 628 models and 351 declared tests, on BigQuery.


# Results


## jaffle_shop

|                                          | Count   | Share |
|------------------------------------------|---------|-------|
| Models read                              | 5 of 5  | 100%  |
| Declared tests                           | 20      |       |
| Tests proved                             | 5       | 25%   |
| Tests not proved                         | 14      | 70%   |
| Tests not checked                        | 1       | 5%    |
| Test queries skipped by `sverify_proved` | 5 of 20 | 25%   |

dbt ran the 20 tests in 1.45 s on DuckDB, and all of them passed. The 5 proved tests took 0.29 s of it (20%), and `sverify_proved` skipped them. Now it does so only with `full_refresh: true` and a type for each column on the seeds ([below](#skipped-tests-of-projects-that-build-their-own-sources)). They are tests of `customers` and `orders`, whose sums of doubles are assumed to stay finite. dbt doesn't check that, but the 5 tests read keys and a status, which hold whatever the sums give ([\#6353](https://github.com/AlexanderNenninger/sverify/issues/6353)).

A dollar saving depends on the warehouse. Each skipped test is one query the warehouse does not bill. The saving per run is therefore the cost of a query on the warehouse in use, times the skipped count. Here DuckDB's seconds are used in place of that cost.


## Cal-ITP

Sverify-dbt needs a column type for every source column: from `catalog.json` or from a `data_type` in the sources' YAML. Cal-ITP declares none, so the project as published has no types. The types file [`dbt/scripts/measure_types/calitp.yml`](https://github.com/AlexanderNenninger/sverify/blob/main/dbt/scripts/measure_types/calitp.yml) supplies them. It lists 5,379 columns of 182 source tables, taken from the catalog Cal-ITP publishes at [dbt-docs.dds.dot.ca.gov](https://dbt-docs.dds.dot.ca.gov/catalog.json), each with its origin (`catalog`). No column carries an inferred type, so the tables below have two readings.

The file lists the columns behind two judgment calls on types and one omission:

- `NUMERIC` and `BIGNUMERIC` (about 1,576 columns) become `DECIMAL(38,9)`.
- `TIMESTAMP` becomes `TIMESTAMPTZ` and `DATETIME` becomes `TIMESTAMP`.
- One `GEOGRAPHY` column (`state_highway_network.wkt_coordinates`) has no DuckDB type and stays untyped.

Two models do not compile under dbt-duckdb. dbt reports an error for each, and `measure.py` leaves out each one with its descendants. They count in the denominator as the class "doesn't compile under dbt-duckdb", and so do the 2 tests declared on them.

| Models | As published | With catalog types |
|----|----|----|
| Total | 628 | 628 |
| Read | 6 (1.0%) | 13 (2.1%) |
| Refused, needs the warehouse's column types | 617 | 9 |
| Refused, doesn't compile under dbt-duckdb | 2 | 2 |
| Refused, dialect (the SQL is not DuckDB's) | 3 | 598 |
| Refused, other | 0 | 6 |

| Tests | As published | With catalog types |
|----|----|----|
| Declared | 351 | 351 |
| Proved | 0 | 0 |
| On a model that needs column types | 347 | 0 |
| On a model whose SQL is not DuckDB's | 0 | 347 |
| On a model that does not compile under dbt-duckdb | 2 | 2 |
| On a source or seed | 2 | 2 |
| Test queries skipped | 0 | 0 |

Some refusals come only from reading a BigQuery project as DuckDB: the dialect class and the two uncompiled models. With those set apart, the typed run reads 13 of the 28 models left, 46%. Refusals of the sverify class remain in that denominator: the 9 models that still need column types and the 6 others. Reading BigQuery SQL is left to the Snowflake and BigQuery lift ([\#866](https://github.com/AlexanderNenninger/sverify/issues/866), After 1.0). Cal-ITP therefore measures how much of a BigQuery project's SQL is also DuckDB SQL. It says little about sverify-dbt on a DuckDB project.

The dialect refusals, by root cause (the typed run):

- 350 models: `DuckDB cannot plan the compiled SQL: Parser Error: zero-length delimited identifier`. The compiled SQL quotes with BigQuery's backticks.
- 35 models: `timestamp_seconds` does not exist in DuckDB.
- Most of the rest: `the compiled SQL does not parse: Expecting )`.

The full list is in each run's JSON record (`top_root_causes`).


## jaffle_shop with source assumptions

The tests of jaffle_shop are on its staging models, and none is on a seed. Sverify-dbt therefore finds no key and no non-null column under them. The overlay [`dbt/scripts/measure_overlays/jaffle_shop.yml`](https://github.com/AlexanderNenninger/sverify/blob/main/dbt/scripts/measure_overlays/jaffle_shop.yml) adds what a user would declare. `--overlay` applies it on top of the pinned commit:

- [unique](../reference/unique.md#sverify.unique) and `not_null` on `raw_customers.id`, `raw_orders.id` and `raw_payments.id`.
- `not_null` on `raw_orders.user_id`, `raw_payments.order_id` and `raw_payments.amount`.
- `accepted_values` on `raw_orders.status` and `raw_payments.payment_method`, with the values of the project's own staging tests.
- `relationships` from `raw_orders.user_id` to `raw_customers.id` and from `raw_payments.order_id` to `raw_orders.id`.
- `not_null` on `stg_orders.customer_id`, the test sverify-dbt suggests for `orders`.
- `relationships` from `stg_orders.order_id` to `stg_payments.order_id`: every order has a payment. `orders` left-joins the per-order payment sums, so it has no NULL in them ([\#2512](https://github.com/AlexanderNenninger/sverify/issues/2512)).
- `not_null` and `dbt_utils.accepted_range` (0 to 1,000,000) on `stg_payments.amount`, and the range (0 to 100,000,000) on `raw_payments.amount` that proves it. The ranges are a stopgap for the sum of doubles. DuckDB writes it as a guarded sum with the group's maximum, and under DuckDB's profile the proof of a value in that sum still needs the terms known to be finite ([\#4589](https://github.com/AlexanderNenninger/sverify/issues/4589), [\#2534](https://github.com/AlexanderNenninger/sverify/issues/2534)). The overlay's `packages` adds `dbt_utils` 1.3.0.

A model's preconditions are the tests its direct inputs declare. A fact about a seed therefore reaches `orders` through a test on `stg_orders`. Sverify-dbt's suggestions say which tests to declare.

dbt still runs these 18 tests, and all of them pass, so each assumption holds on the data.

|  | As published | With source assumptions | Without the ranges |
|----|----|----|----|
| Declared tests | 20 | 38 | 36 |
| Proved | 5 | 17 | 16 |
| The project's own 20 tests, proved | 5 (25%) | 14 (70%) | 14 (70%) |
| All declared tests, proved | 5 of 20 (25%) | 17 of 38 (45%) | 16 of 36 (44%) |
| Test queries skipped | 5 of 20 | 17 of 38 | 16 of 36 |
| Time of the proved tests on DuckDB | 0.29 of 1.45 s | 1.40 of 3.56 s | 0.96 of 2.33 s |

Every proved test is skipped (measured on 2026-12-27). With the ranges, sverify proves that the sums stay finite. Without them, the 6 proved tests of `customers` and `orders` hold whatever the sums give, since none reads one.

The 8 staging tests ([unique](../reference/unique.md#sverify.unique) and `not_null` on each key, `accepted_values` on [status](../reference/Node.status.md#sverify.Node.status) and `payment_method`) become proved, since each tests a rename of the seed column that has the same test. So does `orders.not_null(customer_id)`, through the test on `stg_orders`. The 13 tests on seeds are dbt's to run, and `sverify_proved` never skips them.

The five `orders` amount tests (`not_null(amount)` and the four `*_amount` columns) stay open. The proof reads the left join as an inner join (`contract_sound_all_fk`) once the relationship is declared, and the sums are as non-NULL as their terms. Under `semantics="duckdb"` a test that holds in the portable semantics but that DuckDB's profile leaves open is not proved ([\#3086](https://github.com/AlexanderNenninger/sverify/pull/3086), rulings 375 and 376). The report names the reason: DuckDB sets `nan_creation` and `float_overflow` differently, which the proof does not cover yet, and may compute other values at `sum_order`. These five were proved before \#3086, which took the overlay from 22 to 6 proved. The nonzero-divisor change ([\#4130](https://github.com/AlexanderNenninger/sverify/issues/4130)) restored 11 other tests, so the overlay proves 17 of 38, measured on 2026-12-19 at `9f63be3a6`. Two issues track the five: [\#4589](https://github.com/AlexanderNenninger/sverify/issues/4589) proves a DuckDB double sum when the overlay bounds every term finite, and [\#2534](https://github.com/AlexanderNenninger/sverify/issues/2534) derives that a double sum of non-NULL terms is non-NULL, without the ranges.

The overlay's ranges stay for the five amounts ([\#4589](https://github.com/AlexanderNenninger/sverify/issues/4589)): since \#4130 they prove only their own range test on `stg_payments.amount`, because the relationship-only overlay proves `stg_payments.not_null(amount)` too. [`jaffle_shop_no_range.yml`](https://github.com/AlexanderNenninger/sverify/blob/main/dbt/scripts/measure_overlays/jaffle_shop_no_range.yml) is the overlay without the two `accepted_range` tests and the dbt_utils package. Measured on 2026-11-29 (dbt 1.12.6, `6c974e67`), it left the five amounts open. From 2026-12-10 it also left `stg_payments.not_null(amount)` open: the model divides by 100, and under DuckDB's profile the proof did not cover its `on_division_by_zero` setting (15 of the 36 proved, measured on 2026-12-13 at `b6157e2c5`). A divisor that is a nonzero constant now leaves that option unreached (#4130), so 16 of the 36 declared tests are proved, and 14 of the project's own 20. The gate reads these relationship-only numbers, and the [launch demo](https://github.com/AlexanderNenninger/sverify/blob/main/dbt/examples/jaffle_shop_ci/README.md) runs this overlay.

The 2 tests that stay open are not checked: `orders.relationships(customer_id)` and `stg_orders.relationships(order_id)`. Sverify-dbt proves no foreign key of a model's result, and dbt runs them.


## Cal-ITP transpiled to DuckDB

`--transpile` rewrites each model's compiled SQL in the manifest from BigQuery to DuckDB with [SQLGlot](https://github.com/tobymao/sqlglot) (`read="bigquery"`, `write="duckdb"`), mechanically and with no hand edits. A model SQLGlot fails on keeps its BigQuery SQL. Four models have no compiled SQL in the manifest and are not transpiled:

- `payments_tests_weekly_date_spine`;
- `payments_tests_weekly_date_spine_enghouse`;
- `v2_payments_reliability_weekly_unlabeled_routes`;
- `v2_payments_reliability_weekly_unlabeled_routes_enghouse`.

So 583 models transpile, 41 fail and 4 have no SQL to rewrite. The run also uses the 5,379 catalog types.

|                            | Count | Share        |
|----------------------------|-------|--------------|
| Models                     | 628   |              |
| SQLGlot transpiles         | 583   | 93%          |
| SQLGlot fails on           | 41    | 7%           |
| Models read                | 66    | 10.5% of 628 |
| Transpiled models read     | 64    | 11% of 583   |
| Tests on transpiled models | 347   |              |
| Tests proved               | 0     | 0% of 351    |

Of the 351 declared tests, 5 are on models sverify-dbt reads (2 not proved, 3 not checked). The other 346 are on refused models: 210 on dialect refusals, 107 on other refusals, 25 on models that need column types, 2 on models that do not compile and 2 on sources.

Models by class after transpiling: 66 read, 100 need column types, 2 do not compile under dbt-duckdb, 299 dialect, 161 other. With the dialect class and the 2 uncompiled models set apart, the rate is 66 of 327 (20%).

The top refusal causes after transpiling:

- 87 models: a source or ref still has no column types (the catalog lacks those tables).
- About 230 models: SQLGlot's DuckDB output does not parse (`Required keyword: … missing`), mostly in one construct repeated across the models.
- 40 models: `TRY_CAST` of a non-string.
- 39 models: `UNHEX(MD5(…))`, which sverify cannot read yet.
- 17 models: `st_geogpoint` does not exist in DuckDB.
- 12 models: a string cast to a decimal ([\#27](https://github.com/AlexanderNenninger/sverify/issues/27)).

SQLGlot can change what a query means. A translation is correct when BigQuery and DuckDB agree on the function, the types, the NULL handling and the timestamp zones. Sverify checks the translated SQL as DuckDB SQL, and no oracle here compares it with BigQuery. A number read from a transpiled model therefore says what the DuckDB reading proves, and nothing about BigQuery. The read rate bounds how much of Cal-ITP the SQLGlot translation delivers.


# Nine projects with `real_projects.py`

On 2026-12-12 sverify-dbt checked nine public projects with [`dbt/scripts/real_projects.py`](https://github.com/AlexanderNenninger/sverify/blob/main/dbt/scripts/real_projects.py), the harness behind the `dbt-real` workflow. Five are written for DuckDB and run on their own seeds or on synthetic tables. Four are written for Snowflake, Trino or BigQuery, and the harness rewrites their SQL to DuckDB's with SQLGlot. It also drops their models that need the warehouse itself and gives their sources small synthetic tables (its docstring lists each step). Their results depend on that translation as well as on sverify-dbt.

| Project | Commit | Written for | Data |
|----|----|----|----|
| [dbt-labs/jaffle_shop](https://github.com/dbt-labs/jaffle_shop) | `fd7bfac` | DuckDB | its seeds |
| [fivetran/dbt_hubspot](https://github.com/fivetran/dbt_hubspot), `integration_tests` | `f8448af` | DuckDB | its seeds |
| [fivetran/dbt_stripe](https://github.com/fivetran/dbt_stripe), `integration_tests` | `348c895` | DuckDB | its seeds |
| [matsonj/nba-monte-carlo](https://github.com/matsonj/nba-monte-carlo), [transform](../reference/transform.md#sverify.transform) | `7a69e15` | DuckDB | synthetic |
| [tuva-health/tuva-core](https://github.com/tuva-health/tuva-core), `integration_tests` | `599e953` | DuckDB | its seeds |
| [sfc-gh-dflippo/snowflake-dbt-demo](https://github.com/sfc-gh-dflippo/snowflake-dbt-demo) | `bf740e3` | Snowflake | TPC-H at scale 0.01 |
| [cagov/data-infrastructure](https://github.com/cagov/data-infrastructure), [transform](../reference/transform.md#sverify.transform) | `ad9afab` | Snowflake | synthetic |
| [mitodl/ol-data-platform](https://github.com/mitodl/ol-data-platform), `src/ol_dbt` | `267d46f` | Trino | synthetic |
| [Cal-ITP/data-infra](https://github.com/cal-itp/data-infra), `warehouse` | `546e354` | BigQuery | synthetic |

dbt 1.12.6 with dbt-duckdb ran each project on homelab (12 cores, 15 GB, shared with other jobs). The run used sverify 0.11.0.dev0 at `01d95c72e`, and the checker CI built from the same Lean sources. Tuva's row comes from the run at `6d9216826`, the commit before, whose check of a model is the same.


## Counts per project

"Read" counts the models sverify-dbt reads. Each declared test falls in one of four columns, which add up to "Tests":

- Proved: sverify proves it from the tests upstream.
- Not proved: a row may fail it, or sverify cannot show its key unique.
- Left to dbt: the model is read, but sverify-dbt doesn't check this kind of test, such as a relationship on a model's result or a test on an ephemeral model.
- On refused models: sverify-dbt doesn't read the model.

"Check (s)" is the time of `sverify-dbt check` alone, and "Peak (MiB)" its memory, sampled every 2 seconds. Cagov's check ended before the first sample.

| Project | Models | Read | Tests | Proved | Not proved | Left to dbt | On refused models | Check (s) | Peak (MiB) |
|----|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| jaffle_shop | 5 | 5 | 20 | 5 | 14 | 1 | 0 | 4.1 | 148 |
| hubspot | 176 | 170 | 169 | 47 | 112 | 4 | 6 | 22.5 | 179 |
| stripe | 65 | 60 | 48 | 4 | 41 | 0 | 3 | 10.2 | 179 |
| nba | 68 | 7 | 82 | 0 | 7 | 3 | 72 | 4.1 | 161 |
| tuva | 571 | 0 | 314 | 0 | 0 | 0 | 314 | 4,806 | 257 |
| snowflake-demo | 47 | 22 | 329 | 15 | 13 | 69 | 232 | 4.1 | 152 |
| cagov | 10 | 4 | 18 | 7 | 0 | 0 | 11 | 2.1 |  |
| mitodl | 879 | 279 | 5,055 | 107 | 778 | 64 | 4,106 | 351.4 | 360 |
| calitp | 628 | 10 | 349 | 0 | 0 | 0 | 349 | 21.0 | 240 |
| All nine | 2,449 | 557 | 6,384 | 185 | 965 | 141 | 5,093 |  |  |

Of the 185 proved tests, `sverify_proved` skipped 177 in this run. The other 8, in snowflake-demo, are proved of a SELECT only. sverify-dbt now also runs a test whose proof assumes something that dbt doesn't check ([\#6342](https://github.com/AlexanderNenninger/sverify/issues/6342)). None of the 177 is such a test: a model may sum integers or decimals past their type, and the tests that the sum doesn't reach are proved without assuming that it stays in range ([\#6353](https://github.com/AlexanderNenninger/sverify/issues/6353)).

Every project ran on DuckDB. The six projects with a skipped test (jaffle_shop, hubspot, stripe, snowflake-demo, cagov and mitodl) were checked again on 2026-12-27. Changes to sverify since the run above leave mitodl with 98 proved tests and snowflake-demo with 11, and the counts here are the run's own. They leave out a later rule: a project with a hook on every model skips no test ([\#3801](https://github.com/AlexanderNenninger/sverify/issues/3801)), and snowflake-demo and mitodl have such hooks.

None of the nine projects enforces a model contract, so the run checked no contract. Snowflake's demo declares its keys with `dbt_constraints` tests, which sverify-dbt counts as tests.

Four of the five DuckDB projects are read, and Tuva's check timed out. On those four, sverify-dbt checks 230 tests and proves 56 (24%). A checked test is proved or not proved, so the 8 tests left to dbt are not among them. Hubspot alone proves 47 of 159 (30%). jaffle_shop's 5 of 20 declared tests matches the [reading above](#jaffle_shop). The 965 tests not proved, by sverify's code ([`sverify explain`](../examples/how-to-command-line.md#command-line) says what each means):

- 635 `may_be_false`: a row allowed by the tests upstream may fail the test.
- 328 `not_a_key`: sverify cannot show the columns unique.
- 2 with another code.

Each whole run (clone, `dbt deps`, `dbt build`, the check) took 24 s to 2 min 12 s and at most 510 MiB, with two exceptions. Mitodl took 14 min 39 s and 690 MiB: 526 s to prepare the project and 352 s to check it. Tuva took 1 h 24 min and 3.1 GiB, 80 min of it in the check's four timeouts.

The times come from one run each on a shared machine. Stripe's check took 562 s in an earlier run while other jobs ran, and 10 s in this one.


## Skipped tests of projects that build their own sources

Since [\#6491](https://github.com/AlexanderNenninger/sverify/issues/6491) and [\#6511](https://github.com/AlexanderNenninger/sverify/issues/6511), sverify-dbt also runs every test of a model that reads a seed, or a source over a table that the project builds itself. On 2026-12-29 four of the nine projects were built, cagov on synthetic tables, and checked before and after that change:

| Project | Skipped before | Skipped now | With `full_refresh: true` and a type for each column on the seeds |
|----|---:|---:|---:|
| jaffle_shop | 5 | 0 | 5 |
| hubspot | 47 | 0 | 0 |
| stripe | 4 | 0 | 0 |
| cagov | 7 | 7 | 7 |

The tests are proved as before. jaffle_shop reads its seeds with [ref](../reference/io.Secret.md#sverify.io.Secret.ref), and with the setting sverify-dbt skips its 5 tests again. Hubspot and Stripe are the integration tests of dbt packages: their sources are tables that their own seeds write, where a real project's come from a loader. The change doesn't touch a source that is loaded from outside the project, such as cagov's. Snowflake-demo and mitodl have hooks on every model, so sverify-dbt skips none of their tests, before or after.


## Refusals by cause

The table counts refused models by root cause, with the tests on them and the projects they come from. It lists each cause of 23 models or more, and the rest as "Other". "Harness" marks a cause in the harness's preparation of the project, outside sverify.

| Models refused | Tests on them | Projects | Cause | Issue or owner |
|---:|---:|----|----|----|
| 571 | 314 | tuva | `\|\|` chains: every 150-model chunk ran past the harness's 20-minute bound | [\#3418](https://github.com/AlexanderNenninger/sverify/issues/3418) |
| 451 | 421 | calitp, snowflake-demo | no compiled SQL, since `dbt compile` stopped at a model the translation broke | harness |
| 255 | 1,586 | calitp, mitodl | a column the synthetic sources lack | harness |
| 157 | 985 | mitodl | `strftime` with `%f` | [\#3375](https://github.com/AlexanderNenninger/sverify/issues/3375) |
| 124 | 49 | calitp | BigQuery's backtick quoting | [\#866](https://github.com/AlexanderNenninger/sverify/issues/866) |
| 57 | 70 | nba, snowflake-demo | a Python model (sverify reads SQL models) | by design |
| 38 | 255 | mitodl | SQLGlot's DuckDB output, which doesn't parse | harness |
| 32 | 248 | mitodl, snowflake-demo | a function DuckDB has with other argument types, after the rewrite | harness |
| 26 | 193 | mitodl | `json_valid` and `json_extract_string` | [\#2349](https://github.com/AlexanderNenninger/sverify/issues/2349) |
| 23 | 155 | mitodl | an incremental model's `{ this }`, compiled after its first run | harness |
| 23 | 111 | calitp, mitodl | SQLGlot's DuckDB output, which doesn't parse (`Expecting )`) | harness |
| 135 | 706 | seven projects | Other: 60 causes, each of 11 models or fewer |  |
| 1,892 | 5,093 |  | all refused models |  |

Tuva's check stalls in the SQL lift. Each `||` lifts its operands twice, so a chain of n terms takes about 2ⁿ steps. Tuva's SQL has chains of up to 40 terms ([\#3418](https://github.com/AlexanderNenninger/sverify/issues/3418)).

The harness causes come from its translation and its synthetic tables:

- the rewrite (SQLGlot's output, a stopped compile);
- tables made only with the columns the harness finds the models read;
- a compile after `dbt build` (sverify-dbt's message asks for `dbt compile --full-refresh`).

Mixed-type comparisons (`equal of string, int64`, 21 models of mitodl and nba) come from the synthetic tables too. The harness gives a column without a declared type a type guessed from its name.


## Reproducing the nine

Each project runs on Linux (the harness's memory watchdog reads `/proc`), on homelab or a GitHub runner:

``` bash
cd dbt
uv run python scripts/real_projects.py run hubspot --out out/
uv run python scripts/real_projects.py rates out/*.json
uv run python scripts/real_projects.py rank out/*.json
```

[run](../reference/Report.run.md#sverify.Report.run) writes `out/<project>.json` (sverify-dbt's JSON with a `real_project` record and `check_cost`) and its summary, `out/<project>.md`. `rates` prints the results table above, and `rank` the refusals by cause. The `dbt-real` workflow runs the same harness on GitHub, one project or all.

`run cagov --as-written` checks a Snowflake project's own SQL instead of the rewritten one, into `out/cagov-as-written.json`. dbt compiles it with its Snowflake adapter and opens no connection. The columns' types are those the project declares, and otherwise those of the build on DuckDB. sverify-dbt refuses the adapter until a Snowflake front-end exists ([\#3262](https://github.com/AlexanderNenninger/sverify/issues/3262)), so it reads none of the models yet.


# What the numbers say

- On a DuckDB project (jaffle_shop), sverify-dbt reads every model and proves a quarter of the declared tests.
- Source column types decide the run as published. Typing 5,379 columns raised Cal-ITP's reading from 6 models to 13. It cut the refusals that need column types from 617 to 9, and raised the dialect refusals from 3 to 598. A project on DuckDB gets them from `dbt docs generate`.
- Dialect decides the typed run. A BigQuery project reads at 2.1% raw and 46% with the dialect set apart. The 598 dialect models are not in it, so the BigQuery lift decides how far the rate moves.
- jaffle_shop's rate depends on what the seeds declare. It is 25% as published. It is 70% (14 of 20) of the project's own tests once these are declared: the seeds' keys, values and ranges, the suggested test on `stg_orders`, and the relationship that every order has a payment. The 6 tests left are the five amount tests of `orders` and `orders.relationships(customer_id)`, and dbt runs them.
- Transpiling with SQLGlot lifts Cal-ITP's reading from 2.1% to 10.5%. It proved no test, because 346 of the 351 sit on models still refused.
- No test was proved on Cal-ITP, so nothing was skipped there. The proof rate depends on a project that sverify-dbt can read, and on the lift.
- Across [nine projects](#counts-per-project), sverify-dbt reads 557 of 2,449 models and proves 185 of 6,384 declared tests (2.9%). On the four DuckDB projects it reads, it proves 56 of the 230 tests it checks (24%). [Most refusals](#refusals-by-cause) come from the harness's translation of other warehouses' projects and from Tuva's timeout ([\#3418](https://github.com/AlexanderNenninger/sverify/issues/3418)). The cause in sverify itself with the most models is `strftime` with `%f` ([\#3375](https://github.com/AlexanderNenninger/sverify/issues/3375)).


# Reproducing

`measure.py` takes the commit from `PROJECTS` and prints one JSON record per run: models by class with the top root causes, tests by class, and the savings. A run takes these steps:

1.  It clones the project into a temporary directory.
2.  It runs `dbt deps`.
3.  It applies the types file when `--types` is given.
4.  It builds the project (jaffle_shop) or compiles it (Cal-ITP). For Cal-ITP a stub answers `dbt_utils.get_column_values`, since there is no warehouse to ask.
5.  It loads and checks the project with `counterexamples=0`.

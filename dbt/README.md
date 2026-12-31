# <picture><source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/AlexanderNenninger/sverify/main/python/assets/logo-dark.svg"><img src="https://raw.githubusercontent.com/AlexanderNenninger/sverify/main/python/assets/logo.svg" alt="" width="40" height="40"></picture> sverify-dbt

> Sverify-dbt is a working prototype, and so is sverify, which it builds on.
> Their proofs and code still need a human audit before anyone relies on their
> results.

Sverify-dbt proves a dbt project's data tests and model contracts before
the models run. It reads the project after `dbt compile`. Then it checks
each model's compiled SQL with
[sverify](https://alexandernenninger.github.io/sverify/) against the tests on
the models and sources the model reads. For each model, the report says:

- which tests hold on every run;
- which may fail, and why;
- which source tests would let it prove more.

`dbt build` can leave out the tests sverify-dbt proves. Sverify-dbt reads
dbt-duckdb, dbt-spark and dbt-snowflake projects.

## Install

Sverify-dbt is published with sverify, at the same version:

```bash
# skip: installs software on the reader's machine
pip install sverify-dbt dbt-duckdb
```

A dbt-spark project also needs `sverify-spark`, and a dbt-snowflake project
`sverify-snowflake`
([adapters](https://alexandernenninger.github.io/sverify/dbt/dbt-reference.html#adapters)).

## Check a project

Compile the project, then check it:

```bash
# skip: needs a dbt project
dbt docs generate
dbt compile --full-refresh
sverify-dbt check .
```

Here is one model's block of the report on the sample project in
[`examples/shop`](https://github.com/AlexanderNenninger/sverify/tree/main/dbt/examples/shop):

```text
stg_orders (models/staging/stg_orders.sql)
  proved before the model runs (dbt build may skip them):
    not_null(order_id)
    unique(order_id)
    not_null(customer_id)
    dbt_utils.accepted_range(order_ts)
    accepted_values(status)
    dbt_utils.accepted_range(amount)
```

To leave the proved tests out of a build, write the selector
`sverify_proved`, then exclude it:

```bash
# skip: needs a dbt project
sverify-dbt check . --selectors
dbt build --exclude selector:sverify_proved
```

The docs site has the rest:

- [Checking a dbt project](https://alexandernenninger.github.io/sverify/dbt/how-to-dbt.html):
  a check of the sample project and its output, skipping the proved tests,
  the options and exit codes, CI and Python;
- [What sverify-dbt reads](https://alexandernenninger.github.io/sverify/dbt/dbt-reference.html):
  the adapters, each dbt test it reads with its condition, materializations,
  limits, and the replay of dbt's own suites;
- [Measurements on public dbt projects](https://alexandernenninger.github.io/sverify/dbt/dbt-measurements.html):
  tests proved and test queries skipped;
- [The API reference](https://alexandernenninger.github.io/sverify/packages/sverify-dbt.html).

## Development

```bash
# skip: builds or tests the repository, which needs elan and takes minutes
cd dbt
uv sync
uv run pytest
```

`dbt/` is a member of the repository's uv workspace, which the root
`pyproject.toml` defines. `uv sync` here installs sverify-dbt and its dev
tools into the root `.venv`, from the root `uv.lock`. It uses the sverify of
this checkout (`../python`), with the checker its build hook links or
builds.

The tests compile the sample project and a few small ones with dbt's own
runner. CI's `dbt` job ([ci.yml](https://github.com/AlexanderNenninger/sverify/blob/main/.github/workflows/ci.yml)) runs them.
It then checks `examples/shop` and runs `dbt build` without the proved
tests. `python -m sverify_dbt.replay` re-records the replay of dbt's suites
in [`replay/`](https://github.com/AlexanderNenninger/sverify/tree/main/dbt/replay).
[The notes on sverify's API](https://github.com/AlexanderNenninger/sverify/blob/main/dbt/API-NOTES.md) list what building on sverify's
public API showed.

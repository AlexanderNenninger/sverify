<!-- The docs site's landing page. Its copy and layout are here: Quarto divs with
the classes of python/assets/landing.css. python/scripts/ci/docs_pages.py fills
the HTML comments named "sverify:" plus a name (the contract, what the checker
derives, the report and the ledgers' counts) from
docs/landing_example.py and the ledgers. It points each link
at the site's page where the site has one (upstream/bugs/ at its ledgers), else
at GitHub. -->

```{=html}
<link rel="stylesheet" href="assets/landing.css">
```

:::::: {.column-screen-inset .svl}

::::: {.svl-hero}

# Prove a data pipeline's contracts before it runs {.svl-title}

::: {.svl-lede}
A contract states what a transform requires of its inputs and what it guarantees
about its output. Sverify proves the guarantees for every input that meets the
requirements, including cases your test data never contained. If it can't prove a
guarantee, it reports why and searches for a row that violates it. Proved
transforms run on DuckDB, Polars or Spark.
:::

::: {.svl-actions}
[Get started](getting-started.md){.svl-button}
[`pip install 'sverify[duckdb]'`](#install){.svl-install-link}
:::

::: {.svl-small}
Sverify is a [working prototype](how-this-is-built.md).
:::

:::::

::::: {.svl-example}

## Example: two guarantees proved, one broken {.svl-eyebrow}

::: {.svl-intro}
`big_orders` keeps the orders above 10 and doubles their amount. Its `ensures`
states three guarantees, which the report calls postconditions. The second,
`doubled > 25`, is false for an order of 11. Sverify finds such an order
without reading any data.
:::

:::: {.svl-panels}

::: {.svl-panel}
[1]{.svl-step} Write a contract and a query

<!-- sverify:contract -->
:::

::: {.svl-panel}
[2]{.svl-step} Sverify compiles the query and checks it

:::: {.svl-plan}

::: {.svl-node}
[read]{.svl-op} orders(id, customer, amount)

<!-- sverify:requires -->
:::

::: {.svl-node}
[filter]{.svl-op} amount \> 10
:::

::: {.svl-node}
[project]{.svl-op} id, doubled = amount \* 2
:::

::: {.svl-node .svl-out}
[known about the output]{.svl-op}

<!-- sverify:known -->
:::

::::
:::

::: {.svl-panel}
[3]{.svl-step} Read the report

<!-- sverify:verdict -->
:::

::::

::: {.svl-small}
`orders.pipe(big_orders)` raises an error, and `big_orders.report.details()` is
the report above. [A test](../python/tests/test_docs_pages.py) compares it with
what sverify prints. [Write your own contract](how-to-contracts.md)
:::

:::::

::::: {.svl-section}

## Use it from Python, the command line or dbt {.svl-h}

:::: {.svl-grid}

::: {.svl-card}
### Python [sverify]{.svl-pkg} {.svl-card-title}

Decorate a transform with its contract. `pipe` proves the contract, and `refresh`
runs the transform over all the data or only over what changed.

```python
node = source.pipe(transform)
# proves the contract, or raises
# an error with a report as above
node.refresh()
node.refresh(engine="polars")
```

[Get started →](getting-started.md){.svl-more}
:::

::: {.svl-card}
### Command line [sverify check]{.svl-pkg} {.svl-card-title}

Prove every transform and node in a file without refreshing any of them. The exit
code tells CI the result.

```bash
sverify check pipelines/orders.py
# 0: proved, or checked on refresh
# 1: not proved, 3: unsupported
sverify check pipelines/orders.py \
  --format sarif
```

[Use the command line →](how-to-command-line.md#command-line){.svl-more}
:::

::: {.svl-card}
### dbt [sverify-dbt]{.svl-pkg} {.svl-card-title}

Check a dbt project before its models run. The check can write a selector of the
tests that `dbt build` may skip.

```bash
dbt docs generate
dbt compile --full-refresh
sverify-dbt check . --selectors
dbt build \
  --exclude selector:sverify_proved
```

[Check a dbt project →](how-to-dbt.md){.svl-more}
:::

::::

:::::

::::: {.svl-section}

## Run it on your engine {.svl-h}

:::: {.svl-grid .svl-grid-3}

::: {.svl-engine}
### [DuckDB](engine-duckdb.md) {.svl-name}

Runs plans and stores the tables that sverify keeps between refreshes. Sverify can also write a plan as DuckDB SQL.

`node.refresh(engine="duckdb")`
:::

::: {.svl-engine}
### [Polars](engine-polars.md) {.svl-name}

Runs plans on Polars's streaming engine.

`node.refresh(engine="polars")`
:::

::: {.svl-engine}
### [Spark](engine-spark.md) {.svl-name}

Runs plans on a local Spark 4.3 session or one you pass. Sverify can also write a plan as Spark SQL.

`node.refresh(engine="spark")`
:::

::::

:::: {.svl-grid .svl-grid-3 .svl-coming-row}

::: {.svl-engine}
### Snowflake {.svl-name}

Sverify writes a plan as Snowflake SQL, which you run in your account
([engines and installs](engines.md)).

`node.to_sql("snowflake")`
:::

::: {.svl-engine .svl-coming}
### Fabric Warehouse [After 1.0]{.svl-tag} {.svl-name}

Planned: reading T-SQL as the Fabric Warehouse computes it
([#3016](https://github.com/AlexanderNenninger/sverify/issues/3016)).
:::

::::

### Connect it to your tools {.svl-eyebrow}

:::: {.svl-grid .svl-grid-4}

::: {.svl-row}
[dbt](how-to-dbt.md){.svl-row-name}

sverify-dbt checks the data tests and model contracts of dbt-duckdb, dbt-spark and dbt-snowflake projects.
:::

::: {.svl-row}
[GitHub Action](action-check.md){.svl-row-name}

Runs `sverify check` and uploads its findings to code scanning as SARIF.
:::

::: {.svl-row}
[Docker](image.md){.svl-row-name}

A Dockerfile for an image with sverify and its checker, which you build yourself.
:::

::: {.svl-row}
[OpenLineage](how-to-openlineage.md){.svl-row-name}

With `lineage=`, a refresh sends run events for each node. Sverify also reads the events that upstream jobs sent.
:::

::::

:::::

::::: {.svl-section .svl-evidence}

::: {.svl-evidence-text}
## What "proved" means {.svl-h}

A proved guarantee holds for every input that meets the contract's requirements. The
proof follows from theorems that a proof assistant has checked.

When sverify runs a transform, it first checks the requirements on the data, or
proves them from the table's metadata. SQL that you run yourself doesn't check them.

The proof assumes two things. The first is that sverify's own code is correct.
Theorems cover part of that code, and tests alone cover the step that writes the
engine's SQL or Polars calls. The second is that the engine computes what sverify's
model of it says. That model comes from [engine facts](../engines/README.md),
observations of each engine recorded with their evidence.
:::

::: {.svl-evidence-links}

::: {.svl-row}
[Read the proved theorems](proved-theorems.md){.svl-row-name .svl-arrow}

Theorems about contracts, composition, runtime errors, incremental views and table
formats.
:::

::: {.svl-row}
[See what each proof relies on](trusted-base.md){.svl-row-name .svl-arrow}

Each step from `verify()` to a theorem, and whether a proof, a test or nothing
checks it.
:::

::: {.svl-row}
[Look up engine facts and upstream bugs](upstream/bugs/){.svl-row-name .svl-arrow}

<!-- sverify:bugs --> upstream bugs and spec gaps, and <!-- sverify:facts -->
engine facts, each with its evidence.
:::

:::

:::::

::::: {.svl-section #install}

## Install {.svl-h}

```bash
pip install 'sverify[duckdb]'
```

With uv, run `uv add 'sverify[duckdb]'`. The extra `sverify[all]` adds Polars,
Spark (which needs Java 17 or 21), Delta Lake and Iceberg, among others. Snowflake
is a separate extra. Wheels exist for Python 3.12 and later, on
Linux and on Macs with Apple silicon. On Windows, use WSL2.
[Install](how-to-install.md) lists the extras and platforms.

[Get started](getting-started.md){.svl-button}

:::::

```{=html}
<footer class="svl-footer">
<a href="license.html">MPL-2.0</a>
<a href="https://github.com/AlexanderNenninger/sverify">GitHub</a>
<a href="https://pypi.org/project/sverify/">PyPI</a>
<a href="skills.html">Skills for coding agents</a>
<a href="llms.txt">llms.txt</a>
</footer>
```

::::::

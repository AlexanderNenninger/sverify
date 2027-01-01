<!-- The docs site's landing page. Its copy and layout are here: Quarto divs with
the classes of python/assets/landing.css. python/scripts/ci/docs_pages.py fills
the HTML comments named "sverify:" plus a name (the contract, what the checker
derives, the verdict and the ledgers' counts) from
docs/landing_example.py and the ledgers. It points each link
at the site's page where the site has one (upstream/bugs/ at its ledgers), else
at GitHub. -->

```{=html}
<link rel="stylesheet" href="assets/landing.css">
```

:::::: {.column-screen-inset .svl}

::::: {.svl-hero}

# Prove a data pipeline's contracts before it runs. {.svl-title}

::: {.svl-lede}
Write what a transform requires of its inputs and promises of its output.
Sverify proves the promise for every input, or says why it can't, with a row
that breaks it where its search finds one. Then it runs the checked plan on
DuckDB, Polars or Spark.
:::

::: {.svl-actions}
[Get started](getting-started.md){.svl-button}
[`pip install 'sverify[duckdb]'`](#install){.svl-install-link}
:::

::: {.svl-small}
Sverify is a working prototype: its proofs, checker and code still need a human
audit. [How this project is built](how-this-is-built.md)
:::

:::::

::::: {.svl-example}

## One transform, checked before any data runs {.svl-eyebrow}

:::: {.svl-panels}

::: {.svl-panel}
[1]{.svl-step} The contract

<!-- sverify:contract -->
:::

::: {.svl-panel}
[2]{.svl-step} The plan, with what the checker derives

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
[3]{.svl-step} The verdict

<!-- sverify:verdict -->
:::

::::

::: {.svl-small}
The verdict is `big_orders.report.details()`, after `orders.pipe(big_orders)`
refused the transform. A test checks it against the checker.
[Contracts](how-to-contracts.md)
:::

:::::

::::: {.svl-section}

## Three ways in {.svl-h}

::: {.svl-intro}
Each uses the same proof: in Python while you write a pipeline, on the command
line in CI, or over a dbt project's tests.
:::

:::: {.svl-grid}

::: {.svl-card}
### Python [sverify]{.svl-pkg} {.svl-card-title}

Decorate a transform with its contract. Applying it proves it, and a refresh
runs it, in full or from the changes alone.

```python
node = source.pipe(transform)
# proved here, before any data runs,
# or refused with a report as above
node.refresh()
node.refresh(engine="polars")
```

[Getting started →](getting-started.md){.svl-more}
:::

::: {.svl-card}
### Command line [sverify check]{.svl-pkg} {.svl-card-title}

Prove every transform and node in a file without running it. The exit code
tells CI what happened.

```bash
sverify check pipelines/orders.py
# 0: proved, 1: not proved,
# 3: outside sverify's model
sverify check pipelines/orders.py \
  --format sarif
```

[The command line →](how-to-command-line.md#command-line){.svl-more}
:::

::: {.svl-card}
### dbt [sverify-dbt]{.svl-pkg} {.svl-card-title}

Check a compiled dbt project. A test proved before the models run can leave
dbt build.

```bash
dbt compile --full-refresh
sverify-dbt check . --selectors
dbt build \
  --exclude selector:sverify_proved
```

[Checking a dbt project →](how-to-dbt.md){.svl-more}
:::

::::

:::::

::::: {.svl-section}

## Where it runs {.svl-h}

:::: {.svl-grid .svl-grid-3}

::: {.svl-engine}
### [DuckDB](engine-duckdb.md) {.svl-name}

Runs plans and holds sverify's tables. Sverify also writes the plan as DuckDB SQL.

`engine="duckdb"`
:::

::: {.svl-engine}
### [Polars](engine-polars.md) {.svl-name}

On its streaming engine.

`engine="polars"`
:::

::: {.svl-engine}
### [Spark](engine-spark.md) {.svl-name}

Spark 4, or a Spark session you pass. Sverify also writes Spark SQL.

`engine="spark"`
:::

::::

:::: {.svl-grid .svl-grid-3 .svl-coming-row}

::: {.svl-engine .svl-coming}
### Snowflake {.svl-name}

Runs the SQL sverify writes ([engines](engines.md)). Private plugins use the
same API.
:::

::: {.svl-engine .svl-coming}
### Fabric Warehouse [After 1.0]{.svl-tag} {.svl-name}

Reading T-SQL as the Fabric Warehouse computes it
([#3016](https://github.com/AlexanderNenninger/sverify/issues/3016)).
:::

::::

### Fits into {.svl-eyebrow}

:::: {.svl-grid .svl-grid-4}

::: {.svl-row}
[dbt](how-to-dbt.md){.svl-row-name}

sverify-dbt checks a dbt-duckdb or dbt-spark project's data tests and model contracts.
:::

::: {.svl-row}
[GitHub Action](action-check.md){.svl-row-name}

Runs sverify check and uploads its findings to code scanning as SARIF.
:::

::: {.svl-row}
[Docker](image.md){.svl-row-name}

An image with sverify and its checker, built from `distribution/docker`.
:::

::: {.svl-row}
[OpenLineage](how-to-openlineage.md){.svl-row-name}

A run event for each refreshed node, and the events upstream jobs emitted.
:::

::::

:::::

::::: {.svl-section .svl-evidence}

::: {.svl-evidence-text}
## What proved means {.svl-h}

A proved promise holds on every input that meets the requires. It rests on a
machine-checked theorem about the plan, under the profile of the engine that
runs it.

The trusted base lists each step from `verify()` to that theorem and says what
checks it: the proof kernel, a test, or nothing yet. Where an engine differs
from the model, the ledgers record what it does and how that is known.
:::

::: {.svl-evidence-links}

::: {.svl-row}
[Proved theorems](proved-theorems.md){.svl-row-name .svl-arrow}

Contracts, composition, runtime errors, incremental views and table formats.
:::

::: {.svl-row}
[The trusted base](trusted-base.md){.svl-row-name .svl-arrow}

Each step from `verify()` to the theorem, and what checks it.
:::

::: {.svl-row}
[The ledgers](upstream/bugs/){.svl-row-name .svl-arrow}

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

Or `uv add 'sverify[duckdb]'`; `'sverify[all]'` brings every engine. Linux and
macOS, Python 3.12 and later; Windows through WSL2.
[Install](how-to-install.md) has the extras.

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

# Examples

The ten examples are now the steps of [Getting started](getting-started.md),
with the install and what sverify does around them:

1. [Prove a contract and run it](getting-started.md#1-prove-a-contract-and-run-it)
2. [Check a SQL query with `sv.verify`](getting-started.md#2-check-a-sql-query-with-svverify)
3. [Declare the preconditions a plan needs](getting-started.md#3-declare-the-preconditions-a-plan-needs)
4. [Run the same plan on Polars](getting-started.md#4-run-the-same-plan-on-polars)
5. [Compare doubles within the plan's bound](getting-started.md#5-compare-doubles-within-the-plans-bound)
6. [Keep a reproducible sink up to date](getting-started.md#6-keep-a-reproducible-sink-up-to-date)
7. [Check a plan under DuckDB's profile](getting-started.md#7-check-a-plan-under-duckdbs-profile)
8. [Check a plan under Substrait's semantics](getting-started.md#8-check-a-plan-under-substraits-semantics)
9. [Check a plan under Polars's profile](getting-started.md#9-check-a-plan-under-polarss-profile)
10. [Export a proved plan for any Substrait consumer](getting-started.md#10-export-a-proved-plan-for-any-substrait-consumer)

## One example per audience

Each audience has an example that CI runs from a checkout to a proved result:

| Audience | Example | CI job |
| --- | --- | --- |
| Data engineer | The tour, `docs/notebooks/01_duplicate_payments.py` to `08_dbt.py` | `notebooks`, and `dbt` for `08_dbt.py`; on a release, `notebooks-wheels` |
| Analytics engineer | The `shop` dbt project, checked by `sverify-dbt`, with its findings as SARIF on a release | `dbt`; on a release, the `dbt` combination of `packages` |
| Platform team | `docs/templates/pipelines`: `scripts/lake.py check --plans` proves every pipeline, exports each node with `Node.to_substrait` and proves the export again with `Report.from_substrait` | `template`; on a release, `template-wheel` |

# jaffle_shop in CI: the launch demo

Sverify-dbt checks [jaffle_shop](https://github.com/dbt-labs/jaffle_shop) in a
GitHub Action on each pull request
([#770](https://github.com/AlexanderNenninger/sverify/issues/770)). The
[check action](../../../distribution/github-action/README.md) uploads its findings to code
scanning as SARIF and lists the tests dbt may skip in the job summary. A later
`dbt build --exclude selector:sverify_proved` leaves those tests out.

The project is jaffle_shop at the commit [`measure.py`](../../scripts/measure.py)
pins. Its tests come from
[`jaffle_shop_no_range.yml`](../../scripts/measure_overlays/jaffle_shop_no_range.yml),
the source assumptions of the
[measurement](../../../docs/dbt-measurements.md#jaffle_shop-with-source-assumptions)
without the range stopgap. Sverify-dbt proves 16 of its 36 tests, 14 of jaffle_shop's own 20. dbt skips those 16 and runs the other 20. `customers` and `orders` sum amounts that no test bounds, and dbt doesn't check that the sums stay finite. Their 6 proved tests read no sum, so they hold whatever the sums give.

The directory holds what the demo's repository adds to jaffle_shop:

- [`check.yml`](check.yml), its `.github/workflows/check.yml`, whose `uses:`
  line names the action at a release tag
  ([Versions and pinning](../../../docs/action-check.md#versions-and-pinning));
- [`profiles.yml`](profiles.yml), a DuckDB profile at its root.

jaffle_shop's seeds declare no column types. The overlay gives them, with
`full_refresh: true`: dbt then makes each seed's table anew in every build, so
the tests of the models that read it may be skipped
([materializations](../../../docs/dbt-reference.md#materializations)). The
release that `check.yml` pins reads the types from dbt's catalog, so the
workflow loads the seeds with `dbt seed` and writes the catalog with
`dbt docs generate` before the action runs. The action's `dbt compile` keeps
the catalog.

The `dbt-demo` job of the [Wheels workflow](../../../.github/workflows/wheels.yml)
runs the demo from that run's wheels: on releases, on its schedules and when
started by hand. It asserts the measured count of skipped tests, then runs dbt
on the rest and on the skipped tests.

The findings name a model's file and no line until source spans exist
([#2314](https://github.com/AlexanderNenninger/sverify/issues/2314)).
The job summary lists the tests dbt may skip.

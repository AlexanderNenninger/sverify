# Distribution

Sverify reaches its users through these channels. Each one is in the
directory named here.

- PyPI: `sverify` is built from [`python/`](../python/pyproject.toml), the
  engine packages `sverify-duckdb`, `sverify-polars` and `sverify-spark` from
  [`engines/<engine>/`](../engines), and `sverify-dbt` from
  [`dbt/`](../dbt/README.md). The Wheels workflow
  ([`wheels.yml`](../.github/workflows/wheels.yml)) builds them and publishes
  them on a `v*` tag.
- The container image: [`docker/`](docker/Dockerfile), sverify with the
  `delta`, `iceberg` and `duckdb` extras on a slim Python. The Wheels
  workflow's `image` job builds and checks it, and no registry publishes it
  yet ([the image's page](../docs/image.md)).
- The GitHub Action: [`github-action/`](github-action/README.md), which runs
  `sverify check` on a pull request and uploads its findings to code scanning.
  Workflows use it as
  `AlexanderNenninger/sverify/distribution/github-action@<tag>`
  ([the action's page](../docs/action-check.md)).
- The pre-commit hook: `sverify-check`, in
  [`.pre-commit-hooks.yaml`](../.pre-commit-hooks.yaml) at the repository's
  root, the one place pre-commit reads it
  ([how-to](../docs/how-to-command-line.md#in-pre-commit)).
- conda-forge: planned, as `conda/` here once a submission is decided
  ([#2913](https://github.com/AlexanderNenninger/sverify/issues/2913)).

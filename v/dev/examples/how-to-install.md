# Install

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

[The README](https://github.com/AlexanderNenninger/sverify/blob/main/python/README.md#install) has the short form.


# Extras

`pip install sverify` verifies Ibis expressions without an engine. An engine's extra adds SQL (queries and conditions written as SQL, and `report.to_sql`) and the engine's own semantics, such as `semantics="duckdb"`. Without one, they raise [EngineMissingError](../reference/errors.EngineMissingError.md#sverify.errors.EngineMissingError), which names the extra to install. An ODCS contract's rules are SQL conditions, so [sverify.odcs.read](../reference/odcs.read.md#sverify.odcs.read) works in the plain install, and verifying with its conditions needs `sverify[duckdb]`.

| Group | Extra | Adds |
|----|----|----|
| Engines | `duckdb` | DuckDB, which runs plans and holds tables, and its SQL |
|  | `polars` | Polars, and DuckDB with it: set `SVERIFY_ENGINE=polars` or [name the engine](how-to-engines-and-sql.md#engines-and-sql) |
|  | `spark` | Spark and its SQL; needs Java 17 or 21 |
|  | `snowflake` | Snowflake's SQL dialect and profile, and its connector |
| Data input and output | `delta` | Delta Lake sources and sinks |
|  | `iceberg` | Iceberg sources and sinks |
| Integrations | `odcs` | ODCS contracts as YAML (JSON needs no extra) |
|  | `openlineage` | the OpenLineage client, for `sverify.openlineage` |
| Development | `testing` | Hypothesis and pytest, for `sverify.testing` |
| Secrets | `secrets-aws`, `secrets-gcp`, `secrets-azure`, `secrets-keychain` | one secret backend each ([Credentials](how-to-credentials.md)) |

`all` installs every extra except `snowflake` and the secret backends ([`pyproject.toml`](https://github.com/AlexanderNenninger/sverify/blob/main/python/pyproject.toml)).

The engine extras install the engine packages with their runtimes. Without `spark`, `report.to_sql("spark")` raises an error that names the extra. [Engines and installs](../design/engines.md#installing) says what each engine package does without its runtime.


# Platforms

Wheels bundle the checker as a small native binary. They exist for Linux (x86_64, aarch64) and macOS (arm64), on Python 3.12 and later.

On other platforms, such as Windows or an Intel Mac, the sdist's build stops with a message. You have two options:

- Use WSL2 or a Linux container.
- Set `SVERIFY_BUILD_FROM_SOURCE=1` to build from source. This needs [elan](https://github.com/leanprover/elan) and starts a full `lake build` of every generated Lean module. That takes minutes and can load every core.

If you already have a built checker, set `SVERIFY_PREBUILT_CHECKER=<path to substrait-check>`. An editable install then links it.


# Container image

[distribution/docker/Dockerfile](https://github.com/AlexanderNenninger/sverify/blob/main/distribution/docker/Dockerfile) builds an image with sverify and the `delta`, `iceberg` and `duckdb` extras. No registry publishes it yet ([\#770](https://github.com/AlexanderNenninger/sverify/issues/770)). [The container image](../ci/image.md) describes the image, how to build it and how to run `check` in it.


# Nightly builds

Each night, when [main](../reference/cli.main.md#sverify.cli.main) has changed, the [`nightly` pre-release](https://github.com/AlexanderNenninger/sverify/releases/tag/nightly) gets new wheels. They are versioned `<next minor>.dev<commits>+g<sha>`, so they sort after the latest release. They are not on PyPI. Install one with uv or pip:

``` bash
# skip: installs software on the reader's machine
uv add "sverify[duckdb]>=0.11.0.dev0" --find-links https://github.com/AlexanderNenninger/sverify/releases/expanded_assets/nightly
pip install --pre "sverify[duckdb]" --find-links https://github.com/AlexanderNenninger/sverify/releases/expanded_assets/nightly
```

`uv add` records the version but drops the `--find-links` page. Add the page to your `pyproject.toml`, and `uv lock --upgrade-package sverify` then moves to the latest nightly:

``` toml
[tool.uv]
find-links = ["https://github.com/AlexanderNenninger/sverify/releases/expanded_assets/nightly"]
```

Each build's wheels stay on the release for 30 days. With `--find-links`, the installer reads every build on the page and picks the newest. To pin one build for those 30 days, install its wheel by URL. Copy the URL from the release page:

``` bash
# skip: installs software on the reader's machine
pip install "sverify @ https://github.com/AlexanderNenninger/sverify/releases/download/nightly/sverify-<version>-py3-none-<platform>.whl"
```

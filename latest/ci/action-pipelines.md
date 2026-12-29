# Template actions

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

[The pipelines template](https://github.com/AlexanderNenninger/sverify/blob/v0.13.0/docs/templates/pipelines/README.md) holds two composite actions in its `.github/actions/` folder, `setup` and [store](../reference/engines.EnginePlugin.md#sverify.engines.EnginePlugin.store). Its workflows call them as `./.github/actions/setup` and `./.github/actions/store`. They are part of the template and are not published on their own: use the template, or copy the folders into your repository.


# setup

`setup` takes no inputs. It installs Python 3.12 with pip's cache keyed on `requirements.txt`, then runs `pip install -r requirements.txt`. The requirements name `sverify[delta,duckdb]>=0.10.0`.

The [check action](action-check.md) runs after it in the template's `check` workflow, whose `python-version: "3.12"` and `extras: delta,duckdb` must match `setup` and `requirements.txt`: change them together.


# store

[store](../reference/engines.EnginePlugin.md#sverify.engines.EnginePlugin.store) opens the stage's tables for a workflow that reads or writes them. It does three things:

1.  Checks out the `data` branch into `_data/`, creating the branch on first use. The branch holds the catalog sites, and with `store: repository` the tables too.
2.  For `s3`, `gcs` and `azure`, logs in through OIDC, so the job holds short-lived credentials and no long-lived key. `minio` logs in through Tailscale and OpenBao, and `r2` uses a stored key.
3.  Sets `SVERIFY_LAKE` to the stage's tables for the steps after it, and gives the same path as the output `lake`.


## Inputs

| Input | Required | Default | Description |
|----|----|----|----|
| [stage](../reference/errors.MemoryLimitError.md#sverify.errors.MemoryLimitError.stage) | yes |  | `production` or `staging/pr-<n>` |
| [store](../reference/engines.EnginePlugin.md#sverify.engines.EnginePlugin.store) |  | `repository` | `repository`, `s3`, `r2`, `gcs`, `azure` or `minio` (vars.SVERIFY_STORE) |
| `bucket` |  | empty | For enterprise: the lake's root, such as s3://my-lake/pipelines (vars.SVERIFY_BUCKET) |


## Outputs

| Output | Description                  |
|--------|------------------------------|
| `lake` | Where the stage's tables are |


## What each store reads

The login steps read their settings from the job's environment, which the template's `lake.yml` fills from the repository's variables and secrets.

| [store](../reference/engines.EnginePlugin.md#sverify.engines.EnginePlugin.store) | Login | Environment it reads |
|----|----|----|
| `repository` | none: the tables sit on the `data` branch in `_data/` | none |
| `s3` | `aws-actions/configure-aws-credentials` | `SVERIFY_AWS_ROLE`, `AWS_REGION` |
| `gcs` | `google-github-actions/auth` | `SVERIFY_GCP_PROVIDER`, `SVERIFY_GCP_SERVICE_ACCOUNT` |
| `azure` | `azure/login`, then `AZURE_USE_AZURE_CLI=true` for delta-rs | `AZURE_CLIENT_ID`, `AZURE_TENANT_ID` |
| `minio` | Tailscale, then keys from OpenBao, short-lived where its secrets engine mints them | `TS_OAUTH_CLIENT_ID`, `TS_OAUTH_SECRET`, `TS_TAGS`, `OPENBAO_ADDR`, `OPENBAO_ROLE`, `OPENBAO_SECRETS`, `AWS_ENDPOINT_URL` |
| `r2` | none: R2 has no OIDC federation, so the job holds a stored key | `AWS_ENDPOINT_URL` |

For `minio` and `r2`, `AWS_ENDPOINT_URL` is required, `AWS_REGION` defaults to `auto`, and an `http://` endpoint sets `AWS_ALLOW_HTTP`. Outside `repository`, `bucket` is required and the lake is `<bucket>/<stage>`.

The OIDC logins need the job's permission `id-token: write`. [The enterprise guide](https://github.com/AlexanderNenninger/sverify/blob/v0.13.0/docs/templates/pipelines/docs/for-enterprise.md) has each store's setup, the two variables `SVERIFY_STORE` and `SVERIFY_BUCKET`, and the roles of each stage.


# Where next

- [The pipelines template](https://github.com/AlexanderNenninger/sverify/blob/v0.13.0/docs/templates/pipelines/README.md) shows the workflows that use both.
- [The enterprise guide](https://github.com/AlexanderNenninger/sverify/blob/v0.13.0/docs/templates/pipelines/docs/for-enterprise.md) sets up the cloud stores.

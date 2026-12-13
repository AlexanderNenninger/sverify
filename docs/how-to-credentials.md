# Credentials

A pipeline names its credentials and holds no value.
The store's default chain comes first. With no options, delta-rs finds
environment variables, `~/.aws` profiles, instance or pod roles, or the
short-lived keys a CI job got through OIDC. The
[pipeline template](templates/pipelines/docs/for-enterprise.md) sets up
those OIDC keys. On S3, delta-rs builds the
[AWS SDK's credential provider chain](https://docs.aws.amazon.com/sdk-for-rust/latest/dg/credproviders.html)
([delta-rs's `resolve_credentials`](https://github.com/delta-io/delta-rs/blob/python-v1.6.6/crates/aws/src/credentials.rs#L267-L268)).

Where a credential has to be fetched, a `sverify.io.Secret` says where it
lives:

| Reference | Where |
|---|---|
| `env:NAME`, `env:PREFIX_*` | environment variables; the prefix form gives fields |
| `file:/run/secrets/lake` | a file: its text, a JSON object, or `KEY=value` lines |
| `bao:kv/pipelines/lake#token` | OpenBao's KV store (`vault:` for Vault) |
| `aws-sm:prod/lake` | AWS Secrets Manager (`sverify[secrets-aws]`) |
| `gcp-sm:projects/p/secrets/lake` | Google Secret Manager (`sverify[secrets-gcp]`) |
| `azure-kv:my-vault/lake` | Azure Key Vault (`sverify[secrets-azure]`) |
| `keychain:service/account` | the OS keychain, for local runs (`sverify[secrets-keychain]`) |

## Naming credentials in the configuration

A bare name such as `"lake"` is looked up in `[tool.sverify.secrets]` of the
project's `pyproject.toml`, or in the TOML file `SVERIFY_SECRETS` names.
Names the configuration does not list are environment variables:
`flight-token` reads `FLIGHT_TOKEN`. The configuration also says how OpenBao is reached, and
what each credential may read and write:

```toml
[tool.sverify.secrets.bao]
address = "https://bao.example.ts.net:8200"
auth = "jwt"                  # the GitHub Actions OIDC token; "token" reads BAO_TOKEN
role = "pipelines-production"

[tool.sverify.secrets.names]
eurostat = "env:EUROSTAT_TOKEN"
lake = { ref = "bao:kv/pipelines/production", writes = ["s3://lake/production/"] }
```

## Passing names to sources and sinks

Sources, sinks and catalogs take the names:

- `Storage(credentials="lake")` for a table's object store. The secret's
  fields are delta-rs options.
- A `Secret` as one option's value.
- `FlightSource(..., credentials="flight-token")`.
- `Lineage(url, api_key=Secret("env:LINEAGE_TOKEN"))`.
- `credentials=` on `from_query`, `from_frame`, `from_files` and
  `sink_from`, whose function reads the value with `Secret(name).value()`.
- An Iceberg catalog, as
  `load_catalog("lake", **Storage({"token": Secret("bao:kv/rest#token")}).options())`.

A token crosses the network encrypted. Sverify refuses to send the secrets
backend's token or `Lineage`'s API key over `http://`, and a `FlightSource`'s
token over `grpc://`, to a host other than this machine
(`sverify.errors.SecretError`); `https://` and `grpc+tls://` carry them. Inside
a private network, `SVERIFY_ALLOW_CLEARTEXT=1` lifts the refusal
([Environment variables](how-to-command-line.md#environment-variables)).

Sverify stores the name and reads the value when a table is opened.
`repr`, reports, contract records, exports, logs and errors show the name.
[A test](../python/tests/test_secret_leaks.py) plants sentinel values in
every source and sink type and greps every output for them.

Sverify keeps answers from OpenBao, the cloud secret managers and the
keychain in memory for `cache_seconds` (60 by default), so a refresh that
opens many tables asks once. Environment variables and files are read every
time. `cache_seconds = 0` in `[tool.sverify.secrets]` keeps no answer, and
`Resolver.clear()` forgets those kept
([`Resolver`](../python/src/sverify/io/_secrets.py)).

## Listing the credentials each node uses

Each refresh entry lists the credentials its node used, by name, for
reading or writing (`StageRefresh.credentials`, `"credentials"` in
`Refresh.to_json`). `node.credentials()` lists them before any run. For a
source or sink of your own, the list holds what it declares in
`credentials=`: secret names, or a `Storage`, whose `reads=` and `writes=`
give the scope. Sverify doesn't see what your code opens.

`sverify check` prints them and warns in two cases:

- `[scope]` when a source lies outside what its credential may read, or a
  sink outside what it may write (`Storage(reads=[...], writes=[...])`, or
  the configuration's `reads` and `writes`).
- `[inline_credentials]` when options hold values, or a URI holds them in
  its userinfo (`s3://key:secret@bucket`).

Where nothing is declared, an AWS session in the options reports its own
scope when `boto3` is installed (`sverify[secrets-aws]`). The session is
`AWS_ACCESS_KEY_ID` and `AWS_SECRET_ACCESS_KEY`, with `AWS_SESSION_TOKEN`
for an assumed role. Sverify asks STS who the session is. It then reads the
`GetObject` and `PutObject` grants of that role's or user's policies, once
per credential.

Some policies leave the scope unknown: a `Deny`, a condition, a
`NotAction`, `NotResource` or a pattern that is not a prefix. So does a
session that cannot read its own policies. Session policies, permissions
boundaries and bucket policies are not in the identity's policies, so the
scope is what the identity's policies grant. A session policy or boundary
can narrow the session below that scope, and a bucket policy can widen it,
so neither `in_scope` value is a guarantee. Other stores (GCS, Azure, a
vended catalog credential) report nothing yet and need `reads=` and
`writes=`.

Every URI sverify writes into a structured field it records, reports,
exports or sends is written without userinfo, query string or fragment.
That covers a sink's `location`, `started`, `credentials[].location`, the
ODCS `physicalName` and the OpenLineage namespace. `Lineage(trace=True)`
also sends a stack trace, which can hold another library's text
([OpenLineage events](how-to-openlineage.md#events)).

A source's cursor (`Source.restore`) is stored in clear in the sink's
table, so the cursor must not be a credential.

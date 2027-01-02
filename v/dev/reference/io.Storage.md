## io.Storage


Options for the object store that holds the tables (credentials, region,


Usage

``` python
io.Storage(
    options=None, *, credentials=None, reads=None, writes=None, name=None
)
```


endpoint), given once and passed to every source and sink that needs them: `DeltaSource(uri, storage_options=s3)`.

Credentials go by name: `credentials="lake"` (or a reference such as `"bao:kv/pipelines/lake"`) is a [Secret](io.Secret.md#sverify.io.Secret) whose fields are options, read when a table is opened; an option's value can be a [Secret](io.Secret.md#sverify.io.Secret) too. Without credentials the store's default chain applies (environment variables, `~/.aws` profiles, instance or pod roles, the OIDC login of a CI job), which is what a pipeline should prefer. [options](io.Storage.md#sverify.io.Storage.options) can also be a function returning a fresh mapping, called every time a table is opened, so a long-running job can renew an expiring token. sverify keeps no value, and `repr` shows option and credential names only.

[reads](io.Storage.md#sverify.io.Storage.reads) and [writes](io.Storage.md#sverify.io.Storage.writes) declare what the credential may touch, as URI prefixes; a named credential's configuration can declare them instead ([Resolver](io.Resolver.md#sverify.io.Resolver)). `sverify check` warns about a sink outside [writes](io.Storage.md#sverify.io.Storage.writes) and a source outside [reads](io.Storage.md#sverify.io.Storage.reads) and [writes](io.Storage.md#sverify.io.Storage.writes).

The options are delta-rs's (`deltalake`'s `storage_options`), such as `AWS_REGION`, `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, `AWS_SESSION_TOKEN`, `GOOGLE_SERVICE_ACCOUNT` or `AZURE_STORAGE_ACCOUNT_NAME`. A source or sink of your own can take a [Storage](io.Storage.md#sverify.io.Storage) too and call [options()](io.Storage.md#sverify.io.Storage.options), and so can an Iceberg catalog: `load_catalog("lake", **Storage({"token": Secret("bao:kv/rest#token")}).options())`.


## Parameters


`options: Mapping[str, Any] | Callable[[], Mapping[str, str]] | None = None`  
The options, values or [Secret](io.Secret.md#sverify.io.Secret)s, or a function returning them. Default: none.

`credentials: str | Secret | None = None`  
A secret whose fields are options, by name or reference. Default: none, the store's default chain.

`reads: Sequence[str] | None = None`  
URI prefixes the credentials may read. Default: the configuration's for a named credential, else unknown.

`writes: Sequence[str] | None = None`  
URI prefixes the credentials may write. Default: likewise.

`name: str | None = None`  
The credential's name in reports when [credentials](Node.credentials.md#sverify.Node.credentials) is not given, such as the CI role's. Default: "default chain".


## Attributes


`credentials`  
The secret whose fields are options, or None.


## Examples

``` python
from sverify.io import DeltaSink, DeltaSource, Secret, Storage

s3 = Storage(
    {"AWS_REGION": "eu-central-1", "AWS_SECRET_ACCESS_KEY": Secret("env:LAKE_KEY")},
    writes=["s3://lake/marts/"],
)
lake = Storage(credentials="lake")   # [tool.sverify.secrets.names] lake = ...
orders = DeltaSource("s3://lake/orders", storage_options=lake)
sink = DeltaSink("s3://lake/marts/paid", storage_options=s3)
```


## Attributes

| Name | Description |
|----|----|
| [label](#label) | The credential's name in reports: [credentials](Node.credentials.md#sverify.Node.credentials), [name](io.Secret.md#sverify.io.Secret.name), the |
| [reads](#reads) | The prefixes the credentials may read, if known. |
| [writes](#writes) | The prefixes the credentials may write, if known. |

------------------------------------------------------------------------


#### label


The credential's name in reports: [credentials](Node.credentials.md#sverify.Node.credentials), [name](io.Secret.md#sverify.io.Secret.name), the


`label: str`


function's name, or "default chain".


------------------------------------------------------------------------


#### reads


The prefixes the credentials may read, if known.


`reads: tuple[str, …] | None`


------------------------------------------------------------------------


#### writes


The prefixes the credentials may write, if known.


`writes: tuple[str, …] | None`


## Methods

| Name | Description |
|----|----|
| [options()](#options) | The options now: the credentials' fields, then the mapping (or |
| [secrets()](#secrets) | The secrets the options name: [credentials](Node.credentials.md#sverify.Node.credentials), then the [Secret](io.Secret.md#sverify.io.Secret) |

------------------------------------------------------------------------


#### options()


The options now: the credentials' fields, then the mapping (or


Usage

``` python
options()
```


what the function returns), with every [Secret](io.Secret.md#sverify.io.Secret) read.


##### Returns


`dict[str, str]`  
A new dict of options.


##### Raises


`SecretError`  
A secret cannot be read.


------------------------------------------------------------------------


#### secrets()


The secrets the options name: [credentials](Node.credentials.md#sverify.Node.credentials), then the [Secret](io.Secret.md#sverify.io.Secret)


Usage

``` python
secrets()
```


values in the order given (none for a function).

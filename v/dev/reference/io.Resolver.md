## io.Resolver


Looks secrets up: which backend reads each scheme, what each bare


Usage

``` python
io.Resolver(
    names=None,
    *,
    default="env",
    backends=None,
    cache_seconds=60.0,
)
```


name stands for, and the scope of each credential.

The default resolver comes from configuration: the TOML file `SVERIFY_SECRETS` names, else the `[tool.sverify.secrets]` table of the nearest `pyproject.toml` (from the working directory up to the repository's root), else none.

``` toml
[tool.sverify.secrets]
default = "env"            # the backend that reads bare names

[tool.sverify.secrets.bao]  # options of a backend, by scheme
address = "https://bao.example.ts.net:8200"
auth = "jwt"
role = "pipelines-production"

[tool.sverify.secrets.names]
eurostat = "env:EUROSTAT_TOKEN"
lake = { ref = "bao:kv/pipelines/production", writes = ["s3://lake/production/"] }
```

A name's [reads](io.Storage.md#sverify.io.Storage.reads) and [writes](io.Storage.md#sverify.io.Storage.writes) are the URI prefixes its credential may read and write; `Storage(credentials=name)` takes them, and `sverify check` warns about a source or sink outside them.

Remote backends' answers are kept for [cache_seconds](io.Resolver.md#sverify.io.Resolver.cache_seconds) (default 60), so a refresh that opens many tables asks once; environment variables and files are read every time.


## Parameters


`names: Mapping[str, Any] | None = None`  
Bare names, mapped to references or to tables with [ref](io.Secret.md#sverify.io.Secret.ref), [reads](io.Storage.md#sverify.io.Storage.reads) and [writes](io.Storage.md#sverify.io.Storage.writes).

`default: str = ``"env"`  
The scheme that reads bare names not in `names`. Default "env".

`backends: Mapping[str, Any] | None = None`  
Backends by scheme: options for a built-in one, or an object with `get(path)`. An object under a scheme of its own serves the bare names, as the [default](io.Resolver.md#sverify.io.Resolver.default); references name the built-in schemes only.

`cache_seconds: float = ``60.0`  
How long remote answers are kept. 0 keeps none.


## Attributes

| Name | Description |
|----|----|
| [cache_seconds](#cache_seconds) | How long remote answers are kept, in seconds. |
| [default](#default) | The scheme that reads bare names not in `names`. |

------------------------------------------------------------------------


#### cache_seconds


How long remote answers are kept, in seconds.


`cache_seconds=cache_seconds`


------------------------------------------------------------------------


#### default


The scheme that reads bare names not in `names`.


`default=default`


## Methods

| Name | Description |
|----|----|
| [clear()](#clear) | Forget the remote answers kept. |
| [fields()](#fields) | The fields of a secret now (see [Secret.fields](io.Secret.md#sverify.io.Secret.fields)). |
| [from_config()](#from_config) | The resolver a configuration file describes. |
| [reference()](#reference) | The reference a secret or name stands for. |
| [scope()](#scope) | The prefixes a named credential may read and write, as configured: |
| [value()](#value) | The value of a secret now (see [Secret.value](io.Secret.md#sverify.io.Secret.value)). |

------------------------------------------------------------------------


#### clear()


Forget the remote answers kept.


Usage

``` python
clear()
```


------------------------------------------------------------------------


#### fields()


The fields of a secret now (see [Secret.fields](io.Secret.md#sverify.io.Secret.fields)).


Usage

``` python
fields(secret)
```


------------------------------------------------------------------------


#### from_config()


The resolver a configuration file describes.


Usage

``` python
from_config(path=None)
```


##### Parameters


`path: str | Path | None = None`  
A TOML file: its `[tool.sverify.secrets]` table, or the whole file if it has none. Default: `SVERIFY_SECRETS`, else the nearest `pyproject.toml`, else no configuration.


------------------------------------------------------------------------


#### reference()


The reference a secret or name stands for.


Usage

``` python
reference(secret)
```


------------------------------------------------------------------------


#### scope()


The prefixes a named credential may read and write, as configured:


Usage

``` python
scope(secret)
```


None where the configuration says nothing, empty where it allows nothing, as `Storage(reads=, writes=)` take them.


------------------------------------------------------------------------


#### value()


The value of a secret now (see [Secret.value](io.Secret.md#sverify.io.Secret.value)).


Usage

``` python
value(secret)
```

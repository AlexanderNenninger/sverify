## io.Secret


A secret, by reference: where its value lives, never the value.


Usage

``` python
io.Secret(ref)
```


A reference is `scheme:path`, with `#field` to pick one field of a secret that holds several:

| Reference | Where |
|----|----|
| `env:NAME` | the variable `NAME`; `env:PREFIX_*`: those with the prefix, as fields |
| `file:/run/secrets/token` | a file's text; a JSON object or `KEY=value` lines give fields |
| `bao:kv/pipelines/lake#token` | OpenBao's KV store (`vault:` for Vault, the same API) |
| `aws-sm:prod/lake#secret_key` | AWS Secrets Manager (`sverify[secrets-aws]`) |
| `gcp-sm:projects/p/secrets/lake` | Google Secret Manager (`sverify[secrets-gcp]`) |
| `azure-kv:my-vault/lake` | Azure Key Vault (`sverify[secrets-azure]`) |
| `keychain:service/account` | the OS keychain (`sverify[secrets-keychain]`) |

A bare name such as `"lake"` is looked up in the configuration ([Resolver](io.Resolver.md#sverify.io.Resolver)): its `names` table maps it to a reference, else the default backend reads it (by default the environment, `lake` as `LAKE`, `flight-token` as `FLIGHT_TOKEN`).

`repr` and `str` show the reference. The value is read when asked for, each time ([value](io.Secret.md#sverify.io.Secret.value), [fields](io.Secret.md#sverify.io.Secret.fields)), through the resolver [set_resolver](io.set_resolver.md#sverify.io.set_resolver) installed, by default the one the configuration describes.


## Parameters


`ref: str | Secret`  
A name or a reference.


## Raises


`SecretError`  
[ref](io.Secret.md#sverify.io.Secret.ref) is neither a name nor a reference. The message does not repeat it, in case it is a value given by mistake.


## Examples

``` python
import os
from sverify.io import Secret

os.environ["EXAMPLE_TOKEN"] = "test-value"
token = Secret("env:EXAMPLE_TOKEN")
print(token)          # env:EXAMPLE_TOKEN
assert token.value() == "test-value"
```


## Attributes

| Name | Description |
|----|----|
| [name](#name) | The reference, as reports show it. |
| [ref](#ref) | The name or reference. |

------------------------------------------------------------------------


#### name


The reference, as reports show it.


`name: str`


------------------------------------------------------------------------


#### ref


The name or reference.


`ref: str`


## Methods

| Name | Description |
|----|----|
| [fields()](#fields) | The secret's fields now, for a secret that holds several (a KV |
| [value()](#value) | The value now. |

------------------------------------------------------------------------


#### fields()


The secret's fields now, for a secret that holds several (a KV


Usage

``` python
fields(resolver=None)
```


entry, a JSON object, `env:PREFIX_*`).


##### Raises


`SecretError`  
The secret cannot be read, or holds one value.


------------------------------------------------------------------------


#### value()


The value now.


Usage

``` python
value(resolver=None)
```


##### Parameters


`resolver: Resolver | None = None`  
Where to look. Default: the installed one.


##### Returns


`str`  
The value, as a string.


##### Raises


`SecretError`  
The secret cannot be read, or it has several fields and the reference picks none.

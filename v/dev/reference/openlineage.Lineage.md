## openlineage.Lineage


Where a refresh sends its OpenLineage events: \`node.refresh(lineage=


Usage

``` python
openlineage.Lineage(
    target=None,
    *,
    namespace=None,
    api_key=None,
    timeout=5.0,
    plan=True,
    trace=False
)
```


Lineage(…))\`.


## Parameters


`target: Any = None`  
Where events go. None (the default) uses the OpenLineage client's own configuration (`openlineage.yml`, `OPENLINEAGE_URL`, `OPENLINEAGE__TRANSPORT__*`), which needs `sverify[openlineage]`; `"console"` prints one JSON line per event; an `http://` or `https://` URL posts to its `/api/v1/lineage` (Marquez, DataHub's OpenLineage endpoint); any other string or path appends JSON lines to that file. An object with an `emit(event: dict)` method (an OpenLineage client transport) is used as it is.

`namespace: str | None = None`  
The jobs' namespace. Default: `OPENLINEAGE_NAMESPACE`, else "default", the client's default.

`api_key: str | Secret | None = None`  
The bearer token for an HTTP target, by name or reference ([sverify.io.Secret](io.Secret.md#sverify.io.Secret), such as `"env:LINEAGE_TOKEN"`), read at each event; a plain string is the token itself. It goes over `https://`, or over `http://` to this machine only: plain `http://` to another host is refused, unless `SVERIFY_ALLOW_CLEARTEXT=1` says the network is private. Default: `OPENLINEAGE_API_KEY`.

`timeout: float = ``5.0`  
Seconds an HTTP target may take per event. Default 5.

`plan: bool = ``True`  
Whether the `sverify_contract` facet contains the verified plan exported to Substrait, which a downstream job needs to prove the contract again. Default True.

`trace: bool = ``False`  
Whether the FAIL event of a refresh that raised contains the Python stack trace, with the paths and source lines of your machine. Default False: the message names the exception's type, and gives its text only for sverify's own errors, since another library's text may name a bucket, an endpoint or a catalog URI.


`OPENLINEAGE_DISABLED=true` turns every target off. A target that fails warns ([LineageWarning](openlineage.LineageWarning.md#sverify.openlineage.LineageWarning)) and the refresh goes on.


## Attributes


`target`  
Where events go, as given.

`namespace`  
The jobs' namespace.

`disabled`  
Whether `OPENLINEAGE_DISABLED` turned every target off.


## Methods

| Name | Description |
|----|----|
| [emit()](#emit) | Send one event; a failure warns ([LineageWarning](openlineage.LineageWarning.md#sverify.openlineage.LineageWarning)). |

------------------------------------------------------------------------


#### emit()


Send one event; a failure warns ([LineageWarning](openlineage.LineageWarning.md#sverify.openlineage.LineageWarning)).


Usage

``` python
emit(event)
```

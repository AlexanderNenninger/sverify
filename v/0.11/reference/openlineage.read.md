## openlineage.read()


Read OpenLineage events: a JSON lines file (one event per line, as


Usage

``` python
openlineage.read(
    source,
    *,
    api_key=None,
    timeout=10.0,
)
```


the file transport and `Lineage(path)` write them), a JSON file holding one event or a list, the events themselves, or the events a Marquez server (or another with Marquez's API) has received, from its URL.


## Parameters


`source: str | Path | Iterable[Mapping[str, Any]]`  
The file, an `http://` or `https://` URL, or the events as dicts.

`api_key: str | Secret | None = None`  
With a URL, the bearer token, or a [sverify.io.Secret](io.Secret.md#sverify.io.Secret) naming it. Default: `OPENLINEAGE_API_KEY`.

`timeout: float = ``10.0`  
With a URL, seconds per request. Default 10.


## Returns


`Events`  
The [Events](openlineage.Events.md#sverify.openlineage.Events); for a URL, the newest 10000 events, oldest first (a

[LineageWarning](openlineage.LineageWarning.md#sverify.openlineage.LineageWarning) where more exist).

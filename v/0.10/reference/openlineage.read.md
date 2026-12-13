## openlineage.read()


Read OpenLineage events: a JSON lines file (one event per line, as


Usage

``` python
openlineage.read(source)
```


the file transport and `Lineage(path)` write them), a JSON file holding one event or a list, or the events themselves.


## Parameters


`source: str | Path | Iterable[Mapping[str, Any]]`  
The file, or the events as dicts.


## Returns


`Events`  
The [Events](openlineage.Events.md#sverify.openlineage.Events).

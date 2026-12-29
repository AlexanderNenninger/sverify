## openlineage.marquez()


A dataset as a Marquez server (or another server with Marquez's


Usage

``` python
openlineage.marquez(
    url,
    namespace,
    name,
    *,
    api_key=None,
    timeout=10.0,
)
```


API) has it: its fields, its facets as of its current version, and the run that wrote that version.


## Parameters


`url: str`  
The server, such as `http://localhost:5000`.

`namespace: str`  
The dataset's namespace.

`name: str`  
The dataset's name.

`api_key: str | Secret | None = None`  
The bearer token, or a [sverify.io.Secret](io.Secret.md#sverify.io.Secret) naming it. Default: `OPENLINEAGE_API_KEY`.

`timeout: float = ``10.0`  
Seconds per request. Default 10.


## Returns


`Upstream`  
An [Upstream](openlineage.Upstream.md#sverify.openlineage.Upstream), verified on demand like one from events.

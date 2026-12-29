## io.CredentialUse


One credential a node uses: its name, never a value.


Usage

``` python
io.CredentialUse(
    table,
    credential,
    access,
    location=None,
    in_scope=None,
)
```


## Attributes


`table: str`  
The source's or sink's name.

`credential: str`  
The credential's name or reference ([sverify.io.Secret](io.Secret.md#sverify.io.Secret)), "default chain" for what the store finds itself, or "inline values" for options given as values.

`access: Access`  
"read" or "write".

`location: str | None`  
Where: the table's URI, a catalog identifier or a server.

`in_scope: bool | None`  
Whether [location](io.Stored.md#sverify.io.Stored.location) lies inside what the credential may read or write (`Storage(reads=, writes=)`), or None when that is not known.


## Methods

| Name | Description |
|----|----|
| [to_dict()](#to_dict) | The use as JSON values. |

------------------------------------------------------------------------


#### to_dict()


The use as JSON values.


Usage

``` python
to_dict()
```

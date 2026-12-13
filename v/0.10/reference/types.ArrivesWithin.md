## types.ArrivesWithin


Rows arrive at most `lateness` late on `col` (see [arrives_within](arrives_within.md#sverify.arrives_within)).


Usage

``` python
types.ArrivesWithin(
    col,
    lateness,
)
```


## Attributes


`col: str`  
The time column, a timestamp.

`lateness: timedelta`  
How far behind the latest `col` seen a changed row may be.

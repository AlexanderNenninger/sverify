## types.DatasetKind


A kind of check on a dataset as a whole, which sverify does not prove:


Usage

``` python
types.DatasetKind(
    code,
    name,
    examples,
)
```


its conditions hold on each row.


## Attributes


`code: str`  
The reason code a reader records (`Unread.kind`, sverify-dbt's `TestResult.reason`), on which a tool can leave the check to the data tool that runs it.

`name: str`  
The kind, as the refusal names it.

`examples: str`  
The checks of this kind.


## Methods

| Name | Description |
|----|----|
| [refusal()](#refusal) | The refusal of a check of this kind. |

------------------------------------------------------------------------


#### refusal()


The refusal of a check of this kind.


Usage

``` python
refusal()
```

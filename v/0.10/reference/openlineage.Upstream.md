## openlineage.Upstream


A dataset as upstream jobs' events describe it ([Events.dataset](openlineage.Events.md#sverify.openlineage.Events.dataset)).


Usage

``` python
openlineage.Upstream(
    namespace,
    name,
    fields=list(),
    version=None,
    producer=dict(),
    contract=None,
    assertions=list(),
    _requires=None,
    _report=None,
    _why=None
)
```


## Attributes


`namespace: str`  
The dataset's namespace.

`name: str`  
The dataset's name.

`fields: list[dict[str, Any]]`  
The [schema](Node.schema.md#sverify.Node.schema) facet's fields, as the events have them.

`version: str | None`  
The `version` facet's `datasetVersion`, if any.

`producer: dict[str, str]`  
The job of the last run that wrote it (`namespace/name`), its run id and the `producer` URI.

`contract: dict[str, Any] | None`  
Its `sverify_contract` facet, if a sverify job wrote it.

`assertions: list[Assertion]`  
Checks other jobs ran on it (`dataQualityAssertions`), and the claims of a `sverify_contract` facet that sverify did not prove again: checked evidence, never proof.


## Attributes

| Name | Description |
|----|----|
| [requires](#requires) | The postconditions of the `sverify_contract` facet that sverify |
| [schema](#schema) | The [schema](Node.schema.md#sverify.Node.schema) facet as an Ibis schema: DuckDB's and Spark's type |
| [verified](#verified) | Whether sverify proved the `sverify_contract` facet's contract |
| [why](#why) | Why the facet's contract counts as evidence only, or None if it |

------------------------------------------------------------------------


#### requires


The postconditions of the `sverify_contract` facet that sverify


`requires: list[Condition]`


proves again, as conditions for a downstream transform's [requires](ContractedTransform.md#sverify.ContractedTransform.requires): SQL conditions, `sv.unique` and `sv.max_rows`. Empty when the facet is absent or not verified.


------------------------------------------------------------------------


#### schema


The [schema](Node.schema.md#sverify.Node.schema) facet as an Ibis schema: DuckDB's and Spark's type


`schema: ibis.Schema`


names, and Ibis's own; a type none of them reads is `unknown`.


------------------------------------------------------------------------


#### verified


Whether sverify proved the `sverify_contract` facet's contract


`verified: bool`


again: the facet carries its plan exported to Substrait, the checker proves the plan's postconditions (`sv.Report.from_substrait`), and the export is the plan the facet names.


------------------------------------------------------------------------


#### why


Why the facet's contract counts as evidence only, or None if it


`why: str | None`


is verified (or there is no facet).

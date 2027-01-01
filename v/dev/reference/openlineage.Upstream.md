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
    _assertions=list(),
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
The [version](types.Reading.md#sverify.types.Reading.version) facet's `datasetVersion`, if any.

`producer: dict[str, str]`  
The job of the last run that wrote it (`namespace/name`), its run id and the `producer` URI.

`contract: dict[str, Any] | None`  
Its `sverify_contract` facet, if a sverify job wrote it.


## Attributes

| Name | Description |
|----|----|
| [assertions](#assertions) | Checks other jobs ran on the dataset (`dataQualityAssertions`), and |
| [requires](#requires) | The postconditions of the `sverify_contract` facet that sverify |
| [schema](#schema) | The [schema](Node.schema.md#sverify.Node.schema) facet as an Ibis schema. A warehouse's dataset, by its |
| [verified](#verified) | Whether sverify proved the `sverify_contract` facet's contract |
| [why](#why) | Why the facet's contract counts as evidence only, or None if it |

------------------------------------------------------------------------


#### assertions


Checks other jobs ran on the dataset (`dataQualityAssertions`), and


`assertions: list[Assertion]`


the claims of a `sverify_contract` facet that sverify did not prove again: checked evidence, never proof. Reading it proves the facet's plan again, as [requires](ContractedTransform.md#sverify.ContractedTransform.requires) does (#3134).


------------------------------------------------------------------------


#### requires


The postconditions of the `sverify_contract` facet that sverify


`requires: list[Condition]`


proves again, as conditions for a downstream transform's [requires](ContractedTransform.md#sverify.ContractedTransform.requires): SQL conditions, `sv.unique` and `sv.max_rows`. The checker proves each of the exported plan as the facet writes it, a SQL condition over [schema](Node.schema.md#sverify.Node.schema); one it does not prove is an assertion (#3127). Empty when the facet is absent or not verified.


------------------------------------------------------------------------


#### schema


The [schema](Node.schema.md#sverify.Node.schema) facet as an Ibis schema. A warehouse's dataset, by its


`schema: ibis.Schema`


namespace's scheme (`bigquery`, `snowflake://…`, `postgres://…`), has its type names read as the warehouse's Ibis backend reads them, so BigQuery's `INTEGER` is int64 (#3127); any other dataset's are read as Spark's, DuckDB's or Ibis's. A type none of them reads is `unknown`, and so is a Snowflake `NUMBER` without its precision and scale.


------------------------------------------------------------------------


#### verified


Whether sverify proved the `sverify_contract` facet's contract


`verified: bool`


again: the facet contains its plan exported to Substrait, and the checker proves the plan's postconditions (`sv.Report.from_substrait`). The facet's [plan](io.Stored.md#sverify.io.Stored.plan) digest names the plan as the sink's contract record has it, which the export does not reproduce, so [requires](ContractedTransform.md#sverify.ContractedTransform.requires) proves each claim of the export itself.


------------------------------------------------------------------------


#### why


Why the facet's contract counts as evidence only, or None if it


`why: str | None`


is verified (or there is no facet).

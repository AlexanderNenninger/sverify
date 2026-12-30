## engines.parts.PartsState


A weighted table held as parts of Parquet files.


Usage

``` python
engines.parts.PartsState(
    parts, schema, backend, *, plan=None, consolidated=False, base=False
)
```


## Attributes


`parts`  
The parts; the table is their sum.

`schema: pa.Schema`  
The table's Arrow schema, with [WEIGHT](engines.parts.WEIGHT.md#sverify.engines.parts.WEIGHT) where it has one.

`backend: pa.Schema`  
The engine that wrote them.

`plan: pa.Schema`  
The merge plan that adds the parts up.

`consolidated`  
Whether the parts are added up already (one part, equal rows once, no zero weight).

`base`  
Whether the first part is an added-up state that the others came after.


## Methods

| Name | Description |
|----|----|
| [consolidate()](#consolidate) | Adds the parts up by the merge plan, into one part (in place). |
| [needs_compaction()](#needs_compaction) | The parts are added up when they are many, or when the rows added |
| [negative_parts()](#negative_parts) | The parts that hold a negative weight. |
| [positive()](#positive) | Every weight of every part is positive, so the weights of equal |
| [range()](#range) | The least and the greatest weight over the parts. |
| [raw()](#raw) | The union of the parts as they lie, in the state's columns. |
| [retyped()](#retyped) | These plain rows with the types of [schema](Node.schema.md#sverify.Node.schema), which has the same columns. |
| [view()](#view) | The table as a frame over its files (added up first). |

------------------------------------------------------------------------


#### consolidate()


Adds the parts up by the merge plan, into one part (in place).


Usage

``` python
consolidate()
```


------------------------------------------------------------------------


#### needs_compaction()


The parts are added up when they are many, or when the rows added


Usage

``` python
needs_compaction()
```


since the base are as many as the base holds.


------------------------------------------------------------------------


#### negative_parts()


The parts that hold a negative weight.


Usage

``` python
negative_parts()
```


------------------------------------------------------------------------


#### positive()


Every weight of every part is positive, so the weights of equal


Usage

``` python
positive()
```


rows add up to a positive weight.


------------------------------------------------------------------------


#### range()


The least and the greatest weight over the parts.


Usage

``` python
range()
```


------------------------------------------------------------------------


#### raw()


The union of the parts as they lie, in the state's columns.


Usage

``` python
raw()
```


------------------------------------------------------------------------


#### retyped()


These plain rows with the types of [schema](Node.schema.md#sverify.Node.schema), which has the same columns.


Usage

``` python
retyped(schema)
```


------------------------------------------------------------------------


#### view()


The table as a frame over its files (added up first).


Usage

``` python
view(*_)
```

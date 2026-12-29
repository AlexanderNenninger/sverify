## ContractedTransform


A transformation with a contract; see [transform](transform.md#sverify.transform).


Usage

``` python
ContractedTransform(
    fn,
    *,
    requires=None,
    ensures=(),
    on_unproved="error",
    check_requires=True,
    check_engine=None,
    semantics=None,
    on_inferred="error",
    on_violation=None,
    schemas=None
)
```


Call it like the function it wraps. Called on Ibis tables, it returns the same Ibis expression, after proving the contract. Called on sources (`sverify.io`) or nodes, it returns a [sverify.Node](Node.md#sverify.Node), whose contract is checked when it is built. It keeps the wrapped function's name and docstring.


## Attributes


`name: str`  
The wrapped function's name; also the name of the nodes it builds.


## Attributes

| Name | Description |
|----|----|
| [check_engine](#check_engine) | The engine the preconditions are checked on, or None for the |
| [on_inferred](#on_inferred) | What an inferred precondition does (`transform(on_inferred=)`). |
| [on_violation](#on_violation) | What a refresh does with a batch of a source that breaks this |
| [report](#report) | The [Report](Report.md#sverify.Report) of the proof of the postconditions in the last call, |
| [requires](#requires) | The preconditions, by parameter name. |
| [schemas](#schemas) | The input schemas the decorator declares (`transform(schemas=)`), |
| [semantics](#semantics) | The profile the contract is proved under (`transform(semantics=)`); |
| [signature](#signature) | The wrapped function's signature. |

------------------------------------------------------------------------


#### check_engine


The engine the preconditions are checked on, or None for the


`check_engine=check_engine`


run's (`transform(check_engine=)`).


------------------------------------------------------------------------


#### on_inferred


What an inferred precondition does (`transform(on_inferred=)`).


`on_inferred=on_inferred`


------------------------------------------------------------------------


#### on_violation


What a refresh does with a batch of a source that breaks this


`on_violation: Policy | None = on_violation`


transform's preconditions; None: the source's setting.


------------------------------------------------------------------------


#### report


The [Report](Report.md#sverify.Report) of the proof of the postconditions in the last call,


`report: Report | None = None`


or None before the first call: the report of this transform, as a node's [report](Node.report.md#sverify.Node.report) is the node's.


------------------------------------------------------------------------


#### requires


The preconditions, by parameter name.


`requires: dict[str, Sequence[Condition]] = requires_by_input(requires, list(self.signature.parameters), ``"parameter", TypeError)`


------------------------------------------------------------------------


#### schemas


The input schemas the decorator declares (`transform(schemas=)`),


`schemas: dict[str, ibis.Schema] | None = _declared_schemas(fn, schemas)`


by parameter name; None when it declares none. `sverify check` proves the contract on them when the file never applies it.


------------------------------------------------------------------------


#### semantics


The profile the contract is proved under (`transform(semantics=)`);


`semantics=None if semantics is None else _checked_semantics(semantics)`


None: inferred from each body's `sv.sql` steps, as [verify](verify.md#sverify.verify) infers it.


------------------------------------------------------------------------


#### signature


The wrapped function's signature.


`signature=inspect.signature(fn)`


## Methods

| Name | Description |
|----|----|
| [__call__()](#__call__) | Build the result and prove the contract. |
| [to_substrait()](#to_substrait) | The verified plan of the last call, with its contract as |
| [verify()](#verify) | Prove the contract for the input schemas, and return the report |

------------------------------------------------------------------------


#### \_\_call\_\_()


Build the result and prove the contract.


Usage

``` python
__call__(*args, **kwargs)
```


When an input is a source (`sverify.io`) or a node, the result is a [sverify.Node](Node.md#sverify.Node). The contract is checked then, on placeholder tables with the inputs' schemas: the postconditions are proved, and a precondition on another node's result must follow from what that node guarantees. Preconditions on sources are checked on the data when the node is refreshed, and then on every batch.

Otherwise the result is the Ibis expression the wrapped function returns. Inputs bound to a backend have their preconditions checked on the data (or proved from table metadata); results of other contracted transformations have them proved from those transformations' guarantees. Then the postconditions are proved.


##### Parameters


`*args`  
The wrapped function's positional arguments: Ibis tables, or sources and nodes (not a mix of both).

`**kwargs`  
The wrapped function's keyword arguments, likewise.


##### Returns


`Any`  
A [sverify.Node](Node.md#sverify.Node) if an input is a source or a node, else the Ibis

table expression the wrapped function returns.


##### Raises


`PreconditionError`  
A bound input's data violates a precondition.

`CompositionError`  
A precondition on another contracted transformation's result does not follow from its guarantees.

`VerificationError`  
A postcondition, or the absence of runtime errors, could not be proved (with `on_unproved="error"`, or with `"check"` when the result is neither bound nor a node).

`PostconditionError`  
With `on_unproved="check"`, an unproved postcondition fails on the output data of a bound result. A node's are checked at every refresh instead ([sverify.Node.refresh](Node.refresh.md#sverify.Node.refresh)).

`TypeError`  
Sources or nodes are mixed with Ibis tables.

`ValueError`  
The node would read two tables of the same name.


------------------------------------------------------------------------


#### to_substrait()


The verified plan of the last call, with its contract as


Usage

``` python
to_substrait(format="json", *, shims="apply")
```


metadata: [Report.to_substrait](Report.to_substrait.md#sverify.Report.to_substrait) of [report](Node.report.md#sverify.Node.report). A call proves the contract for its inputs' schemas, so call the transform first, on tables, sources or nodes; [Node.to_substrait](Node.to_substrait.md#sverify.Node.to_substrait) exports a node.


##### Parameters


`format: Literal[``"json", `<span class="st">`"binary"``]`</span>` = ``"json"`  
`"json"` (protobuf JSON, a string) or `"binary"` (the serialized `substrait.Plan`).

`shims: Literal[``"apply", `<span class="st">`"annotate"``, ``"refuse"``]`</span>` = ``"apply"`  
What to do at a spec gap the proof depends on (see [Report.to_substrait](Report.to_substrait.md#sverify.Report.to_substrait)).


##### Returns


`str | bytes`  
The plan, as protobuf JSON or bytes.


##### Raises


`sverify.errors.ExportError`  
The transform has not been called yet, its report is not proved, or the plan has no conforming Substrait form that keeps the proof.


------------------------------------------------------------------------


#### verify()


Prove the contract for the input schemas, and return the report


Usage

``` python
verify(*inputs, tables=None, counterexamples=None, **named)
```


without raising and without reading data.

`doubled.verify(tables={"orders": schema})` is `doubled(orders)` on an unbound table of that schema: the postconditions are proved, the needed preconditions inferred, and the report kept in [report](Node.report.md#sverify.Node.report). An unproved contract does not raise [VerificationError](errors.VerificationError.md#sverify.errors.VerificationError), a bound table stands for its schema (its data is not read, so [requires](ContractedTransform.md#sverify.ContractedTransform.requires) is not checked on it), and `on_unproved` does not apply. An editor, a test or a CI step reads the report ([Report.verdict](Report.verdict.md#sverify.Report.verdict), [Report.needs](Report.needs.md#sverify.Report.needs)). With no input, it proves the contract for the schemas the transform declares (`transform(schemas=)`), as `sverify check` does.


##### Parameters


`*inputs: Any`  
The inputs, positionally: Ibis tables, `ibis.Schema`s, or mappings from column name to type (`{"id": "int64"}`).

`tables: Mapping[str, Any] | None = None`  
The inputs by parameter name, likewise, as `sv.verify` and `sv.sql` take theirs (#4942). An input may be named `counterexamples` or [tables](types.Counterexample.md#sverify.types.Counterexample.tables).

`counterexamples: int | None = None`  
Inputs tried per unproved postcondition for one that breaks it (`sverify.counterexample`); 0 skips the search. Default: `default_counterexamples()`, as a call uses.


##### Returns


`Report`  
The [Report](Report.md#sverify.Report) of the proof.


##### Raises


`TypeError`  
An input is given by keyword (pass `tables=`), the inputs do not match the function's parameters, one is no table or schema (a source or a node: check the transform on its [schema](Node.schema.md#sverify.Node.schema) instead), or, with no input, one has neither a declared schema nor a default.

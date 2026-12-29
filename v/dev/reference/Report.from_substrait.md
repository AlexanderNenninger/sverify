## Report.from_substrait()


Read a plan [to_substrait](Node.to_substrait.md#sverify.Node.to_substrait) exported, and prove its contract again


Usage

``` python
Report.from_substrait(data)
```


with the checker.

The plan goes to the checker as it was exported, pinned options, shims and all, with the preconditions and postconditions it carries; the report says what the checker proves of it now. For an export of a verified plan, the verdict is [PROVED](Verdict.md#sverify.Verdict.PROVED) again, with the same postconditions.


## Parameters


`data: str | bytes | Mapping[str, Any]`  
The export: protobuf JSON (a string or its dict) or bytes.


## Returns


`Report`  
A [Report](Report.md#sverify.Report) of the plan: its postconditions with their status,

the runtime errors the checker cannot rule out, the facts on

each output column and the options the proof depends on. Facts

are in Lean's notation, and nothing is known of the Ibis types.


## Raises


`ValueError`  
The plan carries no sverify contract, declares a function under another extension than [to_substrait](Node.to_substrait.md#sverify.Node.to_substrait) does, or the checker rejects it.

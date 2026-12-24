## Report.check_inputs()


Check the tables of `con` against the schema the plan was verified


Usage

``` python
Report.check_inputs(
    con,
    engine=None,
)
```


for (`_check_schema`), the preconditions ([requires](ContractedTransform.md#sverify.ContractedTransform.requires), the inferred bounds among them) and the issues assumed not to occur ([assumed](types.Issue.md#sverify.types.Issue.assumed)), before anything runs: a batch that breaks one is refused before the run, with the schema difference or the precondition as the message.

With an [engine](io.Stored.md#sverify.io.Stored.engine), each table's conditions run there, as one plan the checker wrote (`condition_query`): a result that is not TRUE, or a plan that raises, is a violation, and a condition the engine's writer refuses refuses the check. Without one, Ibis counts on the table's own backend. The assumed issues are checked by a plan of their own (`_check_assumed`), on [engine](io.Stored.md#sverify.io.Stored.engine) or the connection's.


## Parameters


`con: Connection`  
The connection holding the tables.

`engine: str | None = None`  
The engine to check the conditions on.


## Raises


`PreconditionError`  
A precondition or an assumed `SUM` does not hold on the data.

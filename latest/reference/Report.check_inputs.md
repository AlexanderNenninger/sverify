## Report.check_inputs()


Check the tables of `con` against the schema the plan was verified


Usage

``` python
Report.check_inputs(
    con,
    engine=None,
)
```


for (`refuse_schema`), the preconditions ([requires](ContractedTransform.md#sverify.ContractedTransform.requires), the inferred bounds among them) and the issues assumed not to occur ([assumed](types.Issue.md#sverify.types.Issue.assumed)), before anything runs: a batch that breaks one is refused before the run, with the schema difference or the precondition as the message.

Each table's conditions run on [engine](io.Stored.md#sverify.io.Stored.engine), or on the connection's engine (`con.engine`) without one, as plans: a result that is not TRUE, or a plan that raises, is a violation, and a condition the engine's writer refuses refuses the check. The assumed issues are checked by a plan of their own (`_check_assumed`), on the same engine.


## Parameters


`con: Connection`  
The connection holding the tables.

`engine: str | None = None`  
The engine to check the conditions on. Default None, the connection's.


Each condition reads the table's columns in the order the plan was verified for, whatever their order in `con`: a positional condition, `t[0]`, reads the column it was proved about.


## Raises


`ValueError`  
The report has no plan (it was read back from JSON), so neither the schema nor the preconditions can be checked.

`PreconditionError`  
A precondition or an assumed `SUM` does not hold on the data, or the report holds no check for one.

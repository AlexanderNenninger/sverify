## types.Needed


A precondition a proof needs that [requires](ContractedTransform.md#sverify.ContractedTransform.requires) does not state: a bound


Usage

``` python
types.Needed(
    table, column, op, value, sql, label, code, issue, condition=None, text=""
)
```


on one input column. [Report.needs](Report.needs.md#sverify.Report.needs) lists those the proof needs (`on_inferred="error"` does not assume them), [Issue.needs](types.Issue.md#sverify.types.Issue.needs) those that rule out one runtime error, and [Postcondition.needs](types.Postcondition.md#sverify.types.Postcondition.needs) those under which an unproved postcondition is proved.


## Parameter Attributes


`table: str`  
The input table, or `sverify_context` for a bound on an unbound parameter or the clock.

`column: str | None`  
The input column it is on.

`op: str | None`  
`>=`, `>`, `<=`, `<`, `<>` or `IS NOT NULL`; None if it is none of these.

`value: str | None`  
The bound, as a SQL literal (`9000000000000000000`, `TIMESTAMP '2000-01-01 00:00:00'`); None for `IS NOT NULL`.

`sql: str`  
The whole condition as DuckDB's SQL, NULL passing where the column is nullable: `"qty" IS NULL OR "qty" < 9000000000000000000`.

`label: str`  
The condition as `str(report)` lists it: `(_.qty < 9 * 10**18)`, or `_.qty.isnull() | (_.qty < 9 * 10**18)` where [sql](types.Needed.md#sverify.types.Needed.sql) lets NULL pass.

`code: str`  
The condition as the Python a user writes in [requires](ContractedTransform.md#sverify.ContractedTransform.requires), for an editor's quick fix: `_.qty < 9 * 10**18`, `_.qty != 0`, `_.qty.notnull()`, each as `_.qty.isnull() | (...)` where `qty` may be NULL and [sql](types.Needed.md#sverify.types.Needed.sql) lets it pass. [sql](types.Needed.md#sverify.types.Needed.sql) is the form for a SQL contract.

`issue: Issue | None`  
The runtime error it rules out, and where; None where it rules out none (a suggestion for a postcondition) or is the [Issue](types.Issue.md#sverify.types.Issue)'s own.

`condition: Condition | None = None`  
The condition, ready for `requires=`: an Ibis deferred for an Ibis transform (`_.qty < 9 * 10**18`, or `_.qty.isnull() | (_.qty < 9 * 10**18)` where `qty` may be NULL, as the bound lets NULL pass), [sql](types.Needed.md#sverify.types.Needed.sql) for a SQL one or where the bound has no Ibis form (an Ibis transform reads SQL conditions too).

`text: str = ``""`  
The precondition in words: where it comes from, and the fixes.

## Report.notes


What the report notes about the result as a whole, as `str(report)`


`Report.notes: list[str]`


prints them in its "Notes:" block and [details()](Report.details.md#sverify.Report.details) after "note:": that rows may tie in an `ORDER BY` ([deterministic](types.Route.md#sverify.types.Route.deterministic) is False, [ties](types.Postcondition.md#sverify.types.Postcondition.ties) says which keys would help), that the proof holds for the `params` given only, and where the portable semantics reads the SQL differently from DuckDB (`dialect_differences`).

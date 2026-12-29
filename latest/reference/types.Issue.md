## types.Issue


Something that may go wrong when the transformation runs


Usage

``` python
types.Issue(
    kind,
    expr,
    error,
    hint=None,
    column=None,
    constant=False,
    under_and_or=False,
    _labels=(),
    shown=None,
    needs=list(),
    suggested_requires=dict(),
    unconfirmed=None,
    assumed=False,
    _rests_on=None,
    _pending=None
)
```


(`Rel.mayIssues_sound` in `analysis/Sverify/Analysis/Safety.lean`).


## Parameter Attributes


`kind: str`  
"division by zero", "overflow" (an integer result that does not fit its declared width, `MIN / -1`, …), "cast out of range", "negative exponent", "domain error", "SUM overflow" (a `SUM` leaving its type: 64 bits for integers, the result's precision for decimals), "overflow to infinity" (an operation on finite doubles, or their `SUM` or `AVG`, giving `±∞`), "non-ASCII text" or "invalid regular expression" (an operation on text the reference does not evaluate), "source_threshold" (a decision on DuckDB's `AVG` of integers, which DuckDB may take the other way, \#1735), or "a NULL result" (a postcondition that may be NULL, which a [needs](Report.needs.md#sverify.Report.needs) condition rules out; not an error).

`expr: str`  
The operation, in Lean's notation (`$i` is the operation's i-th input column).

`error: bool`  
True if a proof must rule it out. Every issue in `Report.issues` is one; "a NULL result" is not. A "SUM overflow" or an "overflow to infinity" is also checked on the data before the job runs, by a plan whose result is the verdict (`Report._check_assumed`), and the transformation's SQL raises too where an engine evaluates it.

`hint: str | None = None`  
For an overflow: the bound that would rule it out, as code to add to a contract, or why no bound on a column does (`infer_bounds`). None if there is nothing to suggest.

`column: str | None = None`  
For a "SUM overflow": the column the SUM adds up, named as in its hint (the base table's column where it is passed on unchanged). None if [expr](types.Issue.md#sverify.types.Issue.expr) is not a single column.

`constant: bool = ``False`  
The operation reads no column and raises: DuckDB evaluates such a constant when it plans the query, so the plan raises on any data, and no precondition rules it out (`CONSTANT_HINT`).

`under_and_or: bool = ``False`  
The operation sits inside an operand of an `AND` or `OR`, which evaluates both operands: a guard in the other operand does not keep it from raising. The report suggests a `CASE` (`AND_OR_HINT`).

`_labels: tuple[str, …] = ()`  
The preconditions that rule it out, as labels, where the inference found them (`infer_bounds` assumes them).

`shown: str | None = None`  
The operation in the user's terms: column names and the Ibis or SQL operator (`total // qty`, `sum(x)`); None where the plan does not say which columns [expr](types.Issue.md#sverify.types.Issue.expr) reads.

`needs: list[Needed] = list()`  
The preconditions that rule it out, one [Needed](types.Needed.md#sverify.types.Needed) each, where the inference found them: what [hint](types.Issue.md#sverify.types.Issue.hint) says to state in [requires](ContractedTransform.md#sverify.ContractedTransform.requires), as data. Empty where it found none.

`suggested_requires: dict[str, list[Condition]] = dict()`  
The preconditions per input table that [hint](types.Issue.md#sverify.types.Issue.hint) proposes, as code; a hint is shown only where a proof with them rules the issue out (`_confirm_hints`).

`unconfirmed: str | None = None`  
The hint to show instead where a proof does not confirm [hint](types.Issue.md#sverify.types.Issue.hint).

`assumed: bool = ``False`  
Assumed not to happen, and checked on the data while the job runs ([Issue.assumed](types.Issue.md#sverify.types.Issue.assumed) in `SubstraitLean/Issue.lean`, as the checker reports it): a `SUM` that may leave its type, or an operation on finite doubles that may give `±∞`.

`_rests_on: str | None = None`  
The kind of the assumed issue it happens only with (`"SUM overflow"`), as the checker reports it (`"rests_on"`, \#5642): the check of that issue covers it. None for any other.

`_pending: Any = None`  
The proofs that confirm the hints of a report's issues, which run when one of `_ADVICE` is first read (`Confirmation`).


## Attributes

| Name | Description |
|----|----|
| [assumption](#assumption) | For an issue in `Report.assumed`: what the report assumes of it, as |
| [message](#message) | The issue in words, as `str(report)` prints it after "may fail:": |
| [what](#what) | The column, or else the expression, a report names the issue by. |

------------------------------------------------------------------------


#### assumption


For an issue in `Report.assumed`: what the report assumes of it, as


`assumption: str`


`str(report)` prints it after "assumes:".


------------------------------------------------------------------------


#### message


The issue in words, as `str(report)` prints it after "may fail:":


`message: str`


its kind, the operation, what causes it where the kind does not say, and, for one the job also checks while it runs, that it does.


------------------------------------------------------------------------


#### what


The column, or else the expression, a report names the issue by.


`what: str`

## engines.UnsupportedError


Sverify refuses the input: the SQL lift or the Ibis producer cannot


Usage

``` python
engines.UnsupportedError(
    *args, construct=None, sql=None, issue=None, hint=None, why=None
)
```


read it, Lean's model does not cover it, or an engine or SQL dialect cannot run it. The message says which construct, and why.

The SQL lift, the Ibis producer, the SQL writer and the Polars translator raise subclasses of it, so `except sverify.errors.UnsupportedError` catches every refusal, whichever step made it. It is a `ValueError`.


## Attributes

| Name | Description |
|----|----|
| [construct](#construct) | The construct refused, as `"function md5"` for a function (its lower-case |
| [hint](#hint) | What to do instead, as the end of the message says it (a rewrite sverify |
| [issue](#issue) | The open issue whose work would lift the refusal, as its number (`866` for |
| [reads_clock](#reads_clock) | Whether the refused construct reads the clock, as `CURRENT_TIMESTAMP` |
| [sql](#sql) | The SQL fragment the SQL lift refused, as the lift writes it (shortened): the |
| [why](#why) | Why it is refused, in words, as the site that refused it says it: |

------------------------------------------------------------------------


#### construct


The construct refused, as `"function md5"` for a function (its lower-case


`construct=construct`


name as the user writes it) and otherwise the SQL keywords in upper case (`"WITH RECURSIVE"`, `"IS DISTINCT FROM"`); None where the refusal names none.


------------------------------------------------------------------------


#### hint


What to do instead, as the end of the message says it (a rewrite sverify


`hint=hint`


reads, the general exit, as writing the step in Ibis, or the reason a construct stays refused); None where the refusal gives none.


------------------------------------------------------------------------


#### issue


The open issue whose work would lift the refusal, as its number (`866` for


`issue=issue`


\#866); None where none does. The message may name it too, for the reader.


------------------------------------------------------------------------


#### reads_clock


Whether the refused construct reads the clock, as `CURRENT_TIMESTAMP`


`reads_clock: bool`


or `NOW()` do: its value differs on every run, and a constant for the run's time, written in its place, is read. `random()` and `uuid()` are refused too, but have no such constant.


------------------------------------------------------------------------


#### sql


The SQL fragment the SQL lift refused, as the lift writes it (shortened): the


`sql=sql`


innermost node being read, or the node a whole-query check found. None for the Ibis producer, and for a refusal about the query as a whole (its syntax, a clause).


------------------------------------------------------------------------


#### why


Why it is refused, in words, as the site that refused it says it:


`why=why if why is not None else str(args[0]) if args else ``""`


the message without its [hint](types.Issue.md#sverify.types.Issue.hint) (#4945). A reader that words a refusal its own way reads this, [hint](types.Issue.md#sverify.types.Issue.hint) and [construct](types.DialectDifference.md#sverify.types.DialectDifference.construct), never the message.

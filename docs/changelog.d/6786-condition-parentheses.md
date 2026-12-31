### A condition that Ibis runs or writes keeps its parentheses

Ibis leaves out the parentheses around some operands ([IB-31](upstream/bugs/IB-31.json)), so sverify checked another
condition than the one you wrote, and rows that break it could pass
([#6786](https://github.com/AlexanderNenninger/sverify/issues/6786)). `(~_.q) < _.q` was read as `NOT (q < q)`. The
conditions concerned have a `~` before an arithmetic operator or over `&` and `|`, a negated boolean left of `<` or
`>=`, or an `identical_to`, `isin` or `between` beside another comparison. They were wrong in a check on a table of your
own Ibis backend, in the rows a quarantine takes, and in the text that sinks, `sverify.odcs.export` and the OpenLineage
facet write. Checks of a plan on `sverify.connect()` were right.
A `DeltaSink` whose table stores such a constraint stops until you drop it, and one that delta-rs would store without
its parentheses ([DL-8](upstream/bugs/DL-8.json)) is refused.

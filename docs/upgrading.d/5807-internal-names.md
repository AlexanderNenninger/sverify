### Tables with a column named like one of sverify's own are computed again

An earlier release may have stored wrong rows for a node if

- its query outputs a column named `__sverify_file` or `__sverify_pos`
  ([#5801](https://github.com/AlexanderNenninger/sverify/issues/5801));
- it reads a Delta table that is partitioned by a column named `file`, which DuckDB read wrong
  (#5801), or was when the node last read it;
- a table it reads, a step of its query or its output has a column named `__lo`, `__hi`, `__olo`
  or `__ohi` ([#5807](https://github.com/AlexanderNenninger/sverify/issues/5807)), or named
  `__weight` ([#5870](https://github.com/AlexanderNenninger/sverify/issues/5870)).

The names count in any case, so `FILE` is one of them. The first refresh with this release computes
such a node again, also if its rows are right or another engine stored them. `started` in the
refresh's report says `sverify changed what this plan computes`, with the issue. The next refresh
resumes as usual.

Upgrade and refresh first if you want to rename such a column in a step of your query. Afterwards
nothing shows the old name. If you have renamed it already, run `refresh(audit=True)` once, which
raises `AuditError` if the stored rows differ.

The refresh stops with an error, and writes nothing, if a stored row isn't in the new result and
the source may have forgotten rows since, as a query with a cursor can. Write the node to a new
sink then, and keep the old table until you have compared the two
([Move a node to a new sink](how-to-time-buckets.md#move-a-node-to-a-new-sink)).

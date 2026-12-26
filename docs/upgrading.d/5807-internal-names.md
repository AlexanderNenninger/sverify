### Tables with a column named like one of sverify's own are computed again

The first refresh with this release computes a node again if its query

- outputs a column named `__sverify_file` or `__sverify_pos`
  ([#5801](https://github.com/AlexanderNenninger/sverify/issues/5801)), or
- reads a table with a column named `__lo`, `__hi`, `__olo` or `__ohi`, or outputs one
  ([#5807](https://github.com/AlexanderNenninger/sverify/issues/5807)),

in any case. An earlier release may have stored wrong rows for it. `started` in the refresh's
report says `sverify changed what this plan computes`, with the issue.

Sverify can't see two more cases in the plan. Run `refresh(audit=True)` once for a node if

- a step of its query gives a column one of those four names, and the query's output doesn't have
  the name;
- DuckDB ran it, and it reads a Delta table that is partitioned by a column named `file` and has
  column mapping, or by one named `FILE`, or `File`, with column mapping or without.

If the audit raises `AuditError`, the stored rows differ and nothing was written. Write the node to
a new sink, and keep the old table until you've compared the two.

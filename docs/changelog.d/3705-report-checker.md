### The report names the checker behind its verdict

A report's JSON now records which `substrait-check` gave the verdict: its
`checker.sha256`, and `checker.source`, which is `env` for `SVERIFY_CHECKER`,
the distribution of an installed engine profile that names a checker, or
`bundled` for the wheel's own. A stored report or a CI artifact can be traced
to its checker, and no path is recorded
([#3705](https://github.com/AlexanderNenninger/sverify/issues/3705)).

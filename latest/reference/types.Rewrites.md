## types.Rewrites


What the checker rewrote in the plan, and whether a run took the rewrite:


Usage

``` python
types.Rewrites(
    rules,
    gate,
    runs,
    proposals=(),
)
```


[Report.rewrites](Report.rewrites.md#sverify.Report.rewrites).

A rewrite is taken by default exactly where its preconditions are checked on the data: [run](Report.run.md#sverify.Report.run) checks them, so it takes the rewrite; [to_sql](sql.to_sql.md#sverify.sql.to_sql) checks nothing, so it writes the plan as written. The checks that decide whether a run may take it are in `docs/optimizations.md`, "When an engine runs a rewrite".


## Parameter Attributes


`rules: tuple[str, …]`  
The rules of the rewrite the checker gives a run, by id such as `"distinct_key"`, in the order they first fired. Empty where [gate](types.Rewrites.md#sverify.types.Rewrites.gate) keeps the plan as written. [rules](types.Rewrites.md#sverify.types.Rewrites.rules) describes the rewrite, and [runs](types.Rewrites.md#sverify.types.Rewrites.runs) which runs took it.

`gate: RewriteGate | None`  
Why the plan stays as written where the checker gave no rewrite to run (`"no_rewrite"`, `"profile"`, `"rows"`, `"issues"`, `"guard_free"`, `"near"`, `"closed"`, `"reads"`, `"functions"` or `"written"`), or None where it gave one.

`runs: Mapping[str, RewriteRunReason]`  
Per engine, or `"to_sql"`, why its last run took the plan as written where the checker gave a rewrite: `"route"` (a route that does not rest on this report), `"unchecked"` (the run did not check the preconditions on its data), `"near"` (the verdict rests on doubles within a bound, and the rewrite or the plan leaves the reference at an option of this engine's table that not only doubles read), `"optimize"` (`run(optimize=False)`) or `"writer"` (the engine's writer refused the rewrite). An engine not in [runs](types.Rewrites.md#sverify.types.Rewrites.runs) took the rewrite.

`proposals: tuple[Proposal, …] = ()`  
The rewrites proposed by `sverify.proposers.propose_rewrite`, in call order, each with the checker's [verdict](Report.verdict.md#sverify.Report.verdict). A record only: a run's plan does not take a proposal yet (#2245), so [rules](types.Rewrites.md#sverify.types.Rewrites.rules) and [runs](types.Rewrites.md#sverify.types.Rewrites.runs) don't reflect them. Outside the 1.x promise, as `sverify.proposers` is (`docs/stability.md`), and left out of the printed form.

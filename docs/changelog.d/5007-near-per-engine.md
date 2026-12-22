### Each engine's own table decides whether it runs a rewrite

Where a verdict rests on doubles within a bound, the checker used to keep the
plan as written on every engine when any built-in engine's table left the
portable profile at an option the rewrite reads. Now each engine asks its own
table ([#5007](https://github.com/AlexanderNenninger/sverify/issues/5007)): an
engine whose table agrees runs the rewrite, and one whose table does not runs
the plan as written, with `"near"` in `report.rewrites.runs`. `Report.to_sql(optimize=True)`
asks the dialect's engine.

An engine sverify has no profile for now always runs the plan as written, also
where the verdict doesn't rest on doubles, and so does
`Report.to_sql(dialect, optimize=True)` for a dialect without a profile; both
took the rewrite before when the built-in engines' tables allowed it.

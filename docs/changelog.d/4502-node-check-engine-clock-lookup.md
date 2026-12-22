### Refreshes check postconditions where `check_engine` says; smaller node fixes

A refresh runs the data checks of a transform's unproved postconditions
(`on_unproved="check"`) on the engine the transform names with
`check_engine`, as a call does; they ran on the pipeline's engine (#4502). A
table condition such as `unique` on a table of your own Ibis backend now refuses
a named engine, as a row condition already did, where it ignored it. `Node.internal_plan` reads
`ibis.now()` and `ibis.today()` from the run's context, as verification does,
where it refused them. `Refresh["name"]` raises a `KeyError` that says so when
two nodes of the refresh share the name, where it returned the first.

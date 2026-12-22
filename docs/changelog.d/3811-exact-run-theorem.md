### A run on Polars names the theorem that covers it

Where a plan is on Polars's exact route and runs as written, with its
preconditions checked on the data, the translated route's line names
`ContractCheck.verified_polars_runs_exact` (and
`ContractCheck.keys_polars_runs_exact` for reported keys): the run is covered
end to end, on the reference's verdict, and it trusts that Polars runs the
plan the checker writes, as [trusted-base.md](trusted-base.md) states
([#3811](https://github.com/AlexanderNenninger/sverify/issues/3811)). The run
itself doesn't change: the same route, plan, class and evidence.

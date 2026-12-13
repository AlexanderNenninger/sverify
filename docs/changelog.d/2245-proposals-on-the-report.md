### Proposals recorded on the report

`sverify.proposers.propose_rewrite` now records each proposal it returns on the
report, in `Report.rewrites.proposals`, with the checker's verdict
([#2245](https://github.com/AlexanderNenninger/sverify/issues/2245)). The
report's JSON writes them under `rewrites.proposals` where there are any. The
record changes no plan a run takes, and it is outside the 1.x promise, as
`sverify.proposers` is ([stability](stability.md)).

### Rewrite proposers, confirmed by replay

An optimizer can now plug in as a proposer of the kind `"rewrite"`
(`sverify.proposers`, [#2245](https://github.com/AlexanderNenninger/sverify/issues/2245)).
It gets the transformation, the checker's rules, the request's keys and the
caller's statistics, and proposes a script of rules, each at a position in
the plan.
`sverify.proposers.propose_rewrite` runs one by name, and the checker
(`substrait-check --confirm`) replays the script and confirms it, or refuses
it with a reason. A confirmed rewrite refines the plan up to the order of rows
(`Rel.replay_sound`), and no plan sverify runs changes yet. The interface is
outside the 1.x promise ([stability](stability.md)).
`sverify.proposers.Verdict` is now `sverify.proposers.Confirmation`, so that it
is not confused with the report's `sverify.Verdict`.

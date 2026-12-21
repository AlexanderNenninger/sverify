### A refresh checks the contracts of the nodes it fuses

A refresh used to check only the contract of each node it writes or was asked for. A
node that is not written runs inside the next node's plan, and its contract went
unchecked: a pipeline whose middle node did not prove its `ensures` refreshed with
`status: proved`, and that node's plan reached the engine by no route. Every contract a
refresh computes is now held to the same rule, written or not: refused unless proved,
or run by the route `"unverified"` with `unverified=True` or `on_unproved="warn"`, which
names the transform. Its route to the engine and version range are checked as well,
and where the stage is stored, a rerun must reproduce the fused node's values exactly: a
fused double sum on an engine whose sums vary is refused, naming the node, until it is
written to a sink of its own. `sverify refresh` exits `not_proved` for such a
pipeline, as `sverify check` reports it. A precondition on a derived input that is not
proved now raises `UnverifiedRunError` rather than `ValueError`
([#4878](https://github.com/AlexanderNenninger/sverify/issues/4878)).

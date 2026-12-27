### The checker divides a decimal `AVG` for Polars

On Polars a decimal `AVG` is divided before it is scaled, so that its product stays within 128 bits. The checker proved
that of the plan it rewrote, and the Polars engine computed the same quotient on its own. The plan the checker writes for
Polars now holds the quotient, and the engine renders the checker's steps
([#5482](https://github.com/AlexanderNenninger/sverify/issues/5482)).

An average of a `DECIMAL` with 34 digits whose size passes about 8.5 · 10³³ in units of its last place now raises on
Polars, where the proof stops. It gave the value before. Averages of up to 33 digits aren't affected.
A refresh that computes such an average from its rows holds the node. A batch that takes a stored group's average past the
limit still stores the exact value, unless the refresh is audited, which holds the node.

The route to Polars lists that check (`Route.kept_checks`), and the same one for a product of decimals that may pass
2^126 - 1, about 8.5 · 10³⁷, in units of its last place. The run already stopped there, and its error now names the limit
instead of an overflow of the result type.

The manifest of an engine package may select the exactness decision `decimal_avg_divided_first`, and lists
`sverify_decimal_avg` in `functions.extra`. Such a plan then runs without its guards where the manifest's proofs count.

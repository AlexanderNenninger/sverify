### The checker divides a decimal `AVG` for Polars

On Polars a decimal `AVG` is divided before it is scaled, so that its product stays within 128 bits. The checker proved
that of the plan it rewrote, and the Polars engine computed the same quotient on its own. The plan the checker writes for
Polars now holds the quotient, and the engine renders the checker's steps
([#5482](https://github.com/AlexanderNenninger/sverify/issues/5482)).

An average of a `DECIMAL` with 34 digits whose size passes about 8.5 · 10³³ in units of its last place now raises on
Polars, where the proof stops. It gave the value before. Averages of up to 33 digits aren't affected.

The manifest of an engine package may select the exactness decision `decimal_avg_divided_first`, and lists
`sverify_decimal_avg` in `functions.extra`. Such a plan then runs without its guards where the manifest's proofs count.

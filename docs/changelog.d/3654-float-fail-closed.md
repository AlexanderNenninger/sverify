### A missing float fact gives no bound

An engine whose float facts are missing no longer gets an exact bound on its
elementary functions (`ln`, `log10`, `log2`, `log(b, x)`, the trigonometric
functions, `pow`, `atan2`)
([#3654](https://github.com/AlexanderNenninger/sverify/issues/3654)). The
checker's build now fails for an engine's rows or entry that leaves such a
function without a bound. An engine package from outside sverify must state
`sameLibm` in its `EngineProfile` rows and its `EngineEntry`, and give an
`elemUlps` entry for each function that isn't the reference's `libm`. Until it
does, its Lean sources don't compile. DuckDB, Polars and Spark report the same
bounds as before.

### Spark: a regular expression search matches as on the other engines

On Spark, a regular expression search (`regexp_matches`, Ibis's `re_search`) now uses the same rewrite as extract and replace. Before, `x$` matched `'x\n'` and `^.$` rejected a lone `'\r'`, following Java's rules instead of the portable ones ([#4491](https://github.com/AlexanderNenninger/sverify/issues/4491)).

A sink written on Spark by a build before this fix may hold such rows. The fix is recorded in the plan digest, so every stored sink, on every engine, recomputes once at its next refresh, which names #4491 as the reason. Sinks that may hold the only copy of their rows are the exception (#5136, #5137) ([#4991](https://github.com/AlexanderNenninger/sverify/issues/4991)).

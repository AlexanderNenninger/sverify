### Spark: a regular expression search matches as on the other engines

On Spark, a regular expression search (`regexp_matches`, Ibis's `re_search`) now uses the same rewrite as extract and replace. Before, `x$` matched `'x\n'` and `^.$` rejected a lone `'\r'`, following Java's rules instead of the portable ones ([#4491](https://github.com/AlexanderNenninger/sverify/issues/4491)).

A sink written on Spark by a build before this fix may hold such rows; its next refresh recomputes it once and names #4491 as the reason ([#4991](https://github.com/AlexanderNenninger/sverify/issues/4991)).

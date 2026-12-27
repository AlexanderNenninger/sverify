### Ibis: an unnested column has the type of its elements

After `t.unnest("a")`, the Ibis producer took the column for the list. An
unnested column is now read as a plain column of its elements' type
([#6110](https://github.com/AlexanderNenninger/sverify/issues/6110)):

- Arithmetic on unnested decimals (`u.a * u.a`, `u.a + 1`, `u.a * 0.1`) is
  exact and gives a decimal. It was computed in doubles under a `proved`
  verdict: the square of 1234567.89 was 1524157875019.0518 instead of
  1524157875019.0521.
- Comparing an unnested decimal with a constant or a column no longer stops
  with an `IbisTypeError`.
- On a `float32` element, `u.a * 0.1` and `u.a.sum()` are refused as on a
  `float32` column, and the refusal of `u.a * u.a` names a cast that works.

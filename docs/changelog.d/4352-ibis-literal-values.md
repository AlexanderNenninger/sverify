### Ibis comparisons with float constants, `substr` and slices as DuckDB reads them

([#4352](https://github.com/AlexanderNenninger/sverify/issues/4352))

- An integer compared with a float constant in fixed-point form
  (`9007199254740992.0`) is compared exactly, as DuckDB compares the DECIMAL
  Ibis writes: `2**53 + 1 == 9007199254740992.0` is false. A constant Ibis
  writes with an exponent (`1e-05`) is a double, also next to a decimal.
- `substr` from a start that is still negative after adding the length
  counts from the end again: `"hello".substr(-10, 3)` is `"ell"`.
- A slice bound that is a NULL constant is omitted. A slice start from a
  column is refused, since Ibis on DuckDB reads a NULL start as 0.
- Refused: `contains(NULL)` of an array (NULL on DuckDB), a cast of an array
  to integer elements that may not hold its elements (`array<int8>` from
  `array<int64>`), and `join(how="cross")` with predicates.

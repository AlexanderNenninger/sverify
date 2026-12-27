### Polars: a string aggregate is refused under `semantics="polars"`

Fixed: `semantics="polars"` proved the meaning of a plan with `string_agg` (Ibis `group_concat`, SQL `LISTAGG`), though Polars's own `str.join` over no values gives an empty string and the portable semantics gives NULL ([#6273](https://github.com/AlexanderNenninger/sverify/issues/6273)).

- `verify` under `semantics="polars"` now raises `UnsupportedError` for such a plan, grouped or over a window, and names the function. Verify it under `semantics="portable"`.
- A run on Polars under the portable semantics is unchanged: sverify's Polars engine still gives NULL there.

"""`pl.list`, the writer's `[a, b, …]`, and `pl.concat_list` beside it (#2540, ruling 372,
polars-list-constructor): NULL elements in first, middle and last place, one element,
doubles with NaN and -0.0, and elements that are lists (#4492, Y25), in a `select` and a
`group_by().agg()`, in-memory and streaming. Prints one line per case and function."""

import math

import polars as pl

CASES = {
    "int, no NULL": [1, 2, 3],
    "int, NULL first": [None, 2, 3],
    "int, NULL middle": [1, None, 3],
    "int, NULL last": [1, 2, None],
    "int, all NULL": [None, None],
    "int, one element": [7],
    "int, one NULL": [None],
    "double, NaN and -0.0": [math.nan, -0.0, 0.0, math.inf],
    "double, NULL and NaN": [None, math.nan, 1.5],
    "list of int": [[1, 2], [3]],
    "list of int, one element": [[1, 2]],
    "list of int, NULL, empty and [NULL]": [None, [], [None]],
}


def dtype_of(vals: list) -> pl.DataType | type[pl.DataType]:
    if any(isinstance(v, list) for v in vals):
        return pl.List(pl.Int64)
    return pl.Float64 if any(isinstance(v, float) for v in vals) else pl.Int64


for engine in ("in-memory", "streaming"):
    for name, vals in CASES.items():
        for f in (pl.list, pl.concat_list):
            dtype = dtype_of(vals)
            lits = f([pl.lit(v, dtype) for v in vals])
            sel = pl.DataFrame({"g": [1]}).lazy().select(lits.alias("l"))
            # Aggregated elements, as the quantile of several fractions writes them.
            cols = {f"c{i}": pl.Series(f"c{i}", [v], dtype) for i, v in enumerate(vals)}
            agg = (
                pl.DataFrame({"g": [1], **cols})
                .lazy()
                .group_by("g")
                .agg(f([pl.col(k).first() for k in cols]).alias("l"))
            )
            out = [q.collect(engine=engine) for q in (sel, agg)]
            print(
                f"{engine:9} {f.__name__:11} {name:36} select={out[0]['l'].to_list()} "
                f"agg={out[1]['l'].to_list()} dtype={out[0].schema['l']}"
            )

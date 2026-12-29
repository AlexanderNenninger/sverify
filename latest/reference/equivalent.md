## equivalent()


A postcondition naming what the result's consumer observes.


Usage

``` python
equivalent(
    rows="multiset",
    floats="exact",
    *,
    zeros="exact",
    timestamps="ns",
    strings="exact",
    decimals="exact",
    errors="exact",
    elements="sequence"
)
```


Put it in a transformation's `ensures` (or `sv.verify`'s). An engine's result is then correct when it equals, up to this observation, a result the portable semantics allows. Without it, rows and list elements are multisets, with one zero and one NaN (`zeros="canon"`), doubles are within the plan's bound (`floats="plan"`) and every other value is exact (`PLAN_BOUND`). With it, each component you leave out is exact, except [rows](io.Fact.md#sverify.io.Fact.rows), which stays `"multiset"`: `floats="exact"` asks for the same bits, which [verify](verify.md#sverify.verify) says which engines give.


## Parameters


`rows: Rows = ``"multiset"`  
`"multiset"` (the default) ignores the order of the rows; `"sequence"` observes it, and needs a plan whose result is sorted on a total order.

`floats: Floats = ``"exact"`  
`"exact"` (the default here), the same bits; a tolerance, `sv.within(abs=…, rel=…, ulps=…)`, which [verify](verify.md#sverify.verify) checks against the plan's bound; or `"plan"`: within the bound the checker computes for the plan (the bound `report.lenses` prints), what `ensures` observes without [equivalent](equivalent.md#sverify.equivalent), and the default of a sink's [reproducible](types.Route.md#sverify.types.Route.reproducible).

`zeros: Exactness = ``"exact"`  
`"exact"` (the default here) tells `-0.0` from `0.0` where [floats](types.Lenses.md#sverify.types.Lenses.floats) is exact too, and no engine runs a plan whose zero or NaN it leaves open; `"canon"` makes `-0.0` equal `0.0` and every NaN equal.

`timestamps: Precision = ``"ns"`  
The finest precision observed: `"ms"` ignores microseconds and nanoseconds. Default `"ns"`, every digit.

`strings: Strings = ``"exact"`  
`"nfc"` compares strings after Unicode normalisation, `"casefold"` also after case folding, `"ascii"` also ignoring every code point above U+007F (`string_key`).

`decimals: Decimals = ``"exact"`  
`"value"` ignores a decimal's scale (`1.50` equals `1.5`).

`errors: Errors = ``"exact"`  
`"kind"` ignores an error's message.

`elements: Elements = ``"sequence"`  
`"multiset"` ignores the order of a list's elements, as a [collect](sql.Dialect.md#sverify.sql.Dialect.collect) without an order leaves it.


## Returns


`Lenses`  
A [Lenses](types.Lenses.md#sverify.types.Lenses), for `ensures`.


## Raises


`ValueError`  
A component's level is unknown.


## Examples

``` python
@sv.transform(ensures=[sv.equivalent(floats=sv.within(rel=1e-9)), _.avg >= 0])
def stats(t):
    return t.group_by("k").aggregate(avg=t.x.mean())
```

## types.Lenses


What a consumer of a result observes ([equivalent](equivalent.md#sverify.equivalent)), as a product of


Usage

``` python
types.Lenses(
    rows="multiset",
    floats="exact",
    zeros="exact",
    timestamps="ns",
    strings="exact",
    decimals="exact",
    errors="exact",
    elements="sequence",
    bound=None
)
```


components, each from exact to coarse. Use it in `ensures`.


## Parameter Attributes


`rows: Rows = ``"multiset"`  
`"multiset"`: the order of the rows is ignored; `"sequence"`: it counts; `"ties permuted"`: the order counts up to permutations of rows that tie in the sort (an engine's run-to-run variation, `tie_order`).

`floats: Floats = ``"exact"`  
`"exact"`: the same bits; a tolerance ([within](within.md#sverify.within)); or `"plan"`: within the bound the checker computes for the plan (the bound `report.lenses` prints, its `ε` per double column), whatever it is. `"plan"` is what `ensures` observes when it names no observation, and the default of a sink's [reproducible](types.Route.md#sverify.types.Route.reproducible). A double column a postcondition reads is held to its exact value under `"plan"` (`sv.approx` allows for the bound).

`zeros: Exactness = ``"exact"`  
`"canon"`: `-0.0` equals `0.0`, and every NaN equals every other. `"exact"`: `-0.0` differs from `0.0`, and [equal](types.Lenses.md#sverify.types.Lenses.equal) still takes every NaN as equal to every other. A plan meets it only where it fixes the member of each zero and NaN ([fixing a member](https://github.com/AlexanderNenninger/sverify/blob/main/docs/how-to-engines-and-sql.md#fixing-a-zeros-or-a-nans-member)).

`timestamps: Precision = ``"ns"`  
The finest precision observed: `"us"` ignores nanoseconds, `"ms"` microseconds, `"s"` milliseconds.

`strings: Strings = ``"exact"`  
`"nfc"`: strings equal after Unicode normalisation (NFC); `"casefold"`: also after case folding (`string_key`); `"ascii"`: also after compatibility folding (`ﬁ` equals `fi`, `ｆ` equals `f`) and with every code point above U+007F dropped, so `søren` equals `sren` and two strings in a non-Latin script equal each other. The keys follow the running Python's `unicodedata.unidata_version`.

`decimals: Decimals = ``"exact"`  
`"value"`: `1.50` equals `1.5`; the scale is ignored.

`errors: Errors = ``"exact"`  
`"kind"`: two errors of the same kind are equal, whatever their messages.

`elements: Elements = ``"sequence"`  
`"multiset"`: the order of a list's elements is ignored (a [collect](sql.Dialect.md#sverify.sql.Dialect.collect) without an order); `"sequence"`: it counts.

`bound: Within | None = None`  
With `floats="plan"`, the plan's bound as a tolerance, where the report knows it (`Report.lenses`): printed beside `floats=plan`, and used by [equal](types.Lenses.md#sverify.types.Lenses.equal). It is the plan's bound, not part of the level: equality of observations ignores it, and a lens with a bound and one without are one level. Without it, [equal](types.Lenses.md#sverify.types.Lenses.equal) compares doubles under `"plan"` exactly, one zero and one NaN ([reads_members](types.Lenses.md#sverify.types.Lenses.reads_members), D48), which is stricter than the level.


## Attributes

| Name | Description |
|----|----|
| [label](#label) | The observation in one line, `equivalent(...)` with each component |
| [reads_members](#reads_members) | Whether this observation reads the members of a class of doubles |

------------------------------------------------------------------------


#### label


The observation in one line, `equivalent(...)` with each component


`label: str`


that is not exact; `str()` gives the same.


------------------------------------------------------------------------


#### reads_members


Whether this observation reads the members of a class of doubles


`reads_members: bool`


(D31, D48): exact doubles and exact zeros, so `-0.0` differs from `0.0`. `floats="plan"` and a tolerance read one zero and one NaN, as `zeros="canon"` does. [equal](types.Lenses.md#sverify.types.Lenses.equal) takes every NaN as equal to every other under each observation, `zeros="exact"` too. [equal](types.Lenses.md#sverify.types.Lenses.equal) and the rerun's class picks read this predicate; the refinement order ([coarser_than](types.Lenses.md#sverify.types.Lenses.coarser_than)), which D18's check and the engines' rerun rows use, still compares [zeros](types.Lenses.md#sverify.types.Lenses.zeros) as a component of its own, which is stricter than [equal](types.Lenses.md#sverify.types.Lenses.equal) under `floats="plan"` or a tolerance (D48).


## Methods

| Name | Description |
|----|----|
| [canonical()](#canonical) | [table](Node.table.md#sverify.Node.table)'s canonical representative under this observation: zeros |
| [checker_json()](#checker_json) | These lenses as the checker reads them (`Realize.Seen.ofJson?`): each |
| [coarser_than()](#coarser_than) | The components on which `self` is not as fine as `other`: what |
| [difference()](#difference) | Where two results differ up to this observation, in words; None |
| [equal()](#equal) | Whether two results are equal up to this observation. Under |
| [ignored()](#ignored) | The components this observation ignores: where it is coarser |
| [refines()](#refines) | `self` observes everything `other` observes, on every component: |

------------------------------------------------------------------------


#### canonical()


[table](Node.table.md#sverify.Node.table)'s canonical representative under this observation: zeros


Usage

``` python
canonical(table)
```


and NaNs made one (`zeros="canon"`), timestamps truncated, strings normalised, and, for a multiset, the rows sorted. Doubles with a tolerance are kept as they are; [equal](types.Lenses.md#sverify.types.Lenses.equal) compares them.


------------------------------------------------------------------------


#### checker_json()


These lenses as the checker reads them (`Realize.Seen.ofJson?`): each


Usage

``` python
checker_json()
```


component by name, a tolerance on doubles as the exact decimal of each double the run compares with.


------------------------------------------------------------------------


#### coarser_than()


The components on which `self` is not as fine as `other`: what


Usage

``` python
coarser_than(other)
```


`self` ignores that `other` observes. Empty when `self` refines `other`.


------------------------------------------------------------------------


#### difference()


Where two results differ up to this observation, in words; None


Usage

``` python
difference(a, b)
```


when they are equal.


------------------------------------------------------------------------


#### equal()


Whether two results are equal up to this observation. Under


Usage

``` python
equal(a, b)
```


`floats="plan"` without a [bound](types.Lenses.md#sverify.types.Lenses.bound), doubles compare exactly, which is stricter than the level.


------------------------------------------------------------------------


#### ignored()


The components this observation ignores: where it is coarser


Usage

``` python
ignored()
```


than the identity, the finest observation.


------------------------------------------------------------------------


#### refines()


`self` observes everything `other` observes, on every component:


Usage

``` python
refines(other)
```


equality up to `self` implies equality up to `other`. Under `floats="plan"` it compares levels of one plan and [bound](types.Lenses.md#sverify.types.Lenses.bound) plays no part, so its law holds for lenses of one plan. Compare two plans' bounds with `a.bound.refines(b.bound)`.

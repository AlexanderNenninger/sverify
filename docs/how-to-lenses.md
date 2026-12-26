# Lenses

A lens names the differences between two results that don't matter, so
sverify still counts the results as equal. Sverify compares results up to
the lenses you name.

Two receipts for the same purchase can list the items in another order, or
show a total a cent apart after rounding, and you may still count them as the
same purchase. A different item never is. A lens makes that choice for one
component of a result: `rows` decides whether the order of the rows counts,
and `floats` how much rounding passes.

An engine's result is correct when it equals, up to the lenses, a result the
portable semantics allows
([Routes, classes and profiles](how-to-engines-and-sql.md#routes-classes-and-profiles)),
so the lenses decide which engine results sverify accepts.

The examples run in order from this setup, and `python/tests/test_readme.py`
checks their output:

```python
import datetime

import pyarrow as pa
import sverify as sv
from ibis import _

con = sv.connect()
con.put(
    "orders", pa.table({"id": [1, 2, 3], "qty": [4, 5, 2], "total": [100, 250, 30]})
)
t = con.table("orders")
```

## What each lens relaxes

`sv.equivalent(...)` names the lenses, and its `equal` compares two tables up
to them. Inside `sv.equivalent`, a component you leave out is exact, except
`rows`, which defaults to a multiset. With no `sv.equivalent` in `ensures`,
sverify uses the default lenses
([Picking lenses in `verify`](#picking-lenses-in-verify)).

### Row order

`rows="multiset"` ignores the order of the rows, and `rows="sequence"`
keeps it:

```python
a = pa.table({"id": [1, 2], "unit": [25, 50]})
b = pa.table({"id": [2, 1], "unit": [50, 25]})
print(sv.equivalent(rows="sequence").equal(a, b))
# False
print(sv.equivalent(rows="multiset").equal(a, b))
# True
```

`rows="ties permuted"` sits between the two. It keeps the order except
among rows that tie in the plan's sort, which an engine may return in any
order from one run to the next. `equal` compares two tables as given, and
today it tolerates no other order of tied rows under this level: it
compares them as a sequence.

### Zeros and NaN

`zeros="canon"` makes `-0.0` equal `0.0` and every NaN
equal every other:

```python
z = pa.table({"x": [0.0, float("nan")]})
w = pa.table({"x": [-0.0, float("nan")]})
print(sv.equivalent(zeros="exact").equal(z, w))
# False
print(sv.equivalent(zeros="canon").equal(z, w))
# True
```

### Float tolerance

`floats=sv.within(abs=..., rel=..., ulps=...)` makes two doubles equal when
any one of the bounds holds. `floats="plan"` uses the bound the checker
proves for the plan
([float bounds](float-bounds.md)):

```python
p = pa.table({"mean": [0.1 + 0.2]})
q = pa.table({"mean": [0.3]})
print(sv.equivalent().equal(p, q))
# False
print(sv.equivalent(floats=sv.within(abs=1e-9)).equal(p, q))
# True
```

### Time truncation

`timestamps="ms"` ignores the microseconds, and `"s"` the milliseconds
too:

```python
s = pa.table(
    {"at": pa.array([datetime.datetime(2026, 1, 1, 12, 0, 0, 1)], pa.timestamp("us"))}
)
u = pa.table(
    {"at": pa.array([datetime.datetime(2026, 1, 1, 12, 0, 0, 999)], pa.timestamp("us"))}
)
print(sv.equivalent(timestamps="us").equal(s, u))
# False
print(sv.equivalent(timestamps="ms").equal(s, u))
# True
```

### Other components

The other components relax the order of a list's elements, case and Unicode
forms in strings, a decimal's scale and an error's message.
[Routes, classes and profiles](how-to-engines-and-sql.md#routes-classes-and-profiles)
lists their levels, and [the default lenses](core-semantics.md#the-default-observation)
give each component's default and the reason for it.

## Picking lenses in `verify`

Put `sv.equivalent(...)` in `ensures`. Without it, sverify uses the default
lenses: rows and list elements as multisets, one zero and one NaN, doubles
within the plan's bound, and every other value exact
([the default lenses](core-semantics.md#the-default-observation)).
`report.lenses` holds the lenses the checker proved the report under:

```python
declared = sv.verify(
    t.select(t.id, unit=t.total // t.qty),
    requires={"orders": [_.qty != 0, _.total >= 0]},
)
print(declared.lenses)
# equivalent(elements='multiset', floats=plan, zeros='canon')
print(declared.lenses.equal(a, b))
# True
```

The checker proves the order of the rows only for a result sorted on columns
that contain a key of the sort's input
([the `rows` default](core-semantics.md#the-default-observation)). For such a
result, name `rows="sequence"` to keep the order. Here the plan sorts on
`id`, and the preconditions make `id` unique:

```python
in_order = sv.verify(
    t.select(t.id, unit=t.total // t.qty).order_by("id"),
    requires={"orders": [_.qty != 0, _.total >= 0, sv.unique("id")]},
    ensures=[sv.equivalent(rows="sequence")],
)
print(in_order.verdict)
# proved
print(in_order.lenses)
# equivalent(rows='sequence')
print(in_order.lenses.equal(a, b))
# False
```

## Choosing a lens

Pick the coarsest lens the result's consumer allows. Where an engine
differs from the portable semantics only in what the lens ignores, the engine runs
the plan. Under a finer lens the same engine needs a shim or is refused
([Routes, classes and profiles](how-to-engines-and-sql.md#routes-classes-and-profiles)).

Two results equal under a lens are equal under every coarser lens. In the
diagram each column orders one component, finest at the bottom, and a lens
is finer than another when it sits at or below it in every column:

<img src="https://raw.githubusercontent.com/AlexanderNenninger/sverify/main/python/assets/lens-order.svg" alt="The lenses ordered by refinement, one column per component, finest at the bottom" width="640">

<!--
Each edge of the diagram (python/assets/lens-order.svg), with what proves it. An edge X to Y
reads "X refines Y": `Obs.le X Y` (core/Sverify/Core/Observations.lean), and
`Relation.Equiv_mono` (core/Sverify/Core/ObsEquiv.lean) proves that equality up
to X is equality up to Y. Python's names map to Lean's in `Seen.ofJson?`
(SubstraitLean/Realize.lean).
- rows: sequence to ties permuted to multiset. `RowsObs.le`; the lemma above.
- elements: sequence to multiset. `ElemsObs.le`; `Value.Equiv.mono`.
- floats: exact to plan, exact to within. `FloatObs.le`; `IntEquiv.mono`. A
  tolerance against a wider one: `Fl.refines` (Realize.lean) and Python's
  `Within.refines` order them, but no lemma proves the order, so no edge.
  (`Relation.Near_mono`, ObsEquiv.lean, proves it for the checker's own
  per-column tolerances `Tol`, not for the named abs/rel/ulps bounds.) plan
  and a tolerance: incomparable (`Fl.refines`), no common coarser level.
- zeros: exact to canon. `ZeroNaNObs.le`; `IntEquiv.mono`.
- timestamps: ns (Lean's `TimeObs.exact`) to us to ms to s. `TimeObs.le`;
  `IntEquiv.mono` with `TimeUnit.trunc_trunc`.
- strings: exact to nfc to casefold to ascii. `StringObs.rank`; `StrEquiv.mono`,
  which rests on `ObsCtx.WF.str_mono`, a hypothesis that each level coarsens
  the one before (`tests/test_observation.py` checks the keys).
- decimals: exact to value. `DecObs.le`; `Value.Equiv.mono`.
- errors: not drawn. `ErrorObs.rank` orders exact, kind and raises, but
  `Relation.Equiv` reads no errors, so no lemma proves what the order means.
- Named lenses: equivalent(rows="sequence") to equivalent() to the default,
  each a componentwise step above (`Obs.le_trans`); the default is the
  ruling U-2026-11-19-default-observation.
- Not a lattice: the other components are chains, but under `FloatObs.le`
  a bound (`within "plan"`, `SubstraitLean/EngineTables.lean`, or a named
  tolerance) is below only itself. Two different bounds meet at `exact` and
  have no upper bound, so `Obs` has meets and lacks those joins. Comparing
  plans up to a lens (ruling U-2026-12-05-same-composes-with-lenses, not yet
  in the API) adds no level.
-->

`Relation.Equiv_mono` proves each edge
([ObsEquiv.lean](../core/Sverify/Core/ObsEquiv.lean)). The strings chain
rests on the hypothesis `ObsCtx.WF.str_mono`, which
[`test_observation.py`](../python/tests/test_observation.py) checks and no lemma proves.
The diagram draws no edge from a tolerance to a wider one and leaves out the
levels of `errors`, since no lemma proves those. Every column is a chain
except floats, where a bound is below only itself
([`FloatObs.le`](../core/Sverify/Core/Observations.lean)), so `plan` and a
tolerance have no common coarser level.

## Common errors

- A component you leave out of `sv.equivalent` is exact, doubles included
  ([the default lenses](core-semantics.md#the-default-observation)). An
  engine that sums in its own order then doesn't match. Name `floats="plan"`
  too.
- With `rows="sequence"`, a sort on columns that hold no key leaves its ties
  open, and sverify refuses a run that needs the order. Sort on a key, or
  use `rows="ties permuted"`, which holds for a sort on any columns
  ([the end-to-end profile tests](../python/tests/test_profiles_e2e.py)).
- A level the component doesn't have raises `ValueError` and names the
  levels it has:

  ```python
  try:
      sv.equivalent(rows="sorted")
  except ValueError as e:
      print(e)
  # equivalent's rows must be one of 'sequence', 'ties permuted', 'multiset', not 'sorted'
  ```

## Next steps

- [Engines, SQL and routes](how-to-engines-and-sql.md): the route an engine
  takes, and how the lenses let it run a plan.
- [Reproducible sinks](how-to-production.md#reproducible-sinks): the lenses a
  rerun must reproduce.

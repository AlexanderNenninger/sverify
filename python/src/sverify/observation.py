"""Postconditions that name the observation (`docs/core-semantics.md`
has the rules).

An observation says which differences between two results a consumer
ignores: the order of the rows, the last bits of a double, the sign of a
zero, a timestamp's sub-millisecond digits, the Unicode normal form of a
string. A transformation states it in its `ensures`:

    @sv.transform(
        ensures=[
            sv.equivalent(rows="multiset", floats=sv.within(rel=1e-9)),
            _.total >= 0,
        ]
    )

An engine's result then counts as correct when it is equal, up to the
observation, to a
result the portable semantics allows. Without `equivalent`, rows and list elements
are multisets, with one zero and one NaN (`zeros="canon"`),
doubles are within the plan's bound (`floats="plan"`) and every other value
is exact (`PLAN_BOUND`).

An observation is a product of components, each a short chain from exact
to coarse. One refines another (`a.refines(b)`) when it is at least as fine
on every
component, so refinement is a partial order. Every other condition in
`ensures` must not tell results equal up to the observation apart:
`dependencies` names the components a condition reads that it ignores.
"""

from __future__ import annotations

import math
import numbers
import struct
import unicodedata
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from decimal import ROUND_CEILING, Context, Decimal
from fractions import Fraction
from typing import Any, Literal

import pyarrow as pa
import pyarrow.compute as pc

from sverify._keys import canonical_key

Rows = Literal["sequence", "ties permuted", "multiset"]
Elements = Literal["sequence", "multiset"]
Exactness = Literal["exact", "canon"]
Precision = Literal["ns", "us", "ms", "s"]
Strings = Literal["exact", "nfc", "casefold", "ascii"]
Decimals = Literal["exact", "value"]
Errors = Literal["exact", "kind"]

_ROWS: tuple[str, ...] = ("sequence", "ties permuted", "multiset")
_ELEMENTS: tuple[str, ...] = ("sequence", "multiset")
_ZEROS: tuple[str, ...] = ("exact", "canon")
_PRECISIONS: tuple[str, ...] = ("ns", "us", "ms", "s")
_STRINGS: tuple[str, ...] = ("exact", "nfc", "casefold", "ascii")
_DECIMALS: tuple[str, ...] = ("exact", "value")
_ERRORS: tuple[str, ...] = ("exact", "kind")
#: The components in order, with their chains from fine to coarse (floats:
#: exact, then tolerances, ordered by `Within.refines`).
_COMPONENTS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("rows", _ROWS),
    ("elements", _ELEMENTS),
    ("floats", ()),
    ("zeros", _ZEROS),
    ("timestamps", _PRECISIONS),
    ("strings", _STRINGS),
    ("decimals", _DECIMALS),
    ("errors", _ERRORS),
)


@dataclass(frozen=True)
class Within:
    """A tolerance on doubles (`within`): two values are equal when they
    are within any one of the bounds given."""

    abs: float | None = None
    """At most this far apart."""
    rel: float | None = None
    """At most `rel · max(|x|, |y|)` apart."""
    ulps: int | None = None
    """At most this many units in the last place apart."""

    def __post_init__(self) -> None:
        if self.abs is None and self.rel is None and self.ulps is None:
            raise ValueError("within needs at least one of abs, rel and ulps")
        for name in ("abs", "rel", "ulps"):
            v = getattr(self, name)
            # A bool is no bound, and a count of ULPs is whole (#4354, T34).
            kind = numbers.Integral if name == "ulps" else numbers.Real
            if v is not None and (
                isinstance(v, bool) or not isinstance(v, kind) or not math.isfinite(v) or v < 0
            ):
                what = "a whole number" if name == "ulps" else "a finite number"
                raise ValueError(f"within's {name} must be {what} ≥ 0, not {v!r}")

    def refines(self, other: Within) -> bool:
        """Every pair this tolerance accepts, `other` accepts: each bound
        given here is given in `other` and at least as large there."""
        for name in ("abs", "rel", "ulps"):
            mine = getattr(self, name)
            if mine is not None and (getattr(other, name) is None or getattr(other, name) < mine):
                return False
        return True

    def close(self, x: float, y: float) -> bool:
        """Whether `x` and `y` are equal up to this tolerance. NaN equals
        NaN, and an infinity only itself."""
        if math.isnan(x) or math.isnan(y):
            return math.isnan(x) and math.isnan(y)
        if x == y:
            return True
        if math.isinf(x) or math.isinf(y):
            return False
        d = abs(x - y)
        if self.abs is not None and d <= self.abs:
            return True
        if self.rel is not None and _within_rel(self.rel, x, y, d):
            return True
        return self.ulps is not None and _ulp_distance(x, y) <= self.ulps

    def __str__(self) -> str:
        parts = [
            f"{n}={getattr(self, n)!r}"
            for n in ("abs", "rel", "ulps")
            if getattr(self, n) is not None
        ]
        return f"within({', '.join(parts)})"


def _within_rel(rel: float, x: float, y: float, d: float) -> bool:
    """`|x - y| <= rel · max(|x|, |y|)`, exactly where either side overflows a
    double: `1e308` and `-1e308` are 2e308 apart."""
    bound = rel * max(abs(x), abs(y))
    if math.isinf(d) or math.isinf(bound):
        return abs(Fraction(x) - Fraction(y)) <= Fraction(rel) * max(
            abs(Fraction(x)), abs(Fraction(y))
        )
    return d <= bound


def _ordered_bits(x: float) -> int:
    """The bits of a double as an integer that orders as the doubles do."""
    (n,) = struct.unpack("<q", struct.pack("<d", x))
    return n if n >= 0 else -(n & 0x7FFF_FFFF_FFFF_FFFF)


def _ulp_distance(x: float, y: float) -> int:
    return abs(_ordered_bits(x) - _ordered_bits(y))


def within(
    *, abs: float | None = None, rel: float | None = None, ulps: int | None = None
) -> Within:
    """A tolerance for `equivalent(floats=...)`: two doubles are equal when
    they are at most `abs` apart, at most `rel · max(|x|, |y|)` apart, or at
    most `ulps` units in the last place apart (any one suffices). Each is
    named, as in `approx`: `within(abs=0.01)`.

    A tolerance with smaller bounds refines one with larger bounds;
    tolerances on different bounds (`abs` and `rel`) are incomparable.
    """
    return Within(abs, rel, ulps)


Floats = Literal["exact", "plan"] | Within


@dataclass(frozen=True)
class Lenses:
    """What a consumer of a result observes (`equivalent`), as a product of
    components, each from exact to coarse. Use it in `ensures`."""

    rows: Rows = "multiset"
    """`"multiset"`: the order of the rows is ignored; `"sequence"`: it counts;
    `"ties permuted"`: the order counts up to permutations of rows that tie
    in the sort (an engine's run-to-run variation, `tie_order`)."""
    floats: Floats = "exact"
    """`"exact"`: the same bits; a tolerance (`within`); or `"plan"`: within
    the bound the checker computes for the plan (the bound `report.lenses` prints, its `ε`
    per double column), whatever it is. `"plan"` is what `ensures` observes
    when it names no observation, and the default of a sink's
    `reproducible`. A double column a postcondition reads is held to its
    exact value under `"plan"` (`sv.approx` allows for the bound)."""
    zeros: Exactness = "exact"
    """`"canon"`: `-0.0` equals `0.0`, and every NaN equals every other.
    `"exact"`: `-0.0` differs from `0.0`, and `equal` still takes every NaN
    as equal to every other. A plan meets it only where it fixes the member of
    each zero and NaN ([fixing a member](https://github.com/AlexanderNenninger/sverify/blob/main/docs/how-to-engines-and-sql.md#fixing-a-zeros-or-a-nans-member))."""
    timestamps: Precision = "ns"
    """The finest precision observed: `"us"` ignores nanoseconds, `"ms"`
    microseconds, `"s"` milliseconds."""
    strings: Strings = "exact"
    """`"nfc"`: strings equal after Unicode normalisation (NFC); `"casefold"`:
    also after case folding (`string_key`); `"ascii"`: also after
    compatibility folding (`ﬁ` equals `fi`, `ｆ` equals `f`) and with every
    code point above U+007F dropped, so `søren` equals `sren` and two strings
    in a non-Latin script equal each other. The keys follow the running Python's
    `unicodedata.unidata_version`."""
    decimals: Decimals = "exact"
    """`"value"`: `1.50` equals `1.5`; the scale is ignored."""
    errors: Errors = "exact"
    """`"kind"`: two errors of the same kind are equal, whatever their messages."""
    elements: Elements = "sequence"
    """`"multiset"`: the order of a list's elements is ignored (a `collect`
    without an order); `"sequence"`: it counts."""
    bound: Within | None = field(default=None, compare=False)
    """With `floats="plan"`, the plan's bound as a tolerance, where the
    report knows it (`Report.lenses`): printed beside `floats=plan`,
    and used by `equal`. It is the plan's bound, not part of the level:
    equality of observations ignores it, and a lens with a bound and one
    without are one level. Without it, `equal` compares doubles under `"plan"`
    exactly, one zero and one NaN (`reads_members`, D48), which is stricter
    than the level."""

    def __post_init__(self) -> None:
        for name, allowed in _COMPONENTS:
            if name != "floats" and getattr(self, name) not in allowed:
                raise ValueError(
                    f"equivalent's {name} must be one of {', '.join(map(repr, allowed))}, "
                    f"not {getattr(self, name)!r}"
                )
        if self.floats not in ("exact", "plan") and not isinstance(self.floats, Within):
            raise ValueError(
                "equivalent's floats must be 'exact', 'plan' or sv.within(...), "
                f"not {self.floats!r}"
            )

    # -- the refinement order (D18) ------------------------------------------

    def refines(self, other: Lenses) -> bool:
        """`self` observes everything `other` observes, on every component:
        equality up to `self` implies equality up to `other`. Under
        `floats="plan"` it compares levels of one plan and `bound` plays no
        part, so its law holds for lenses of one plan. Compare two plans'
        bounds with `a.bound.refines(b.bound)`."""
        return not self.coarser_than(other)

    def coarser_than(self, other: Lenses) -> list[str]:
        """The components on which `self` is not as fine as `other`: what
        `self` ignores that `other` observes. Empty when `self` refines
        `other`."""

        def chain(name: str, levels: Sequence[str]) -> bool:
            return levels.index(getattr(self, name)) > levels.index(getattr(other, name))

        mine, theirs = self.floats, other.floats
        # exact refines everything; `"plan"` (the plan's ε, unknown here)
        # refines only itself; a tolerance refines a larger one.
        if mine == "exact" or mine == theirs:
            floats = False
        elif mine == "plan" or theirs != "plan" and not isinstance(theirs, Within):
            floats = True
        else:
            floats = theirs == "plan" or not mine.refines(theirs)  # type: ignore[union-attr]
        return [
            name
            for name, levels in _COMPONENTS
            if (floats if name == "floats" else chain(name, levels))
        ]

    @property
    def reads_members(self) -> bool:
        """Whether this observation reads the members of a class of doubles
        (D31, D48): exact doubles and exact zeros, so `-0.0` differs from
        `0.0`. `floats="plan"` and a tolerance read one zero and one NaN, as
        `zeros="canon"` does. `equal` takes every NaN as equal to every other
        under each observation, `zeros="exact"` too. `equal` and the rerun's
        class picks read this predicate;
        the refinement order (`coarser_than`), which D18's check and the
        engines' rerun rows use, still compares `zeros` as a component of its
        own, which is stricter than `equal` under `floats="plan"` or a
        tolerance (D48)."""
        return self.floats == "exact" and self.zeros == "exact"

    def _checker_json(self) -> dict[str, Any]:
        """These lenses as the checker reads them (`Realize.Seen.ofJson?`): each
        component by name, a tolerance on doubles as the exact decimal of each double
        the run compares with."""
        from decimal import Decimal

        out: dict[str, Any] = {name: getattr(self, name) for name, _ in _COMPONENTS}
        f = self.floats
        if not isinstance(f, str):
            out["floats"] = {
                **{k: str(Decimal(v)) for k in ("abs", "rel") if (v := getattr(f, k)) is not None},
                **({"ulps": f.ulps} if f.ulps is not None else {}),
            }
        return out

    def ignored(self) -> list[str]:
        """The components this observation ignores: where it is coarser
        than the identity, the finest observation."""
        return self.coarser_than(EXACT)

    # -- the canonical map and equality --------------------------------------

    def canonical(self, table: pa.Table) -> pa.Table:
        """`table`'s canonical representative under this observation: zeros
        and NaNs made one (`zeros="canon"`), timestamps truncated, strings
        normalised, and, for a multiset, the rows sorted. Doubles with a
        tolerance are kept as they are; `equal` compares them."""
        columns = [self._canon_column(c) for c in table.columns]
        out = pa.Table.from_arrays(columns, names=table.column_names)
        if self.rows == "multiset" and out.num_rows > 1 and out.num_columns:
            if all(_sortable(c.type) for c in out.columns):
                # Doubles last, so that a tolerance mostly leaves pairs aligned.
                keys = sorted(
                    out.column_names, key=lambda n: pa.types.is_floating(out.column(n).type)
                )
                order = [(k, "ascending", "at_end") for k in keys]
                indices = pc.call_function("sort_indices", [out], pc.SortOptions(sort_keys=order))
            else:
                # A nested column has no Arrow order: sort by the values.
                cols = [c.to_pylist() for c in out.columns]
                keys = [tuple(_order_key(v) for v in row) for row in zip(*cols, strict=True)]
                indices = sorted(range(out.num_rows), key=keys.__getitem__)
            out = out.take(indices)
        return out

    def _canon_column(self, c: pa.ChunkedArray) -> pa.ChunkedArray:
        t = c.type
        if pa.types.is_floating(t) and self.zeros == "canon":
            return canonical_key(c)
        if pa.types.is_timestamp(t) and _PRECISIONS.index(self.timestamps) > _PRECISIONS.index(
            t.unit
        ):
            unit = {"us": "microsecond", "ms": "millisecond", "s": "second"}[self.timestamps]
            return pc.call_function("floor_temporal", [c], pc.RoundTemporalOptions(unit=unit))
        if _is_nested(t) and (self.elements == "multiset" or self.strings != "exact"):
            return pa.chunked_array([[self._canon_value(v, t) for v in c.to_pylist()]], type=t)
        if _is(t, "string", "large_string", "string_view") and self.strings != "exact":
            return pa.chunked_array(
                [[None if v is None else string_key(self.strings, v) for v in c.to_pylist()]],
                type=t,
            )
        return c

    def _canon_value(self, v: Any, t: pa.DataType, inside_list: bool = False) -> Any:
        """A nested value's canonical form: its strings normalised, and each
        list outside another list sorted when `elements="multiset"`."""
        if v is None:
            return None
        if pa.types.is_dictionary(t):
            return self._canon_value(v, t.value_type, inside_list)
        if _is(t, "string", "large_string", "string_view"):
            return v if self.strings == "exact" else string_key(self.strings, v)
        if _is_list(t):
            out = [self._canon_value(e, t.value_type, True) for e in v]
            if self.elements == "multiset" and not inside_list:
                out.sort(key=_order_key)
            return out
        if pa.types.is_struct(t):
            return {
                f.name: self._canon_value(v[f.name], f.type, inside_list)
                for f in (t.field(i) for i in range(t.num_fields))
            }
        return v

    def equal(self, a: pa.Table, b: pa.Table) -> bool:
        """Whether two results are equal up to this observation. Under
        `floats="plan"` without a `bound`, doubles compare exactly, which is
        stricter than the level."""
        return self.difference(a, b) is None

    def difference(self, a: pa.Table, b: pa.Table) -> str | None:
        """Where two results differ up to this observation, in words; None
        when they are equal."""
        if a.column_names != b.column_names:
            return f"columns {a.column_names} and {b.column_names}"
        if a.num_rows != b.num_rows:
            return f"{a.num_rows} and {b.num_rows} rows"
        for name in a.column_names:
            ta, tb = a.schema.field(name).type, b.schema.field(name).type
            if _kind(ta) != _kind(tb):
                return f"column {name}: types {ta} and {tb}"
        if self.decimals == "exact":
            for name in a.column_names:
                ta, tb = a.schema.field(name).type, b.schema.field(name).type
                if _kind(ta, scales=True) != _kind(tb, scales=True):
                    if pa.types.is_decimal(ta) and pa.types.is_decimal(tb):
                        return f"column {name}: scales {ta.scale} and {tb.scale}"
                    return f"column {name}: types {ta} and {tb} differ in a decimal's scale"
        # Decimals compare by value from here on (`Decimal("1.50") == Decimal("1.5")`).
        ca, cb = self.canonical(a), self.canonical(b)
        found = None
        for name in ca.column_names:
            if self._arrow_equal(ca.column(name), cb.column(name)):
                continue
            xs, ys = ca.column(name).to_pylist(), cb.column(name).to_pylist()
            for i, (x, y) in enumerate(zip(xs, ys, strict=True)):
                if not self._same(x, y):
                    found = f"row {i} of column {name}: {x!r} and {y!r}"
                    break
            if found:
                break
        if found and self.rows == "multiset" and self._tolerant and self._matches(ca, cb):
            return None
        return found

    @property
    def _tolerant(self) -> bool:
        return isinstance(self.floats, Within) or (self.floats == "plan" and self.bound is not None)

    def _matches(self, a: pa.Table, b: pa.Table) -> bool:
        """Whether the rows of two tables pair up under the tolerance, in any
        order. Sorting both and pairing row i with row i fails where a
        perturbed double swaps two rows, so the rows are grouped by their
        columns without doubles and matched inside each group (a bipartite
        matching; a group over `_MATCH_LIMIT` rows is not searched)."""
        exact = [i for i, c in enumerate(a.columns) if not _holds_floats(c.type)]
        rows = [list(zip(*(c.to_pylist() for c in t.columns), strict=True)) for t in (a, b)]
        groups: dict[tuple, tuple[list, list]] = {}
        for side, rs in enumerate(rows):
            for r in rs:
                groups.setdefault(tuple(_order_key(r[i]) for i in exact), ([], []))[side].append(r)
        for xs, ys in groups.values():
            if len(xs) != len(ys) or len(xs) > _MATCH_LIMIT:
                return False
            if not self._pair(xs, ys):
                return False
        return True

    def _pair(self, xs: list, ys: list) -> bool:
        def same(x: tuple, y: tuple) -> bool:
            return all(self._same(u, v) for u, v in zip(x, y, strict=True))

        if all(same(x, y) for x, y in zip(xs, ys, strict=True)):
            return True
        edges = [[j for j, y in enumerate(ys) if same(x, y)] for x in xs]
        owner: dict[int, int] = {}

        def augment(i: int, seen: set[int]) -> bool:
            for j in edges[i]:
                if j not in seen:
                    seen.add(j)
                    if j not in owner or augment(owner[j], seen):
                        owner[j] = i
                        return True
            return False

        return all(augment(i, set()) for i in range(len(xs)))

    def _arrow_equal(self, x: pa.ChunkedArray, y: pa.ChunkedArray) -> bool:
        """Whether Arrow finds the two columns equal, where that implies
        `_same` row by row: Arrow's equality takes `-0.0` for `0.0`, so a
        column holding doubles counts only when this observation reads one
        zero (not `reads_members`). A NaN is unequal to Arrow, which leaves
        such a column to `_same`."""
        if self.reads_members and _holds_floats(x.type):
            return False
        return x.equals(y)

    def _same(self, x: Any, y: Any) -> bool:
        if x is None or y is None:
            return x is None and y is None
        if isinstance(x, float) and isinstance(y, float):
            if isinstance(self.floats, Within):
                return self.floats.close(x, y)
            if self.floats == "plan" and self.bound is not None:
                return self.bound.close(x, y)
            if math.isnan(x) or math.isnan(y):
                return math.isnan(x) and math.isnan(y)
            return x == y and (not self.reads_members or math.copysign(1, x) == math.copysign(1, y))
        if isinstance(x, list) and isinstance(y, list):
            return len(x) == len(y) and all(self._same(u, v) for u, v in zip(x, y, strict=True))
        if isinstance(x, dict) and isinstance(y, dict):
            return x.keys() == y.keys() and all(self._same(x[k], y[k]) for k in x)
        return x == y

    def __str__(self) -> str:
        parts = []
        for f, _levels in _COMPONENTS:
            v = getattr(self, f)
            if f == "floats" and v == "plan":
                parts.append("floats=plan")
                if self.bound is not None:
                    parts.append(f"≤ {_bound_text(self.bound)}")
            elif isinstance(v, Within):
                parts.append(f"{f}={v}")
            elif v != getattr(EXACT_MULTISET, f):
                parts.append(f"{f}={v!r}")
        return f"equivalent({', '.join(parts)})"

    def __repr__(self) -> str:
        return str(self)

    @property
    def label(self) -> str:
        """The observation in one line, `equivalent(...)` with each component
        that is not exact; `str()` gives the same."""
        return str(self)


#: The most rows of one group a tolerant multiset comparison matches.
_MATCH_LIMIT = 500


def _is(t: pa.DataType, *names: str) -> bool:
    """Whether `t` passes one of these `pa.types` tests."""
    return any(getattr(pa.types, f"is_{n}")(t) for n in names)


def _kind(t: pa.DataType, scales: bool = False) -> Any:
    """What a column's values are, up to the widths Arrow gives them: `1` of a
    `bool` and of an `int64` are Python-equal and different values. Integers
    of any width are one kind, as are doubles, the layouts of strings, of
    binaries and of lists, and a dictionary and its values; decimals (with their
    scale when `scales`), temporal types and the
    rest keep their type."""
    if pa.types.is_dictionary(t):
        return _kind(t.value_type, scales)
    if pa.types.is_integer(t):
        return "integer"
    if pa.types.is_floating(t):
        return "floating"
    if _is(t, "string", "large_string", "string_view"):
        return "string"
    if _is(t, "binary", "large_binary", "binary_view"):
        return "binary"
    if _is_list(t):
        return ("list", _kind(t.value_type, scales))
    if pa.types.is_struct(t):
        return (
            "struct",
            tuple((t.field(i).name, _kind(t.field(i).type, scales)) for i in range(t.num_fields)),
        )
    if pa.types.is_decimal(t):
        return ("decimal", t.scale) if scales else "decimal"
    if pa.types.is_timestamp(t):
        return ("timestamp", t.tz is not None)
    return str(t)


def _is_list(t: pa.DataType) -> bool:
    return _is(t, "list", "large_list", "fixed_size_list", "list_view", "large_list_view")


def _is_nested(t: pa.DataType) -> bool:
    return _is_list(t) or pa.types.is_struct(t)


def _holds_floats(t: pa.DataType) -> bool:
    """Whether a value of type `t` may hold a double, nested ones included."""
    if pa.types.is_floating(t):
        return True
    if pa.types.is_dictionary(t):
        return _holds_floats(t.value_type)
    return any(_holds_floats(t.field(i).type) for i in range(t.num_fields))


def rounded_up(x: float, digits: int) -> float:
    """The least number of `digits` significant digits at or above `x`: what a
    text prints for an upper bound, which rounding to nearest may print below
    the bound that is proved (#6328). A number `x` writes with fewer digits
    stays as it is, `2e-07` for `2e-07`."""
    return float(Context(prec=digits, rounding=ROUND_CEILING).plus(Decimal(repr(float(x)))))


def _bound_text(w: Within) -> str:
    """A plan's bound as `lenses:` prints it, rounded up: `2.0e-07` where it has
    only an absolute bound, the kinds otherwise."""
    kinds = [(n, getattr(w, n)) for n in ("abs", "rel", "ulps") if getattr(w, n) is not None]
    if len(kinds) == 1 and w.abs is not None:
        return f"{rounded_up(w.abs, 2):.1e}"
    return ", ".join(f"{n}={rounded_up(v, 2):.1e}" if n != "ulps" else f"{n}={v}" for n, v in kinds)


def _order_key(v: Any) -> tuple:
    """A total order on values of one type, nested ones included: NULLs last, NaN after numbers."""
    if v is None:
        return (2, 0)
    if isinstance(v, float) and math.isnan(v):
        return (1, 0)
    if isinstance(v, list):
        return (0, tuple(_order_key(e) for e in v))
    if isinstance(v, dict):
        return (0, tuple(_order_key(e) for e in v.values()))
    return (0, v)


def from_json(q: Mapping[str, Any] | None) -> Lenses:
    """An observation as the checker writes it (a choices row's `"observation"`):
    component levels, a float tolerance as `{"abs", "rel", "ulps"}`; an
    absent component is exact, rows and elements included."""
    q = dict(q or {})
    floats = q.pop("floats", "exact")
    if isinstance(floats, Mapping) and floats.get("bound") == "plan":
        # Within the plan's bound (`ObsRow.approxWithin "plan"`).
        floats = "plan"
    elif isinstance(floats, Mapping):
        floats = Within(floats.get("abs"), floats.get("rel"), floats.get("ulps"))
    known = {name for name, _ in _COMPONENTS}
    unknown = set(q) - known
    if unknown:
        raise ValueError(f"unknown components of an observation: {sorted(unknown)}")
    return Lenses(
        **{"rows": "sequence", "elements": "sequence", **q, "floats": floats}  # type: ignore[arg-type]
    )


def _sortable(t: pa.DataType) -> bool:
    return not (pa.types.is_nested(t) or pa.types.is_dictionary(t) or pa.types.is_null(t))


#: The identity: every component exact, rows as a sequence.
EXACT = Lenses(rows="sequence")
#: Rows as a multiset, every value exact: `sv.equivalent()`.
EXACT_MULTISET = Lenses()
#: Rows and list elements as multisets, one zero and one NaN, doubles within
#: the plan's bound (the bound `report.lenses` prints), other values exact: what `ensures`
#: observes where it names no observation (`Report.lenses`), and what a
#: sink's rerun must reproduce by default.
PLAN_BOUND = Lenses(floats="plan", zeros="canon", elements="multiset")


def equivalent(
    rows: Rows = "multiset",
    floats: Floats = "exact",
    *,
    zeros: Exactness = "exact",
    timestamps: Precision = "ns",
    strings: Strings = "exact",
    decimals: Decimals = "exact",
    errors: Errors = "exact",
    elements: Elements = "sequence",
) -> Lenses:
    """A postcondition naming what the result's consumer observes.

    Put it in a transformation's `ensures` (or `sv.verify`'s). An engine's
    result is then correct when it equals, up to this observation, a result
    the portable semantics allows. Without it, rows and list elements are multisets,
    with one zero and one NaN (`zeros="canon"`), doubles are
    within the plan's bound (`floats="plan"`) and every other value is
    exact (`PLAN_BOUND`). With it, each component you leave out is exact,
    except `rows`, which stays `"multiset"`: `floats="exact"` asks for the
    same bits, which `verify` says which engines give.

    Args:
        rows: `"multiset"` (the default) ignores the order of the rows;
            `"sequence"` observes it, and needs a plan whose result is
            sorted on a total order.
        floats: `"exact"` (the default here), the same bits; a tolerance,
            `sv.within(abs=…, rel=…, ulps=…)`, which `verify` checks
            against the plan's bound; or `"plan"`: within the bound the
            checker computes for the plan (the bound `report.lenses` prints), what
            `ensures` observes without `equivalent`, and the default of a
            sink's `reproducible`.
        zeros: `"exact"` (the default here) tells `-0.0` from `0.0` where `floats` is exact
            too, and no engine runs a plan whose zero or NaN it leaves open; `"canon"` makes
            `-0.0` equal `0.0` and every NaN equal.
        timestamps: The finest precision observed: `"ms"` ignores
            microseconds and nanoseconds. Default `"ns"`, every digit.
        strings: `"nfc"` compares strings after Unicode normalisation,
            `"casefold"` also after case folding, `"ascii"` also ignoring
            every code point above U+007F (`string_key`).
        decimals: `"value"` ignores a decimal's scale (`1.50` equals `1.5`).
        errors: `"kind"` ignores an error's message.
        elements: `"multiset"` ignores the order of a list's elements, as a
            `collect` without an order leaves it.

    Returns:
        A `Lenses`, for `ensures`.

    Raises:
        ValueError: A component's level is unknown.

    Examples:
        ```python
        @sv.transform(ensures=[sv.equivalent(floats=sv.within(rel=1e-9)), _.avg >= 0])
        def stats(t):
            return t.group_by("k").aggregate(avg=t.x.mean())
        ```
    """
    return Lenses(rows, floats, zeros, timestamps, strings, decimals, errors, elements)


def split(ensures: Sequence[Any]) -> tuple[Lenses | None, list[Any]]:
    """The observation among `ensures` (None if there is none) and the
    other conditions."""
    found = [c for c in ensures if isinstance(c, Lenses)]
    if len(found) > 1:
        raise ValueError(f"ensures names {len(found)} observations; give one sv.equivalent(...)")
    return (found[0] if found else None), [c for c in ensures if not isinstance(c, Lenses)]


def string_key(level: str, s: str) -> str:
    """The key two strings share when they are equal at `level`, a function
    of the string alone (so each level is an equivalence). `"nfc"` is
    `NFC(s)`; `"casefold"` is `NFD(casefold(NFD(s)))`, Unicode's canonical
    caseless match (Unicode D145); `"ascii"` is the code points below U+0080 of
    `NFKD(casefold(NFKD(casefold(NFD(s)))))`, the compatibility caseless
    match (Unicode D146), then the drop. Each key is a function of the previous
    level's. The keys follow `unicodedata.unidata_version` (stable for
    assigned code points; they can differ for code points assigned after
    Unicode 15.0, Python 3.12)."""
    if level == "exact":
        return s
    if level == "nfc":
        return unicodedata.normalize("NFC", s)
    nfd = unicodedata.normalize("NFD", s)
    canonical = unicodedata.normalize("NFD", nfd.casefold())
    if level == "casefold":
        return canonical
    compat = unicodedata.normalize(
        "NFKD", unicodedata.normalize("NFKD", canonical.casefold()).casefold()
    )
    return "".join(ch for ch in compat if ord(ch) < 0x80)


# -- which conditions depend on what the observation ignores (D12) -----------


class Tolerant:
    """A condition that allows for a tolerance on doubles: `sverify.approx`'s
    (`sverify.conditions.Approx`)."""


def why(components: Sequence[str]) -> str:
    """How a report names what a condition depends on."""
    opened = [c for c in components if c in ("picks", "elements")]
    ignored = [c for c in components if c not in opened]
    parts = []
    if opened:
        names = {
            "picks": "which row FIRST or LAST picks",
            "elements": "the order of a list's elements",
        }
        parts.append(
            f"depends on {' and '.join(names[c] for c in opened)}, which the plan leaves open"
        )
    if ignored:
        parts.append(f"depends on {', '.join(ignored)}, which the lenses ignore")
    return "; ".join(parts)

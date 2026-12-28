"""The generated lowering to Polars, as the translation writes it, gives the
reference's values (#271).

The Lean build generates Polars's lowering and proves each template gives the
reference's outcome under `Profile.polars` (`Lowering.polars_exact`,
`engines/polars/Sverify/Polars/Lowering.lean`). The translation writes those
templates through `sverify_polars.lowering`. This test runs each template
through Polars on the edge cases of each function's facts and compares with
the reference's value computed here: what is trusted is that the interpreter
writes each call as Polars computes it, which these cases pin.
"""

import math

import polars as pl
import pytest

from sverify.sql import lowering as table_export
from sverify_polars import lowering

MIN, MAX = -(2**63), 2**63 - 1


def lowered(fn: str, *xs: pl.Expr) -> pl.Expr:
    """`fn` as the interpreter writes its template."""
    e = lowering.render(fn, xs)
    assert e is not None, fn
    return e


def run(exprs: dict[str, pl.Expr], cols: dict[str, pl.Series]) -> dict[str, list]:
    out = pl.LazyFrame(cols).select(**exprs).collect(engine="streaming")
    return {k: out[k].to_list() for k in exprs}


def test_the_table_covers_what_polars_computes_its_own_way():
    """Integer `//` and `%`, decimal `%`, `<<`, `>>`, the product of decimals, `strpos`
    and the split have templates, and so has the average the checker divides (#5482);
    `%` of doubles has no entry (refused); everything else,
    `round`, `round_even` and `ceil` among them (D75), is native, and `render` gives None."""
    assert set(table_export.table("polars")) == {
        "idiv", "imod", "dmod", "bit:bitwise_shift_left", "bit:bitwise_shift_right", "dmul",
        "Substrait.BinFn.strpos", "Substrait.BinFn.splitFirst", "sverify_decimal_avg",
    }  # fmt: skip
    assert lowering.render("fadd", [pl.col("a"), pl.col("b")]) is None


def _tdiv(a: int, b: int) -> int:
    q = abs(a) // abs(b)
    return q if (a < 0) == (b < 0) else -q


def test_division_truncates():
    """`//` and `%` truncate (`Int.tdiv`, `Int.tmod`) on every sign
    combination and at the bounds. `MIN // -1` and a zero divisor are left
    out: the reference raises there, and the translation guards them
    (`div_overflows`, `zero_divisor`)."""
    edge = [MIN, MIN + 1, -7, -6, -2, -1, 0, 1, 2, 6, 7, MAX - 1, MAX]
    pairs = [(a, b) for a in edge for b in edge if b != 0 and (a, b) != (MIN, -1)]
    cols = {
        "a": pl.Series([a for a, _ in pairs] + [None, 1], dtype=pl.Int64),
        "b": pl.Series([b for _, b in pairs] + [1, None], dtype=pl.Int64),
    }
    a, b = pl.col("a"), pl.col("b")
    got = run(
        {
            "div": lowered("idiv", a, b).cast(pl.Int64),
            "mod": lowered("imod", a, b).cast(pl.Int64),
        },
        cols,
    )
    assert got["div"] == [_tdiv(x, y) for x, y in pairs] + [None, None]
    assert got["mod"] == [x - y * _tdiv(x, y) for x, y in pairs] + [None, None]


def _shl(a: int, k: int) -> int:
    """`BitOp.shl`: `a · 2ᵏ` wrapped at 64 bits."""
    return ((a << k) + 2**63) % 2**64 - 2**63


@pytest.mark.parametrize(
    ("fn", "op"),
    [("bit:bitwise_shift_left", _shl), ("bit:bitwise_shift_right", lambda a, k: a >> k)],
    ids=["shl", "shr"],
)
def test_shifts_agree_and_raise_outside_0_to_63(fn, op):
    """`<<` and `>>` are the reference's for every count 0–63 at the edges of 64
    bits (`BitOp.apply`), raise on an integer shifted by a count outside them,
    and are NULL where either argument is. Polars computes every branch on
    every row: the counts outside `0`–`63` must not fail the query
    (polars-int-pow-exponent)."""
    values = [MIN, MIN + 1, -(2**62), -5, -1, 0, 1, 3, 2**62, 2**62 + 1, MAX - 1, MAX]
    counts = [*range(64), -1, -64, 64, 65, MIN, MAX]
    pairs: list[tuple[int | None, int | None]] = [(a, k) for a in values for k in counts]
    pairs += [(None, -1), (None, 3), (None, 64), (None, MIN), (5, None), (None, None)]
    cols = {
        "a": pl.Series([a for a, _ in pairs], dtype=pl.Int64),
        "k": pl.Series([k for _, k in pairs], dtype=pl.Int64),
    }
    raised: list[tuple[str, pl.Expr]] = []
    out = lowering.render(fn, [pl.col("a"), pl.col("k")], lambda m, rows: raised.append((m, rows)))
    assert out is not None and [m for m, _ in raised] == ["domain error"]
    got = run({"v": out.cast(pl.Int64), "raises": raised[0][1]}, cols)

    def want(a: int | None, k: int | None) -> int | None:
        return None if a is None or k is None or not 0 <= k < 64 else op(a, k)

    assert got["v"] == [want(a, k) for a, k in pairs]
    assert got["raises"] == [a is not None and k is not None and not 0 <= k < 64 for a, k in pairs]


def test_int128_product_exact_below_2_127():
    """Polars's Int128 `*` is exact below `2¹²⁷` and wraps past it, and its `//`
    floors, NULL for a zero divisor (polars-int-arith, polars-int-divide): the
    claims `dmul`'s template rests on (ruling 282)."""
    m = 2**127
    pairs = [(2**63, 2**63), (-(2**64), 2**62), (2**100, -(2**26)), (2**100, 2**27), (3, -5)]
    cols = {
        "a": pl.Series([a for a, _ in pairs], dtype=pl.Int128),
        "b": pl.Series([b for _, b in pairs], dtype=pl.Int128),
    }
    got = run({"m": pl.col("a") * pl.col("b")}, cols)["m"]
    assert got == [(a * b + m) % (2 * m) - m for a, b in pairs]
    assert got[:3] == [a * b for a, b in pairs[:3]] and got[3] != pairs[3][0] * pairs[3][1]
    n, ys = 2**126 - 1, [7, -7, 2**63, -(2**63) - 5, 10**37, 0]
    q = run({"q": pl.lit(n, pl.Int128) // pl.col("y")}, {"y": pl.Series(ys, dtype=pl.Int128)})["q"]
    assert q == [n // y if y else None for y in ys]


def test_dmul_is_the_product_where_it_fits_and_raises_elsewhere():
    """`dmul`'s template is `x · y` wherever `|x · y| ≤ 2¹²⁶ - 1` and raises
    an overflow elsewhere (`Polars.dmul_bound`), on the unscaled values of
    38-digit decimals, and is NULL where either is."""
    edge = [0, 1, -1, 10**18, -(10**18), 2**63 - 1, 2**63, -(2**63), 10**20, -(10**20),
            2**64, 2**126 - 1, 10**37, -(10**38 - 1), 10**38 - 1]  # fmt: skip
    pairs: list[tuple[int | None, int | None]] = [(a, b) for a in edge for b in edge]
    pairs += [(2**62, 2**64 - 1), (2**62, 2**64), (-(2**63), 2**63), (None, 3), (3, None)]
    cols = {
        "a": pl.Series([a for a, _ in pairs], dtype=pl.Int128),
        "b": pl.Series([b for _, b in pairs], dtype=pl.Int128),
    }
    raised: list[tuple[str, pl.Expr]] = []
    out = lowering.render("dmul", [pl.col("a"), pl.col("b")], lambda m, r: raised.append((m, r)))
    assert out is not None and [m for m, _ in raised] == ["overflow"]
    got = run({"v": out, "raises": raised[0][1]}, cols)

    def fits(a: int | None, b: int | None) -> bool:
        return a is None or b is None or abs(a * b) <= 2**126 - 1

    assert got["raises"] == [not fits(a, b) for a, b in pairs]
    assert got["v"] == [
        a * b if a is not None and b is not None and fits(a, b) else None for a, b in pairs
    ]


def _round(x: float) -> float:
    """`roundMag`: halves away from zero; IEEE's zero for a value that rounds to
    zero, the reference's (D75)."""
    if not math.isfinite(x):
        return x
    return math.copysign(math.floor(abs(x) + 0.5), x)


def test_rounding_gives_the_reference_value():
    """`round` and `ceil` on halves, on negative values that round to zero, on
    the zeros, NaN and the infinities: Polars's own, exactly the reference's values,
    a zero's sign included (D75)."""
    xs = [-2.5, -1.5, -0.5, -0.4, 0.0, 0.4, 0.5, 1.5, 2.5, 1e300, -1e-300]
    xs += [math.nan, math.inf, -math.inf]
    x = pl.col("x")
    got = run(
        {
            "round": lowering.native("Substrait.UnFn.fround", x),
            "ceil": lowering.native("Substrait.UnFn.fceil", x),
        },
        {"x": pl.Series([*xs, None], dtype=pl.Float64)},
    )

    def same(p: float | None, q: float | None) -> bool:
        if p is None or q is None:
            return p is q
        if math.isnan(p) or math.isnan(q):
            return math.isnan(p) and math.isnan(q)
        return p == q and math.copysign(1.0, p) == math.copysign(1.0, q)

    want_round = [_round(v) for v in xs] + [None]
    want_ceil = [
        v if not math.isfinite(v) else math.copysign(float(math.ceil(v)), v) for v in xs
    ] + [None]
    assert all(same(p, q) for p, q in zip(got["round"], want_round, strict=True)), got["round"]
    assert all(same(p, q) for p, q in zip(got["ceil"], want_ceil, strict=True)), got["ceil"]


def test_round_asks_half_away_from_zero_once():
    """Ruling 282's C8 (M3): the mode of Polars's `round` is written once, in
    `Polars.asks`, and the rendering carries it; Polars rounds half to even unless
    asked (polars-round)."""
    assert table_export.asks("polars") == {
        ("Substrait.UnFn.fround", "rounding"): "TIE_AWAY_FROM_ZERO",
        ("Substrait.UnFn.froundEven", "rounding"): "TIE_TO_EVEN",
        ("Substrait.UnFn.froundTo", "rounding"): "TIE_AWAY_FROM_ZERO",
    }
    assert lowering._asked_mode("Substrait.UnFn.fround") == "half_away_from_zero"
    assert lowering._asked_mode("Substrait.UnFn.froundEven") == "half_to_even"
    # The ties tell the modes apart: half to even would give 0.0, 2.0 and -2.0.
    got = run(
        {"r": lowering.native("Substrait.UnFn.fround", pl.col("x"))},
        {"x": pl.Series([0.5, 2.5, -2.5] * 400)},
    )
    assert got["r"][:3] == [1.0, 3.0, -3.0]
    even = run(
        {"r": lowering.native("Substrait.UnFn.froundEven", pl.col("x"))},
        {"x": pl.Series([0.5, 2.5, -2.5] * 400)},
    )
    assert even["r"][:3] == [0.0, 2.0, -2.0]


def test_round_to_digits_is_the_partial_entry():
    """Ruling 282 (#2586): `round(x, d)` is `Polars.froundToEntry`, Polars's own
    `round(d, mode="half_away_from_zero")` for `0 ≤ d ≤ 22` and refused
    otherwise. Near ties, as the reference's `round(x · 10^d) / 10^d`: `1.005 ·
    100` is `100.49999999999999`, so it rounds down; `2.675 · 100` rounds to
    `267.5` as a double, a tie, so it rounds up; `±0.125 · 100` is the tie
    `±12.5`, which half to even would send to `±0.12`."""
    assert table_export.round_digits("polars") == 22
    r = lowering.round_to(pl.col("x"), 2)
    assert r is not None
    got = run(
        {"r": r},
        {"x": pl.Series([1.005, 2.675, 0.125, -0.125] * 400)},
    )
    assert 1.005 * 100 < 100.5 and 2.675 * 100 == 267.5
    assert got["r"][:4] == [1.0, 2.68, 0.13, -0.13]
    assert lowering.round_to(pl.col("x"), 22) is not None
    assert lowering.round_to(pl.col("x"), -1) is None
    assert lowering.round_to(pl.col("x"), 23) is None


def _split_first(s: str | None, t: str | None) -> str | None:
    """`Text.splitFirst`: the prefix before the leftmost `t`, `s` where it does
    not occur or `t` is empty."""
    if s is None or t is None:
        return None
    i = s.find(t) if t else -1
    return s if i < 0 else s[:i]


SPLIT_CASES = [
    ("héllo wörld", "ö"), ("日本語日本", "本"), ("aaa", "aa"), ("abc", "d"), ("ab", "abc"),
    ("abc", ""), ("", ""), ("éx", ""), ("a.b", "."), (None, "a"), ("abc", None), ("", "a"),
]  # fmt: skip


def test_the_split_and_strpos_agree_with_the_reference():
    """Ruling 286: the split's entry passes `s` through for an empty `t`, where
    Polars's own split gives the first code point; `strpos` is the template
    over it, one-based in characters, 0 when absent, 1 for an empty `t`."""
    cols = {
        "s": pl.Series([s for s, _ in SPLIT_CASES], dtype=pl.String),
        "t": pl.Series([t for _, t in SPLIT_CASES], dtype=pl.String),
    }
    split = lowering.render("Substrait.BinFn.splitFirst", [pl.col("s"), pl.col("t")])
    pos = lowering.render("Substrait.BinFn.strpos", [pl.col("s"), pl.col("t")])
    assert split is not None and pos is not None
    got = run({"split": split, "pos": pos}, cols)
    assert got["split"] == [_split_first(s, t) for s, t in SPLIT_CASES]
    assert got["pos"] == [None if s is None or t is None else s.find(t) + 1 for s, t in SPLIT_CASES]


def _substr(s: str | None, a: int | None, n: int | None, wrap: bool) -> str | None:
    """`Text.substr` and `Text.substrWrap`: the window `[a - 1, a - 1 + n)` of the code
    points, clamped, a negative start counted from the end where `wrap`."""
    if s is None or a is None:
        return None
    if wrap and a < 0:
        a += len(s) + 1
    lo, hi = max(a - 1, 0), (len(s) if n is None else max(a - 1 + n, 0))
    return s[lo:hi] if hi > lo else ""


SUBSTR_STRINGS = ["", "a", "abcdef", "héllo", "éx", "日本語テキスト", None]


def test_the_substring_entry_is_the_checkers_and_refuses_past_its_bounds():
    """Ruling 286 B: the writer renders `Polars.substrEntry` as the checker writes it at
    each length (`--polars-substr-entry`), with no template of its own; the entry refuses a
    length outside `Text.substrInRange`, and a `LEFT_OF_BEGINNING` length past `2³¹`."""
    for n in (None, 0, 1, 5, 1000, 2**31):
        for wrap in (True, False):
            assert lowering.substr_template(n, wrap) is not None, (n, wrap)
    assert lowering.substr_template(2**31 + 1, False) is None
    assert lowering.substr_template(2**31 + 1, True) is not None
    assert lowering.substr_template(2**32, True) is None


@pytest.mark.parametrize("wrap", [True, False])
@pytest.mark.parametrize("n", [None, 0, 1, 2, 5, 37])
def test_substring_is_the_reference_and_raises_out_of_range(n, wrap):
    """The entry over Polars's `str.slice` gives `Text.substr` (or `Text.substrWrap`) on
    every start from `-n - 2` to `2`, NULLs included, and raises for an offset outside
    `Text.substrInRange` (ruling 290: the slice is never reached there)."""
    starts = [*range(-(n or 3) - 2, 3), -(2**31), None, 2**32, -(2**32) - 1, 2**32 - 1]
    rows = [(s, a) for s in SUBSTR_STRINGS for a in starts]
    tmpl = lowering.substr_template(n, wrap)
    assert tmpl is not None
    raised: list[pl.Expr] = []
    e = lowering.render_template(tmpl, [pl.col("s"), pl.col("a")], lambda _, r: raised.append(r))
    got = run(
        {"o": e, "r": pl.any_horizontal(raised).fill_null(False)},
        {"s": pl.Series([r[0] for r in rows], dtype=pl.String),
         "a": pl.Series([r[1] for r in rows], dtype=pl.Int64)},
    )  # fmt: skip
    for (s, a), o, r in zip(rows, got["o"], got["r"], strict=True):
        out = s is not None and a is not None and not -(2**32) <= a < 2**32
        assert r == out, (s, a)
        if not out:
            assert o == _substr(s, a, n, wrap), (s, a)

"""The templates of Snowflake's generated lowering, as its checker exports them
(`--lowering-table`, #2979)."""

from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path

import pytest

import sverify_snowflake
from _repo import needs_repo
from sverify import _functions, _plugins, _support, black_box
from sverify.sql.core._base import (
    FMATH,
    Bin,
    Dec,
    DecOp,
    Expr,
    Field,
    Kind,
    Lit,
    Lst,
    Un,
    Unsupported,
    _Writer,
)
from sverify.sql.lowering import render_template
from sverify_snowflake.dialect import SNOWFLAKE

LEAN = Path(__file__).parents[1] / "Sverify" / "Snowflake" / "Lowering.lean"


@pytest.fixture(scope="module")
def table() -> dict:
    checker = sverify_snowflake.checker()
    if checker is None:
        pytest.skip("no Snowflake checker built")
    out = subprocess.run([str(checker), "--lowering-table"], capture_output=True, check=True)
    return json.loads(out.stdout)


def test_the_checker_exports_each_engines_templates(table: dict) -> None:
    """Snowflake's stand beside those of sverify's own engines."""
    names = {e["fn"]: e["arity"] for e in table["snowflake"]}
    assert names == {
        "Substrait.UnFn.neg": 1, "add": 2, "sub": 2, "Substrait.BinFn.mul": 2,
        "fadd": 2, "fsub": 2, "fmul": 2, "fdiv": 2, "fdivIeee": 2,
    }  # fmt: skip
    assert {"duckdb", "polars", "spark", "snowflake_families", "snowflake_renderings"} <= set(table)


def test_an_integer_template_writes_the_range_check_alone(table: dict) -> None:
    """It names the sum three times, as `SnowflakeDialect.checked` does, so a nested sum
    grows no faster."""
    add = next(e["template"] for e in table["snowflake"] if e["fn"] == "add")
    lo, hi = -(2**63), 2**63 - 1

    def call(fn: str, xs: list[str]) -> str | None:
        return f"({xs[0]} + {xs[1]})" if fn == "add" else None

    sql = render_template(add, ["a", "b"], lambda m, x: "fail", repr, str, call=call)
    s = "(a + b)"
    assert sql == f"(CASE WHEN (({s} < {lo}) OR ({hi} < {s})) THEN fail ELSE {s} END)"


#: One column of each kind, for the expressions below.
KINDS: list[Kind | None] = [
    "float",
    "int",
    "str",
    "date",
    "time",
    "instant",
    Dec(10, 2),
    Lst("int"),
    Lst(Lst("int")),
]
F, N, S, D, T, Z, M, L, LL = (Field(i) for i in range(len(KINDS)))

#: The functions of `Lowering.snowflakeByHand`, as the writer reads them.
BY_HAND: dict[str, list[Expr]] = {
    "ftoi": [Un("ftoi", F)],
    "idiv": [Bin("idiv", N, N)],
    "ipow": [Bin("ipow", N, Lit(3, "int"))],
    "dateAdd": [Bin("date_add", D, N)],
    "bit and": [Bin("bit", N, N, param="bitwise_and")],
    "bit or": [Bin("bit", N, N, param="bitwise_or")],
    "bit xor": [Bin("bit", N, N, param="bitwise_xor")],
}

#: Those of `Lowering.snowflakeUnwritten`. `dwiden` is the cast to
#: more digits, and `splitFirst`, a function of sverify's own, never reaches a writer.
UNWRITTEN: dict[str, list[Expr]] = {
    "fmath": [Un("fmath", F, param=n) for n in FMATH],
    "fit": [
        Un("fit", x, digits=bits, param=mode)
        for x in (Bin("add", N, N), Bin("sub", N, N), Bin("mul", N, N), Un("neg", N))
        for bits in (8, 16, 32, 64)
        for mode in ("SILENT", "SATURATE")
    ],
    "listFn": [
        Bin("list_prepend", N, L),
        Bin("list_concat", L, L),
        Bin("list_contains", L, N),
        Bin("list_position", L, N),
    ],
    "froundEven": [Un("froundEven", F)],
    "ftoiOrNull": [Un("ftoi_or_null", F)],
    "dtext": [Un("dtext", M, digits=10, param="2")],
    "dtextFull": [Un("dtext", M, digits=38, param="2")],
    "dwiden": [DecOp("cast", (M,), 12, 2)],
    "atUtc": [Un("to_instant", T), Un("to_naive", Z)],
    "md5": [Un("md5", S)],
    "sha256": [Un("sha256", S)],
    "dateTime": [Un("date_time", D)],
    "epochUs": [Un("epoch_us", T)],
    "cardinality": [Un("cardinality", L)],
    "flatten": [Un("flatten", LL)],
    "fmod": [Bin("fmod", F, F)],
    "fatan2": [Bin("fatan2", F, F)],
    "flogb": [Bin("flogb", F, F)],
    "splitFirst": [],
    "bit shl": [Bin("bit", N, N, param="bitwise_shift_left")],
    "bit shr": [Bin("bit", N, N, param="bitwise_shift_right")],
}
#: Those of `Lowering.snowflakeFamiliesByHand`, and of `Lowering.snowflakeFamiliesUnwritten`.
FAMILIES_BY_HAND: dict[str, list[Expr]] = {"dtrunc": [Un("dtrunc", M)]}
FAMILIES_UNWRITTEN: dict[str, list[Expr]] = {
    "ftod": [DecOp("cast", (F,), 10, 2)],
    "regexExtract": [Un("regex_extract", S, param="a(b)", digits=1)],
    "regexReplace": [Un("regex_replace", S, param="a", replacement="b")],
    "dround": [DecOp("cast", (M,), 6, 1)],
    "listElement": [Un("list_elem", L)],
    "bbox": [Un("black_box", S, param=n) for n, b in black_box.SCALARS.items() if len(b.args) == 1],
    "bbox2": [
        Bin("black_box", S, S, param=n) for n, b in black_box.SCALARS.items() if len(b.args) == 2
    ],
}


def written(e: Expr) -> bool:
    """Does the writer write `e`, as `to_sql` asks it: only a function the plugin runs?"""
    names = [
        f.name
        for f in _functions.FUNCTIONS
        if isinstance(e, Un | Bin) and f.op == e.op and (not f.param or f.name == e.param)
    ]
    if not all(_support.supported(name, "snowflake") for name in names):
        return False
    try:
        _Writer(SNOWFLAKE, seq=False).expr(e, lambda i: f"c{i}", KINDS, None)
    except Unsupported:
        return False
    return True


def lean_list(name: str) -> set[str]:
    """The functions that the Lean list `Lowering.<name>` names, with a `bit` operation's own."""
    body = LEAN.read_text(encoding="utf-8").split(f"def Lowering.{name} :", 1)[1].split("\n\n")[0]
    calls = re.findall(r"\.(?:un|bin) \(?\.(\w+)(?: \.(\w+))?", body)
    return {f"{f} {op}" if f == "bit" else f for f, op in calls} | set(
        re.findall(r'"Substrait\.(?:Un|Bin)Fn\.(\w+)"', body)
    )


@needs_repo
@pytest.mark.parametrize(
    ("name", "calls", "writes"),
    [
        ("snowflakeByHand", BY_HAND, True),
        ("snowflakeUnwritten", UNWRITTEN, False),
        ("snowflakeFamiliesByHand", FAMILIES_BY_HAND, True),
        ("snowflakeFamiliesUnwritten", FAMILIES_UNWRITTEN, False),
    ],
)
def test_the_lowerings_refusals_are_the_writers(
    name: str, calls: dict[str, list[Expr]], writes: bool
) -> None:
    """The lowering says of each function it refuses whether the writer writes it (#4932)."""
    if "snowflake" not in _plugins.plugins():
        pytest.skip("the plugin is not installed, and it says which functions run")
    assert lean_list(name) == set(calls)
    wrong = [e for es in calls.values() for e in es if written(e) != writes]
    assert not wrong

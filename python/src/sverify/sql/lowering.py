"""The generated lowerings, as SQL (#241).

For each function an engine does not compute as the portable semantics does, the Lean
build generates a template and proves it gives the portable profile's outcome under
the engine's profile (DuckDB's in `engines/duckdb/Sverify/DuckDB/Lowering.lean`,
`Lowering.duckdb_exact`). `substrait-check --lowering-table` exports those
templates by engine, and this module writes one as SQL: its fields are the
arguments' SQL, its calls the engine's operators, its `CASE`s SQL's. A SQL
dialect asks it first (`Dialect.lowered`, DuckDB's and Spark's), so the
guards in the SQL are the proved ones rather than hand-written. Each table
is for the settings its engine's profile assumes.

This interpreter is trusted, as the printer is: keep it small.
"""

from __future__ import annotations

import functools
import json
import subprocess
from collections.abc import Callable, Mapping, Sequence
from typing import Any

from sverify._checker import checker_path, decode_double, run_checker

Json = Any

_EXPORT: list[Mapping[str, Json]] = []


def _export() -> Mapping[str, Json]:
    """The checker's `--lowering-table`, read once."""
    if not _EXPORT:
        out = subprocess.run(
            [str(checker_path()), "--lowering-table"], capture_output=True, text=True, check=True
        ).stdout
        _EXPORT.append(json.loads(out))
    return _EXPORT[0]


@functools.cache
def table(engine: str) -> Mapping[str, Json]:
    """An engine's templates by function (`"fdiv"`, `"fmath:sqrt"`,
    `"fit:silent:64"`, `"bit:bitwise_shift_left"`), by the export's key:
    DuckDB's at its `error_on_division_by_zero` setting (`"on"`,
    `sverify_duckdb.dialect`), `"polars"`'s (`sverify_polars.lowering`) or
    `"spark"`'s."""
    return {e["fn"]: e["template"] for e in _export()[engine]}


@functools.cache
def asks(engine: str) -> Mapping[tuple[str, str], str]:
    """What an engine's rendering of a function asks for (ruling 282's C8): the
    behaviour by function and option, from `--lowering-table`'s
    `"<engine>_asks"` (`Polars.asks`); empty for an engine without one."""
    return {(a["fn"], a["option"]): a["behaviour"] for a in _export().get(f"{engine}_asks", [])}


def round_digits(engine: str) -> int | None:
    """The most digits an engine's generated `round(x, d)` takes, from
    `--lowering-table`'s `"<engine>_round_digits"` (`Polars.roundDigitsMax`):
    the entry covers `0 ≤ d ≤` it and refuses any other `d`. None for an
    engine without one."""
    d = _export().get(f"{engine}_round_digits")
    return None if d is None else int(d)


def entry(engine: str, fn: str, **params: Any) -> Json | None:
    """One lowering table entry's template, as the checker writes it (`--entry`): the
    function by its export name, with its parameters for those that take one (`substr`'s
    `n` and `wrap`, `froundTo`'s `d`, `dtrunc`'s and `dround`'s `k`); None where the table
    has no entry. A request to the `--serve` process every check uses (`run_checker`,
    memoized), so a writer renders the proved template and rebuilds none of its own."""
    request = json.dumps({"engine": engine, "fn": fn, "params": params}, sort_keys=True)
    code, out, err = run_checker(("--entry",), request)
    if code != 0:
        raise RuntimeError(f"substrait-check --entry {request}: {err.strip()}")
    return json.loads(out)


def floor_table() -> Mapping[str, Json]:
    """The core's `FLOOR` templates as JSON by kind (`"div"`, `"mod"`, `"fmod"`),
    from the `"floor"` key (`LoweringExport.floorJson`)."""
    return _export()["floor"]


#: DuckDB's operators for the model's functions a template calls.
_BINARY = {
    "eq": "=", "lt": "<", "and": "AND", "or": "OR",
    "fadd": "+", "fsub": "-", "fmul": "*", "fdiv": "/", "fdivIeee": "/", "fmod": "%", "imod": "%",
    "bit:bitwise_and": "&", "bit:bitwise_or": "|",
    "bit:bitwise_shift_left": "<<", "bit:bitwise_shift_right": ">>",
}  # fmt: skip
_CALLS = {
    "fpow": "POWER",
    "fatan2": "ATAN2",
    "bit:bitwise_xor": "xor",
    "ffloor": "FLOOR",
    "Substrait.UnFn.fround": "ROUND",
    "Substrait.UnFn.froundEven": "ROUND_EVEN",
    "Substrait.UnFn.fceil": "CEIL",
    "Substrait.UnFn.length": "length",
}


def _hugeint(x: str) -> str:
    return f"CAST({x} AS HUGEINT)"


def _value(t: Json, consts: Sequence[float | int | None]) -> float | int | None:
    """The value of a number term when the arguments' literals decide it."""
    if "field" in t:
        i = t["field"]
        return consts[i] if i < len(consts) else None
    if "code" in t:
        return decode_double(int(t["code"]))
    if "int" in t:
        return int(t["int"])
    return None


def reduce(t: Json, consts: Sequence[float | int | None]) -> Json:
    """The condition `t` with what the literal `consts` decide written out: a
    `{"bool": …}` where they decide all of it, else `t` without its decided
    parts (None where an argument is not a literal). NaN and the codes `±1`
    (`x < 1` is `x <= 0`, below) are left to the SQL."""
    name, args = t.get("fn"), t.get("args", [])

    def known(v: bool) -> Json:
        return {"bool": v}

    if name in ("eq", "lt"):
        x, y = (_value(a, consts) for a in args)
        if x is None or y is None or x != x or y != y:
            return t
        if name == "lt" and any(a.get("code") in ("1", "-1") for a in args):
            return t
        return known(x == y if name == "eq" else x < y)
    if name in ("isNum", "isNull"):
        # A literal is a number, not NULL.
        return t if _value(args[0], consts) is None else known(name == "isNum")
    if name == "not":
        v = reduce(args[0], consts)
        return known(not v["bool"]) if "bool" in v else {**t, "args": [v]}
    if name in ("and", "or"):
        stop = name == "or"
        vs = [reduce(a, consts) for a in args]
        if any(v.get("bool") is stop for v in vs):
            return known(stop)
        if name == "and" and any(
            a.get("fn") == "isNum" and b.get("fn") == "isNull" and b["args"] == a["args"]
            for a in args
            for b in args
        ):
            return known(False)  # `isNum x` and `isNull x`
        rest = [v for v in vs if "bool" not in v]
        if not rest:
            return known(not stop)
        return rest[0] if len(rest) == 1 else {**t, "args": rest}
    return t


def render(
    fn: str,
    args: Sequence[str],
    raise_: Callable[[str, str], str],
    float_lit: Callable[[float], str],
    int_lit: Callable[[int], str],
    guards: bool = True,
    consts: Sequence[float | int | None] = (),
    *,
    engine: str,
    call: Callable[[str, list[str]], str | None] | None = None,
    date_lit: Callable[[int], str] | None = None,
) -> str | None:
    """`fn` of the arguments' SQL as its template writes it, or None where
    the engine's own function is the portable profile's (no template). `raise_` writes
    Lean's `raise`, an error with its message and the value it depends on, which
    fails on every row it's evaluated on, NULL included (`Dialect.raise_always`). Without `guards`
    (`to_sql(..., guards=False)`, for plans proved not to raise) the arms of
    a `CASE` that raise are left out: they would never be taken. That the
    templates without them still give the portable profile's rows is
    proved per engine (DuckDB's `Rel.duckdb_guardFree_sound`).
    `consts` gives the value of each argument that is a literal, else None: an
    arm of a `CASE` whose condition is false for those values is left out, and
    a true one ends the `CASE` (`reduce`).

    `engine` picks the table (`table`). `call` writes a call the engine
    spells its own way (Spark's `FLOOR` gives a `BIGINT`), or None for the
    operators below; `date_lit` writes a date by its days since 1970-01-01."""
    tmpl = table(engine).get(fn)
    if tmpl is None:
        return None
    return render_template(
        tmpl, args, raise_, float_lit, int_lit, guards, consts, call=call, date_lit=date_lit
    )


@functools.cache
def rendered(engine: str, construct: str) -> range | None:
    """The values of a family the engine's writer renders (ruling 314), from
    `--lowering-table`'s `"<engine>_renderings"` (`Lowering.duckdbRenderings`): for
    DuckDB's `round(x, d)` (`"UnFn.froundTo"`), the digits 1 to 22, where DuckDB 2.0.1
    lets the exact product decide a midpoint (duckdb-round-digits-3, #2825). None for a
    construct no rendering of a family names. A checker whose export has no renderings
    is older than the list: it raises rather than let the native call through."""
    renderings = _export().get(f"{engine}_renderings")
    if renderings is None:
        raise RuntimeError(
            f"the checker's --lowering-table has no {engine}_renderings: it predates the "
            "renderings of a family (#2838); rebuild it"
        )
    for r in renderings:
        if r["construct"] == construct and r["params"] is not None:
            lo, hi = r["params"]
            return range(lo, hi + 1)
    return None


def render_template(
    tmpl: Json,
    args: Sequence[str],
    raise_: Callable[[str, str], str],
    float_lit: Callable[[float], str],
    int_lit: Callable[[int], str],
    guards: bool = True,
    consts: Sequence[float | int | None] = (),
    *,
    call: Callable[[str, list[str]], str | None] | None = None,
    date_lit: Callable[[int], str] | None = None,
) -> str:
    """A template of the export's form as SQL (`render`'s walk), for an entry the table
    does not list by name (`entry`: DuckDB's `dtrunc`, `sverify_duckdb.dialect`)."""

    def go(t: Json) -> str:
        if "field" in t:
            return args[t["field"]]
        if "null" in t:
            return "NULL"
        if "bool" in t:
            return "TRUE" if t["bool"] else "FALSE"
        if "code" in t:
            return float_lit(decode_double(int(t["code"])))
        if "date" in t and date_lit is not None:
            return date_lit(int(t["date"]))
        if "int" in t:
            i = int(t["int"])
            # The wrap-arounds compute in 128 bits (`BinFn.dadd`, …).
            return int_lit(i) if -(2**63) <= i < 2**63 else _hugeint(str(i))
        if "if" in t:
            # A chain of `CASE`s in the `ELSE` is one `CASE`.
            whens = []
            while "if" in t:
                cond = reduce(t["if"], consts)
                if "bool" in cond:
                    t = t["then"] if cond["bool"] else t["else"]
                    continue
                if guards or t["then"].get("fn") != "raise":
                    whens.append(f"WHEN {go(cond)} THEN {go(t['then'])}")
                t = t["else"]
            last = go(t)
            return f"(CASE {' '.join(whens)} ELSE {last} END)" if whens else last
        name = t["fn"]
        if name == "Substrait.UnFn.dtrunc" and t["args"][0].get("renders") == "trunc":
            # The entry marks its argument `x − x % 10ᵏ` as DuckDB's `trunc(x)`
            # (`Lowering.dtruncJson`, duckdb-decimal-trunc, ruling 284 V4 as amended), cast
            # to a HUGEINT unless `call` names the width.
            xs = [f"trunc({go(t['args'][0]['args'][0])})"]
            return (call(name, xs) if call is not None else None) or _hugeint(xs[0])
        xs = [go(a) for a in t["args"]]
        if name == "raise":
            return raise_(t["message"], xs[0])
        if call is not None and (own := call(name, xs)) is not None:
            return own
        if name == "isNum":
            return f"({xs[0]} IS NOT NULL)"
        if name == "isNull":
            return f"({xs[0]} IS NULL)"
        if name == "not":
            return f"(NOT {xs[0]})"
        if name == "lt" and any(a.get("code") in ("1", "-1") for a in t["args"]):
            # Codes ±1 lie between 0 and the nearest doubles (the logarithms'
            # `FMath.lo?`): `x < 1` is `x <= 0`, `-1 < x` is `0 <= x`.
            zero = float_lit(0.0)
            a, b = t["args"]
            if b.get("code") in ("1", "-1"):
                return f"({xs[0]} {'<=' if b['code'] == '1' else '<'} {zero})"
            return f"({zero} {'<' if a['code'] == '1' else '<='} {xs[1]})"
        if name in ("dadd", "dsub", "dmul"):
            op = {"dadd": "+", "dsub": "-", "dmul": "*"}[name]
            return f"({_hugeint(xs[0])} {op} {xs[1]})"
        if name == "idiv":
            # DuckDB's `//` truncates integers.
            return f"({xs[0]} // {xs[1]})"
        if name.startswith("fmath:"):
            return f"{name.removeprefix('fmath:').upper()}({xs[0]})"
        if name == "Substrait.BinFn.splitFirst":
            # DuckDB's (duckdb-split-part), which the template calls only for a pattern
            # that is not empty (ruling 290).
            return f"split_part({xs[0]}, {xs[1]}, 1)"
        if name == "Substrait.UnFn.froundTo":
            return f"round({xs[0]}, {t['d']})"
        if name == "Substrait.UnFn.ftoi":
            return f"CAST({xs[0]} AS BIGINT)"
        if name == "Substrait.UnFn.ftoiOrNull":
            return f"TRY_CAST({xs[0]} AS BIGINT)"
        if name in _BINARY:
            return f"({xs[0]} {_BINARY[name]} {xs[1]})"
        if name in _CALLS:
            # DuckDB's `round_even` takes its digits: zero (D55).
            tail = ", 0" if name == "Substrait.UnFn.froundEven" else ""
            return f"{_CALLS[name]}({', '.join(xs)}{tail})"
        raise ValueError(f"lowering table: no SQL for {name}")

    return go(tmpl)

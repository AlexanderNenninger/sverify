"""Proposers: what proposes a precondition or a counterexample for an
obligation the checker leaves open, or a rewrite of a plan (#2245).

Documented and outside the 1.x promise (`docs/stability.md`); it may
change in a minor release.

A proposer only proposes. A report relies on a proposal only once it is
confirmed: a precondition by proving the postcondition again under it
(`verify` with `infer`), a counterexample by `Rel.eval`, a rewrite by the
checker replaying its script (`substrait-check --confirm`). A proposal's
`verdict` says whether it is confirmed yet: `confirmed`, `refuted`,
`unconfirmed` or `refused`, and by what.

sverify has two proposers, and `verify` runs them itself:

- `infer`: the checker's backward interval pass (`Infer.suggest`,
  `analysis/Sverify/Analysis/Infer.lean`) proposes bounds on input columns,
  and `Infer` writes them as conditions on the tables;
- `search`: the bounded search of `sverify.counterexample` proposes small
  input tables, each one evaluated by `Rel.eval`.

A package registers a proposer of its own under the entry-point group
`sverify.proposers`, as an engine registers under `sverify.engines`:

```toml
[project.entry-points."sverify.proposers"]
myproposer = "my_package:PROPOSER"
```

`proposers()` lists them; `verify` runs none but its own two yet (#2245).

A rewrite proposer (an optimizer: a join-order search, an e-graph, an agent)
has the kind `"rewrite"`. It gets the transformation as Substrait JSON, the
checker's rules, the request's keys, references and ranges, the caller's
statistics and the target engine, and proposes a `Script`: steps of those
rules, each at a position in the plan, and optionally the plan it expects.
`propose_rewrite` runs one by name and has the checker confirm its script;
nothing runs one by default, and a confirmed script changes no plan sverify
runs yet (rulings 428 and 429).
"""

from __future__ import annotations

import copy
import functools
import json
import keyword
import subprocess
import warnings
from collections.abc import Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from importlib.metadata import entry_points
from typing import Any, Literal, Protocol

from sverify import _decimals, counterexample
from sverify._checker import MAX_MAG, checker_build, checker_path, decode_double, run_checker
from sverify._plugins import _dist
from sverify._proposal import Code as Code  # documented here (`docs/stability.md`)
from sverify._proposal import Confirmation, Proposal
from sverify._unsupported import PluginConflictError, SverifyWarning
from sverify.conditions import TextFact
from sverify.report import Inferred

#: The entry-point group a package registers its proposer under.
GROUP = "sverify.proposers"

Kind = Literal["precondition", "counterexample", "rewrite"]
"""What an obligation asks for: preconditions that would prove it, input
tables on which it fails, or a rewrite of the plan."""


@dataclass(frozen=True)
class Obligation:
    """What the checker leaves open, and what a proposer needs to propose
    for it."""

    kind: Kind
    schemas: Mapping[str, Any]
    """The input tables' Ibis schemas, by name."""
    data: Mapping[str, Any]
    """The rest, by kind. A precondition: `needs`, the checker's bounds
    (`{table, col, lo, hi}`, `{table, col, ne}`, `{table, col, not_null}` or
    `{table, col, text}`). A counterexample: the keyword arguments of
    `sverify.counterexample.search` after the schemas. A rewrite: `plan`
    (the transformation, Substrait JSON), `rules` (`substrait-check
    --rules`), `keys`, `references` and `ranges` (the request's), `stats`
    (the caller's, untrusted) and `engine`."""


@dataclass(frozen=True)
class Step:
    """One step of a rewrite script: a rule's name (`substrait-check --rules`)
    at a position in the plan, the path from the root in input positions (`0`
    an operator's input or a join's left one, `1` its right one)."""

    path: tuple[int, ...]
    rule: str


@dataclass(frozen=True)
class Script:
    """A rewrite proposal: the steps, in order, and optionally the plan the
    proposer expects them to give (Substrait JSON). The checker confirms the
    plan where its replay gives it, or where #958's normal form matches it
    with the replay's result (ruling 429). A bare plan is
    `Script(steps=(), plan=...)`."""

    steps: tuple[Step, ...]
    plan: Any | None = None

    def to_json(self) -> dict[str, Any]:
        """The proposal as `--confirm` reads it."""
        out: dict[str, Any] = {
            "kind": "rewrite",
            "script": [{"path": list(s.path), "rule": s.rule} for s in self.steps],
        }
        if self.plan is not None:
            out["plan"] = self.plan
        return out


class Proposer(Protocol):
    """Proposes for the obligations of its kinds; None where it has nothing."""

    name: str
    kinds: tuple[Kind, ...]

    def propose(self, obligation: Obligation) -> Proposal | None: ...


def _nice(x: int, up: bool) -> tuple[int, str]:
    """A round number near `x`, at or above it if `up`, else at or below,
    and how to write it: `2**62`, `3 * 10**18` or `1_000`."""
    if x < 0:
        v, text = _nice(-x, not up)
        return -v, f"-{text}" if v else "0"
    if x < 10**6:
        return x, f"{x:_}"
    k = x.bit_length() - 1
    two = 2 ** (k + 1 if up and 2**k < x else k)
    e = len(str(x)) - 1
    d = x // 10**e + (1 if up and x % 10**e else 0)
    ten = d * 10**e
    better = min if up else max
    v = better(two, ten)
    if v == two:
        return v, f"2**{v.bit_length() - 1}"
    d, e = (v // 10**e, e) if v // 10**e < 10 else (1, e + 1)
    return v, (f"10**{e}" if d == 1 else f"{d} * 10**{e}")


_EPOCH = datetime(1970, 1, 1)


_US_MIN = (datetime.min - _EPOCH) // timedelta(microseconds=1)


_US_MAX = (datetime.max - _EPOCH) // timedelta(microseconds=1)


def _year_of(code: int, per_year_unit: timedelta) -> int:
    """The year of a timestamp (microseconds) or date (days) code, clamped to
    Python's years."""
    us = code * (per_year_unit // timedelta(microseconds=1))
    if us < _US_MIN:
        return 1
    if us > _US_MAX:
        return 9999
    return (_EPOCH + timedelta(microseconds=us)).year


def _names(col: str) -> tuple[str, str]:
    """How a condition names `col`: as an Ibis deferred (`_.col`, or
    `_["col"]` where it is no identifier) and as a quoted SQL identifier."""
    ref = f"_.{col}" if col.isidentifier() and not keyword.iskeyword(col) else f"_[{col!r}]"
    return ref, '"' + col.replace('"', '""') + '"'


def _null_passes(col: str, cond: Inferred) -> Inferred:
    """`cond` with its Ibis text letting NULL pass where its SQL does
    (`_.col.isnull() | ...`), so pasting the one reads as the other (#4475)."""
    ref, sql = _names(col)
    if cond.startswith(f"{sql} IS NULL OR "):
        cond.text = f"{ref}.isnull() | {cond.text}"
    return cond


def _bound_conditions(col: str, dtype: Any, lo: int | None, hi: int | None) -> list[Inferred]:
    """`lo <= col <= hi` as conditions, rounded inward to round numbers (or
    whole years), each side its own condition. Empty for a type the
    inference does not write bounds for."""
    return [_null_passes(col, c) for c in _bounds(col, dtype, lo, hi)]


def _bounds(col: str, dtype: Any, lo: int | None, hi: int | None) -> list[Inferred]:
    ref, sql = _names(col)
    # NULL cannot overflow, so a bound lets it pass.
    null = f"{sql} IS NULL OR " if dtype.nullable else ""
    out = []
    if dtype.is_integer():
        # A side at or past 64 bits holds for every integer column, and its
        # constant (2**63) would be a HUGEINT, which the lift refuses (#616).
        # A narrower column's own limits stay, the proof needs them stated,
        # each a constant of the column's type, so it is a fact about the
        # column (`v <= 127` on a TINYINT, not `v < 128`).
        if lo is not None and lo <= -(2**63):
            lo = None
        if hi is not None and hi >= 2**63 - 1:
            hi = None
        least, top = dtype.bounds.lower, dtype.bounds.upper
        if (lo is not None and lo > top) or (hi is not None and hi < least):
            return []  # no value of the type meets it: nothing to suggest
        # Next to a limit the round number can lie past it, where no value meets
        # it and 2**63 reads as a HUGEINT (#5258): the bound itself there.
        if lo is not None:
            v, text = _nice(lo, up=True)
            if lo <= least or v > top:
                v = max(lo, least)
                text = f"{v:_}"
            out.append(Inferred(f"{null}{sql} >= {v}", f"({ref} >= {text})"))
        if hi is not None:
            v, text = _nice(hi + 1, up=False)
            if hi >= top or v <= least:
                v = min(hi, top)
                out.append(Inferred(f"{null}{sql} <= {v}", f"({ref} <= {v:_})"))
            else:
                out.append(Inferred(f"{null}{sql} < {v}", f"({ref} < {text})"))
        return out
    if dtype.is_floating():
        return _double_conditions(ref, sql, null, lo, hi)
    if dtype.is_decimal() and dtype.scale is not None:
        scale = dtype.scale

        def dec(k: int) -> str:
            text = f"{_decimals.scaled(k, -scale):.{scale}f}"
            if scale == 0 and abs(k) >= 2**63:
                # A whole number past 64 bits reads as a HUGEINT, which the
                # lift refuses (#1252); cast from a string it stays a decimal.
                return f"CAST('{text}' AS DECIMAL(38, 0))"
            return text

        # Large bounds as round whole numbers (`5 * 10**35`), small ones exactly.
        if lo is not None:
            if abs(lo) >= 10 ** (scale + 6):
                v, text = _nice(-((-lo) // 10**scale), up=True)
                out.append(Inferred(f"{null}{sql} >= {dec(v * 10**scale)}", f"({ref} >= {text})"))
            else:
                out.append(Inferred(f"{null}{sql} >= {dec(lo)}", f"({ref} >= {dec(lo)})"))
        if hi is not None:
            if abs(hi) >= 10 ** (scale + 6):
                v, text = _nice(hi // 10**scale + 1, up=False)
                out.append(Inferred(f"{null}{sql} < {dec(v * 10**scale)}", f"({ref} < {text})"))
            else:
                out.append(Inferred(f"{null}{sql} <= {dec(hi)}", f"({ref} <= {dec(hi)})"))
        return out
    if dtype.is_timestamp() and dtype.timezone is None:
        unit, kind, py = timedelta(microseconds=1), "TIMESTAMP", "datetime"
    elif dtype.is_date():
        unit, kind, py = timedelta(days=1), "DATE", "date"
    else:
        return []

    def code(year: int) -> int:
        return (datetime(year, 1, 1) - _EPOCH) // unit

    def lit(year: int) -> str:
        day = date(year, 1, 1)
        return f"{kind} '{day.isoformat()}{' 00:00:00' if kind == 'TIMESTAMP' else ''}'"

    if lo is not None and hi is not None and lo > hi:
        return []  # no value meets it: nothing to suggest
    if lo is not None:
        y = _year_of(lo, unit)
        if code(y) < lo:
            y += 1
        if y > 9999 and lo > (datetime.max - _EPOCH) // unit:
            return []  # past Python's last datetime: no value meets it
        if y > 9999:
            # Inside the last year: no whole year to round up to, so the bound
            # itself, as Python's last datetime or date allows.
            exact = _EPOCH + lo * unit
            text = exact.isoformat(sep=" ") if kind == "TIMESTAMP" else exact.date().isoformat()
            parts = (*exact.timetuple()[:6], *([exact.microsecond] if exact.microsecond else []))
            args = (
                ", ".join(map(str, parts))
                if kind == "TIMESTAMP"
                else (f"{exact.year}, {exact.month}, {exact.day}")
            )
            out.append(Inferred(f"{null}{sql} >= {kind} '{text}'", f"({ref} >= {py}({args}))"))
        else:
            out.append(Inferred(f"{null}{sql} >= {lit(y)}", f"({ref} >= {py}({y}, 1, 1))"))
    if hi is not None:
        last = (
            datetime(9999, 12, 31, 23, 59, 59, 999999)
            if kind == "TIMESTAMP"
            else datetime(9999, 12, 31)
        )
        if hi >= (last - _EPOCH) // unit:
            # Up to the reference's last one (D32): 9999-12-31 itself holds.
            if kind == "TIMESTAMP":
                text, args = "9999-12-31 23:59:59.999999", "9999, 12, 31, 23, 59, 59, 999999"
            else:
                text, args = "9999-12-31", "9999, 12, 31"
            out.append(Inferred(f"{null}{sql} <= {kind} '{text}'", f"({ref} <= {py}({args}))"))
        else:
            y = _year_of(hi + 1, unit)
            out.append(Inferred(f"{null}{sql} < {lit(y)}", f"({ref} < {py}({y}, 1, 1))"))
    return out


# Codes of the smallest positive and the largest finite double.
_TINY_CODE = 1


_MAX_CODE = 2 * MAX_MAG + 1


def _double_conditions(
    ref: str, sql: str, null: str, lo: int | None, hi: int | None
) -> list[Inferred]:
    """`lo <= col <= hi` on double codes: `> 0` for the smallest positive
    double, round powers of two near ±2⁶³ (a cast to BIGINT), and the
    decoded doubles otherwise."""

    def num(x: float) -> str:
        if x.is_integer() and abs(x) >= 1e6:
            return _nice(int(x), up=x < 0)[1]
        return repr(x)

    out = []
    if lo is not None:
        if lo == _TINY_CODE:
            out.append(Inferred(f"{null}{sql} > 0", f"({ref} > 0)"))
        elif lo > -_MAX_CODE:
            x = decode_double(lo)
            out.append(Inferred(f"{null}{sql} >= {x!r}", f"({ref} >= {num(x)})"))
        else:
            x = decode_double(-_MAX_CODE)
            out.append(Inferred(f"{null}{sql} >= {x!r}", f"({ref} >= {x!r})"))
    if hi is not None:
        nxt = decode_double(hi + 1)
        if hi < _MAX_CODE and nxt.is_integer() and abs(nxt) >= 1e6:
            # Just below a round number: `< 2**63`.
            out.append(Inferred(f"{null}{sql} < {nxt!r}", f"({ref} < {num(nxt)})"))
        else:
            x = decode_double(min(hi, _MAX_CODE))
            out.append(Inferred(f"{null}{sql} <= {x!r}", f"({ref} <= {x!r})"))
    return out


def _ne_condition(col: str, dtype: Any, k: int) -> Inferred | None:
    """`col != k`, for a code `k` of the column's type (a divisor's 0)."""
    ref, sql = _names(col)
    null = f"{sql} IS NULL OR " if dtype.nullable else ""
    if dtype.is_integer():
        v = str(k)
    elif dtype.is_floating():
        v = repr(decode_double(k))
    elif dtype.is_decimal() and dtype.scale is not None:
        v = f"{_decimals.scaled(k, -dtype.scale):.{dtype.scale}f}"
    else:
        return None
    return _null_passes(col, Inferred(f"{null}{sql} <> {v}", f"({ref} != {v})"))


def _not_null_condition(col: str) -> Inferred:
    """`col IS NOT NULL` (a divisor's `COUNT` of the column)."""
    ref, sql = _names(col)
    return Inferred(f"{sql} IS NOT NULL", f"{ref}.notnull()")


def _text_condition(col: str, fact: TextFact) -> Inferred:
    """`col` holds text of the declared `fact` (NULL passes): `"ascii"`, the precondition
    under which `ILIKE`, `reverse`, `ascii` and `levenshtein` agree across engines
    (#1506); `"plain"` for a regular expression with `\\w`, `\\d`, `\\s` or `\\b`, no
    vertical tab either (`Text.classesDiffer`); `"upper_agreed"` and `"lower_agreed"`,
    in the agreed alphabet of `UPPER` or `LOWER`: no scalar the engines map differently
    (`Text.upperRaises`, `lowerRaises`, D51).
    Its SQL is DuckDB's, as every SQL condition's, and the same predicate as the writers'
    guard (`ascii_text`, `case_differs`), written here since `verify` needs no engine
    (#3396). Its Ibis form is one regular expression with the same characters."""
    from sverify.sql.core import case_class

    ref, sql = _names(col)
    if fact in ("upper_agreed", "lower_agreed"):
        which: Literal["upper", "lower"] = "upper" if fact == "upper_agreed" else "lower"
        bad = case_class(which)
        cond = f"NOT regexp_matches({sql}, '{bad}')"
    else:
        bad = r"[^\x00-\x7f]|\x0b" if fact == "plain" else r"[^\x00-\x7f]"
        cond = f"(strlen({sql}) = length({sql}))"
        if fact == "plain":
            cond = f"({cond} AND NOT ({sql} LIKE '%\x0b%'))"
    out = _null_passes(col, Inferred(f"{sql} IS NULL OR {cond}", f"(~{ref}.re_search({bad!r}))"))
    out.fact = fact
    return out


class Infer:
    """The checker's backward pass, written as conditions on the tables."""

    name = "infer"
    kinds: tuple[Kind, ...] = ("precondition",)

    def propose(self, obligation: Obligation) -> Proposal | None:
        conds = self.conditions(obligation.data["needs"], obligation.schemas)
        return Proposal(self.name, conds) if conds else None

    @staticmethod
    def conditions(needs: Sequence[dict], schemas: Mapping[str, Any]) -> dict[str, list[Inferred]]:
        """The conditions of the checker's bounds (column positions, integer
        codes as strings), per table."""
        out: dict[str, list[Inferred]] = {}
        for n in needs:
            schema = schemas.get(n["table"])
            if schema is None or n["col"] >= len(schema):
                continue
            col = list(schema)[n["col"]]
            have = out.setdefault(n["table"], [])
            if "text" in n:
                new = [_text_condition(col, n["text"])]
            elif n.get("not_null"):
                new = [_not_null_condition(col)] if schema[col].nullable else []
            elif "ne" in n:
                c = _ne_condition(col, schema[col], int(n["ne"]))
                new = [] if c is None else [c]
            else:
                lo, hi = (None if n[k] is None else int(n[k]) for k in ("lo", "hi"))
                new = _bound_conditions(col, schema[col], lo, hi)
            for c in new:
                c.column = col
            have += [c for c in new if c not in have]
        return {t: cs for t, cs in out.items() if cs}


class Search:
    """The bounded counterexample search. It evaluates every hit by
    `Rel.eval`, so a proposal comes confirmed."""

    name = "search"
    kinds: tuple[Kind, ...] = ("counterexample",)

    def propose(self, obligation: Obligation) -> Proposal | None:
        found = counterexample.search(obligation.schemas, **obligation.data)
        if found is None:
            return None
        return Proposal(self.name, found, Confirmation("confirmed", ("Rel.eval",)))


INFER = Infer()
SEARCH = Search()


def _registered() -> tuple[dict[str, Proposer], dict[str, str]]:
    """The proposers by name, and why a registered name stands for none: its
    entry point did not load, or two claim it (as `_plugins.plugins`)."""
    found: dict[str, Proposer] = {p.name: p for p in (INFER, SEARCH)}
    named: dict[str, Any] = {}
    blocked: dict[str, str] = {}
    for ep in entry_points(group=GROUP):
        if ep.name in found:
            continue
        other = named.setdefault(ep.name, ep)
        # One module:attribute twice is an editable install beside a wheel.
        if getattr(other, "value", other) != getattr(ep, "value", ep):
            blocked[ep.name] = (
                f"{_dist(other)} and {_dist(ep)} both register the proposer {ep.name!r}; "
                "a name has one proposer, so uninstall one of them"
            )
    for name, ep in named.items():
        if name in blocked:
            continue
        try:
            found[name] = ep.load()
        except Exception as err:  # noqa: BLE001 - a broken package must not break the others
            blocked[name] = f"{GROUP} entry point {name!r} ({_dist(ep)}) did not load: {err}"
    for reason in blocked.values():
        warnings.warn(reason, SverifyWarning, stacklevel=3)
    return found, blocked


def proposers() -> dict[str, Proposer]:
    """Every proposer by name: sverify's own, and those registered under
    `sverify.proposers`. A registered one with a built-in's name is skipped.
    A name that two packages register, or whose entry point does not load,
    warns and is left out."""
    return _registered()[0]


def _named(name: str) -> Proposer:
    found, blocked = _registered()
    if name in blocked:
        raise PluginConflictError(blocked[name])
    return found[name]


_NOT_A_SCRIPT = "a rewrite proposal is a Script; a bare plan is Script(steps=(), plan=...)"

#: How long `propose_rewrite` waits for a proposer, in seconds.
TIMEOUT = 60.0


def _table(flag: str) -> Any:
    """A checker table that takes no input (`--rules`), cached per checker build."""
    return _checker_table(str(checker_path()), checker_build(), flag)


@functools.cache
def _checker_table(checker: str, build: Any, flag: str) -> Any:
    out = subprocess.run(
        [checker, flag], capture_output=True, text=True, check=True, timeout=60
    ).stdout
    return json.loads(out)


def rewrite_obligation(
    report: Any, *, stats: Mapping[str, Any] | None = None, engine: str | None = None
) -> Obligation:
    """What a rewrite proposer gets for a report's transformation."""
    contract = report._contract or {}
    if "transform" not in contract:
        raise ValueError("the report has no transformation to rewrite")
    # Copies: a proposer must not edit the request `confirm` sends, or the
    # cached rule table.
    data = copy.deepcopy(
        {
            "plan": contract["transform"],
            "rules": _table("--rules"),
            **{k: contract.get(k, {}) for k in ("keys", "references", "ranges")},
        }
    )
    data |= {"stats": dict(stats or {}), "engine": engine}
    return Obligation("rewrite", dict(report.inputs), data)


def confirm(report: Any, script: Script) -> tuple[Confirmation, Any]:
    """The checker's verdict on a rewrite script for a report's
    transformation, and the plan it returns: the one it accepted, or the
    transformation as written."""
    from sverify.engine import checker_failed

    request = {**(report._contract or {}), "proposal": script.to_json()}
    code, out, err = run_checker(("--confirm",), json.dumps(request))
    if code != 0:
        raise checker_failed("--confirm", err)
    answer = json.loads(out)
    verdict = Confirmation(
        answer["verdict"], tuple(answer["proved_by"]), answer["reason"], answer.get("bound")
    )
    return verdict, answer["plan"]


def propose_rewrite(
    report: Any,
    proposer: str | Proposer,
    *,
    stats: Mapping[str, Any] | None = None,
    engine: str | None = None,
    timeout: float = TIMEOUT,
) -> Proposal | None:
    """Run a rewrite proposer on a report's transformation and have the
    checker confirm what it proposes.

    None where the proposer proposes nothing, fails or takes longer than
    `timeout` seconds: a proposer is outside the trusted base, and the report
    stays as it was. A thread cannot be stopped, so a proposer past its
    timeout runs on in the background and its result is dropped. A proposal
    that is not a `Script` is refused; a bare plan is `Script(steps=(),
    plan=...)`, which #958's normal form confirms (ruling 429).

    The proposer gets copies, so nothing it does to them reaches the report.

    The proposal it returns is also recorded on the report, in
    `Report.rewrites.proposals`; a None return records nothing. The record
    changes no plan a run takes.
    """
    p = _named(proposer) if isinstance(proposer, str) else proposer
    if "rewrite" not in p.kinds:
        raise ValueError(f"the proposer {p.name} does not propose rewrites")
    obligation = rewrite_obligation(report, stats=stats, engine=engine)
    pool = ThreadPoolExecutor(max_workers=1)
    try:
        found = pool.submit(p.propose, obligation).result(timeout=timeout)
    except FutureTimeout:
        return None
    except Exception:  # noqa: BLE001 - a proposer's failure leaves the report as it was
        return None
    finally:
        pool.shutdown(wait=False, cancel_futures=True)
    if found is None:
        return None
    if not isinstance(found.value, Script):
        out = Proposal(found.proposer, found.value, Confirmation("refused", reason=_NOT_A_SCRIPT))
    else:
        verdict, plan = confirm(report, found.value)
        out = Proposal(found.proposer, found.value, verdict, plan)
    report._proposals.append(out)
    return out

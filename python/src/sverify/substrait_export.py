"""Export a verified plan to any Substrait consumer, with its contract (#664).

`Report.to_substrait` returns the plan the checker verified, written for a
conforming consumer of Substrait 0.106:

- every function call names its YAML's URN, its compound name
  (`add:i64_i64`) and its output type (`_substrait_extensions.json`, from
  the YAMLs);
- every option the proof depends on (`Report._depends`) is pinned in the
  call's options, at the portable profile's behaviour, so the consumer cannot
  choose differently (`overflow`, `rounding`, `on_division_by_zero`, …);
- where Substrait has no option for a choice the proof uses (a spec gap,
  `docs/upstream/bugs/ST-*.json`), the gap is handled in one of three ways:
  the portable semantics raises there, and the contract's preconditions rule those
  inputs out (`unexercised`); the plan is rewritten into well-specified
  Substrait (`shims`); or the consumer's result equals the portable profile's up
  to an observation the postconditions allow (`up_to`). Otherwise the
  export is refused with the gap named (`ExportError`).

The contract travels in the plan's `advanced_extensions.optimization` as an
`io.sverify.substrait.v1.Contract` message (`contract.proto`, next to this
module): the preconditions, declared and inferred, and the postconditions,
each in the user's terms and as a Substrait plan, and a manifest. A consumer
that does not know the message ignores it, as Substrait's docs allow for an
optimization. `Report.from_substrait` reads both back and proves the contract again
with the checker.
"""

from __future__ import annotations

import copy
import dataclasses
import functools
import json
import re
from collections.abc import Iterator, Mapping, Sequence
from datetime import timedelta
from importlib import resources
from typing import TYPE_CHECKING, Any, Literal

from sverify import _meta, _reply
from sverify._plan_read import column_names, function_names
from sverify._unsupported import SverifyError
from sverify._verdict import contract_facts, contract_request
from sverify.plan_json import field_ref

if TYPE_CHECKING:
    import ibis

    from sverify.report import Report

#: The Substrait version the export writes, the one `Profile.substrait` reads.
SUBSTRAIT_VERSION = (0, 106, 0)
#: The Substrait revisions a manifest may name: those sverify has written in a
#: format `read` reads. A release that moves `SUBSTRAIT_VERSION` adds the old one.
READABLE_SUBSTRAIT = frozenset({SUBSTRAIT_VERSION})
#: The protobuf package and type URL of the contract message.
PACKAGE = "io.sverify.substrait.v1"
TYPE_URL = f"type.googleapis.com/{PACKAGE}.Contract"
#: The version of the manifest's format. Format 2 says `semantics` and
#: `equivalence` where format 1 said `profile` and `observation`; format 3
#: (1.0) says `lenses`, `lenses_components` and `up_to[].lenses` where
#: format 2 said `equivalence` (`Report.lenses`); `read` reads all three.
FORMAT = 3

Json = dict[str, Any]
Format = Literal["json", "binary"]
Shims = Literal["apply", "annotate", "refuse"]
SHIMS: tuple[Shims, ...] = ("apply", "annotate", "refuse")

#: The spec gaps behind the options Substrait leaves open
#: (`engines/substrait/Sverify/Substrait/Profile.lean`, `docs/core-semantics.md`).
GAPS: Mapping[str, str] = {
    "shift_range": "ST-1",
    "stat_degenerate": "ST-3",
    "nan_equality": "ST-4",
    "nan_order": "ST-4",
    "nan_creation": "ST-5",
    "float_to_int": "ST-6",
    "cast_failure": "ST-6",
    "null_order": "ST-7",
    "decimal_rescale": "ST-8",
    "float_overflow": "ST-9",
}
#: Functions whose meaning a spec gap leaves open whatever the options say.
FUNCTION_GAPS: Mapping[str, str] = {"upper": "ST-10", "lower": "ST-10"}
#: sverify's names of Substrait functions whose YAML names differ, where the
#: two mean the same.
ALIASES: Mapping[str, str] = {
    "bitwise_shift_left": "shift_left",
    "bitwise_shift_right": "shift_right",
    "character_length": "char_length",
    "btrim": "trim",
    "str_concat": "concat",
    # sverify's skip a NULL; Substrait's plain names give NULL for one (#5905).
    "greatest": "greatest_skip_null",
    "least": "least_skip_null",
}


#: The exit of an export refusal that no option lifts: the proved plan as an
#: engine's SQL.
_TO_SQL = "report.to_sql(dialect) writes the proved plan for an engine instead"
_MALFORMED = (
    "the plan is malformed or outside what to_substrait reads; export a plan sverify produced"
)
_INTERNAL = (
    "this is an internal error in to_substrait's tables: report it at "
    "https://github.com/AlexanderNenninger/sverify/issues"
)
_REBUILD = "rebuild substrait-check from the same commit as sverify"


class ExportError(SverifyError, ValueError):
    """The plan has no conforming Substrait form that keeps its proof: the
    message names the reason, the spec gap where there is one, and the exit."""

    code = "export_refused"

    def __init__(self, message: str, hint: str | None = None):
        super().__init__(f"{message}; {hint}" if hint else message)


# -- the YAML table -----------------------------------------------------------


@functools.cache
def _extensions() -> dict[str, list[Json]]:
    path = resources.files("sverify").joinpath("_substrait_extensions.json")
    text = path.read_text(encoding="utf-8")
    return json.loads(text)["functions"]


# -- types --------------------------------------------------------------------

#: Substrait JSON type keys, as the YAMLs name them.
_JSON_TO_YAML = {
    "bool": "boolean",
    "i8": "i8",
    "i16": "i16",
    "i32": "i32",
    "i64": "i64",
    "fp32": "fp32",
    "fp64": "fp64",
    "string": "string",
    "binary": "binary",
    "date": "date",
    "intervalYear": "interval_year",
    "intervalDay": "interval_day",
    "intervalCompound": "interval_compound",
    "uuid": "uuid",
    "fixedChar": "fixedchar",
    "varchar": "varchar",
    "fixedBinary": "fixedbinary",
    "decimal": "decimal",
    "precisionTime": "precision_time",
    "precisionTimestamp": "precision_timestamp",
    "precisionTimestampTz": "precision_timestamp_tz",
    "struct": "struct",
    "list": "list",
    "map": "map",
}
_YAML_TO_JSON = {v: k for k, v in _JSON_TO_YAML.items()}

#: The short names of the compound function names (Substrait's
#: `extensions/index.md`).
_SHORT = {
    "boolean": "bool",
    "i8": "i8",
    "i16": "i16",
    "i32": "i32",
    "i64": "i64",
    "fp32": "fp32",
    "fp64": "fp64",
    "string": "str",
    "binary": "vbin",
    "timestamp": "ts",
    "timestamp_tz": "tstz",
    "date": "date",
    "time": "time",
    "interval_year": "iyear",
    "interval_day": "iday",
    "interval_compound": "icompound",
    "uuid": "uuid",
    "fixedchar": "fchar",
    "varchar": "vchar",
    "fixedbinary": "fbin",
    "decimal": "dec",
    "precision_time": "pt",
    "precision_timestamp": "pts",
    "precision_timestamp_tz": "ptstz",
    "struct": "struct",
    "list": "list",
    "map": "map",
}


#: The types with a `precision` parameter.
_PRECISIONED = frozenset(
    {"precision_time", "precision_timestamp", "precision_timestamp_tz", "interval_day"}
)


@dataclasses.dataclass(frozen=True)
class Ty:
    """A type: its YAML name and parameters (integers or types)."""

    name: str
    params: tuple[Any, ...] = ()
    #: An integer the checker takes for a 64-bit one though its type is narrower: a
    #: division of it states no width in the written plan (Lean's `Expr.bits`, #5552).
    wide: bool = dataclasses.field(default=False, compare=False)

    def json(self) -> Json:
        key = _YAML_TO_JSON.get(self.name)
        if key is None:
            raise ExportError(
                f"to_substrait cannot write the type {self.name}",
                hint=_INTERNAL,
            )
        body: Json = {"nullability": "NULLABILITY_NULLABLE"}
        p = self.params
        if self.name == "decimal":
            body.update(precision=p[0], scale=p[1])
        elif self.name in _PRECISIONED:
            body["precision"] = p[0] if p else 6
        elif self.name in ("varchar", "fixedchar", "fixedbinary"):
            body["length"] = p[0]
        elif self.name == "list":
            body["type"] = p[0].json()
        elif self.name == "struct":
            body["types"] = [t.json() for t in p]
        elif self.name == "map":
            body.update(key=p[0].json(), value=p[1].json())
        return {key: body}


def ty_of(j: Json) -> Ty:
    """A Substrait JSON type as a `Ty`."""
    [(key, body)] = [(k, v) for k, v in j.items() if k != "typeVariationReference"]
    name = _JSON_TO_YAML.get(key)
    if name is None:
        raise ExportError(
            f"to_substrait cannot read the type {key}",
            hint=_MALFORMED,
        )
    body = body or {}
    if name == "decimal":
        return Ty(name, (int(body.get("precision", 0)), int(body.get("scale", 0))))
    if name in ("precision_time", "precision_timestamp", "precision_timestamp_tz", "interval_day"):
        return Ty(name, (int(body.get("precision", 6)),))
    if name in ("varchar", "fixedchar", "fixedbinary"):
        return Ty(name, (int(body.get("length", 0)),))
    if name == "list":
        return Ty(name, (ty_of(body["type"]),))
    if name == "struct":
        return Ty(name, tuple(ty_of(t) for t in body.get("types", [])))
    if name == "map":
        return Ty(name, (ty_of(body["key"]), ty_of(body["value"])))
    return Ty(name)


# -- the YAMLs' type expressions ---------------------------------------------

# The two-character operators first, so `!=` is no `!`. A name may hold `!`
# (a user type's `u!name`), but neither start with it, so `!x` is a negation,
# nor end with it, so `a!=b` is a comparison.
_TOKEN = re.compile(
    r"\s*(\d+|&&|\|\||[<>=!]=|[A-Za-z_][A-Za-z_0-9]*(?:![A-Za-z_0-9]+)*|[-+*/(),?:<>!])"
)


def _tokens(s: str) -> list[str]:
    out, i = [], 0
    s = s.strip()
    while i < len(s):
        m = _TOKEN.match(s, i)
        if not m:
            raise ExportError(
                f"cannot read the YAML expression {s!r}",
                hint=_INTERNAL,
            )
        out.append(m.group(1))
        i = m.end()
    return out


class _Expr:
    """A recursive-descent reader of the YAMLs' derivation expressions: types
    (`decimal<P1,S1>`, `any1`, `list<any1>`), integers, `min`/`max`, the
    arithmetic and comparison operators and `c ? a : b`."""

    def __init__(self, text: str, env: Mapping[str, Any]):
        self.t = _tokens(text)
        self.i = 0
        self.env = env

    def peek(self) -> str | None:
        return self.t[self.i] if self.i < len(self.t) else None

    def take(self, tok: str | None = None) -> str:
        cur = self.peek()
        if cur is None or (tok is not None and cur != tok):
            raise ExportError(
                f"cannot read the YAML expression {' '.join(self.t)!r}",
                hint=_INTERNAL,
            )
        self.i += 1
        return cur

    def expr(self) -> Any:
        c = self.disj()
        if self.peek() == "?":
            self.take("?")
            a = self.expr()
            self.take(":")
            b = self.expr()
            return a if c else b
        return c

    def disj(self) -> Any:
        v = self.conj()
        while self.peek() == "||":
            self.take()
            w = self.conj()
            v = bool(v) or bool(w)
        return v

    def conj(self) -> Any:
        v = self.cmp()
        while self.peek() == "&&":
            self.take()
            w = self.cmp()
            v = bool(v) and bool(w)
        return v

    def cmp(self) -> Any:
        v = self.add()
        ops = {
            "<": lambda a, b: a < b,
            ">": lambda a, b: a > b,
            "<=": lambda a, b: a <= b,
            ">=": lambda a, b: a >= b,
            "==": lambda a, b: a == b,
            "!=": lambda a, b: a != b,
        }
        if self.peek() in ops:
            op = ops[self.take()]
            return op(v, self.add())
        return v

    def add(self) -> Any:
        v = self.mul()
        while self.peek() in ("+", "-"):
            op = self.take()
            w = self.mul()
            v = v + w if op == "+" else v - w
        return v

    def mul(self) -> Any:
        v = self.unary()
        while self.peek() in ("*", "/"):
            op = self.take()
            w = self.unary()
            v = v * w if op == "*" else int(v / w)
        return v

    def unary(self) -> Any:
        if self.peek() == "-":
            self.take()
            return -self.unary()
        if self.peek() == "!":
            self.take()
            return not self.unary()
        return self.primary()

    def primary(self) -> Any:
        tok = self.take()
        if tok == "(":
            v = self.expr()
            self.take(")")
            return v
        if tok.isdigit():
            return int(tok)
        low = tok.lower()
        if low in ("min", "max") and self.peek() == "(":
            self.take("(")
            args = [self.expr()]
            while self.peek() == ",":
                self.take()
                args.append(self.expr())
            self.take(")")
            return min(args) if low == "min" else max(args)
        if low in ("true", "false"):
            return low == "true"
        if self.peek() == "?" and self._is_nullable_marker():
            self.take("?")
        if self.peek() == "<" and _type_name(low) in _TYPE_NAMES:
            self.take("<")
            params = [self.param()]
            while self.peek() == ",":
                self.take()
                params.append(self.param())
            self.take(">")
            return Ty(_type_name(low), tuple(params))
        if tok in self.env:
            return self.env[tok]
        if low in self.env:
            return self.env[low]
        return Ty(_type_name(low))

    def _is_nullable_marker(self) -> bool:
        nxt = self.t[self.i + 1] if self.i + 1 < len(self.t) else None
        return nxt in (None, "<", ",", ">")

    def param(self) -> Any:
        # A parameter is a type or an integer expression.
        return self.add()


#: The YAMLs' type names that take parameters or stand alone.
_TYPE_NAMES = frozenset(_JSON_TO_YAML.values()) | {"timestamp", "timestamp_tz", "time"}


def _type_name(low: str) -> str:
    return {"bool": "boolean", "str": "string", "dec": "decimal"}.get(low, low)


def _strip_nullable(s: str) -> str:
    return re.sub(r"\?(?=<|$|,|>)", "", s.strip())


def _parse_type(s: str) -> Any:
    return _Expr(_strip_nullable(s), {}).expr()


def _match(decl: Any, actual: Ty, env: dict[str, Any]) -> bool:
    """Does `actual` match the declared type `decl`, binding its variables?"""
    if isinstance(decl, Ty) and decl.name.startswith("any") and not decl.params:
        key = decl.name
        if key in env:
            return env[key] == actual
        env[key] = actual
        return True
    if isinstance(decl, Ty) and decl.name.startswith("u!"):
        return False
    if not isinstance(decl, Ty) or decl.name != actual.name:
        # A type variable of a parameter: matched below.
        return False
    if not decl.params:
        return True
    if len(decl.params) != len(actual.params):
        return False
    for d, a in zip(decl.params, actual.params, strict=True):
        if isinstance(d, Ty) and isinstance(a, Ty):
            if not _match(d, a, env):
                return False
        elif isinstance(d, Ty) and not d.params and isinstance(a, int):
            # A variable such as P1.
            if d.name in env and env[d.name] != a:
                return False
            env[d.name] = a
        elif isinstance(d, int):
            if d != a:
                return False
        else:
            return False
    return True


def _decl(arg_type: str) -> Any:
    # Variables keep their spelling: `P1` must not become a type `p1`.
    return _Expr(_strip_nullable(arg_type), _Vars()).expr()


class _Vars(dict):
    """An environment that reads every identifier that names no type as a
    type variable, so that `decimal<P1,S1>` keeps `P1` and `S1` as names to
    bind."""

    def __contains__(self, key: object) -> bool:
        return isinstance(key, str) and _type_name(key.lower()) not in _TYPE_NAMES

    def __getitem__(self, key: str) -> Any:
        return Ty(key)


def _return(impl: Json, env: Mapping[str, Any]) -> Ty:
    """The impl's return type, its derivation evaluated with `env`."""
    lines = [ln.strip() for ln in impl["return"].splitlines() if ln.strip()]
    scope: dict[str, Any] = dict(env)
    for ln in lines[:-1]:
        name, _, rhs = ln.partition("=")
        scope[name.strip()] = _Expr(rhs, scope).expr()
    out = _Expr(_strip_nullable(lines[-1]), scope).expr()
    if not isinstance(out, Ty):
        raise ExportError(
            f"the return type {impl['return']!r} is not a type",
            hint=_INTERNAL,
        )
    return _close(out, scope)


def _close(t: Ty, env: Mapping[str, Any]) -> Ty:
    if t.name.startswith("any") and not t.params:
        bound = env.get(t.name)
        if not isinstance(bound, Ty):
            raise ExportError(
                f"the return type {t.name} is not bound",
                hint=_INTERNAL,
            )
        return bound
    params = []
    for p in t.params:
        if isinstance(p, Ty) and not p.params and p.name in env and isinstance(env[p.name], int):
            params.append(env[p.name])
        elif isinstance(p, Ty) and not p.params and p.name.upper() in env:
            params.append(env[p.name.upper()])
        elif isinstance(p, Ty):
            params.append(_close(p, env))
        else:
            params.append(p)
    return Ty(t.name, tuple(params))


def _short(arg: Json) -> str:
    if "enum" in arg:
        return "req"
    decl = _parse_type(arg["type"])
    name = decl.name if isinstance(decl, Ty) else str(decl)
    if name.startswith("any"):
        return "any"
    if name.startswith("u!"):
        return name
    return _SHORT.get(name, name)


@dataclasses.dataclass(frozen=True)
class Resolved:
    """A call's impl: its URN, compound name, output type and options."""

    urn: str
    compound: str
    output: Ty
    options: Mapping[str, Sequence[str]]


def _impls(name: str) -> list[Json]:
    """The YAMLs' impls of `name`, in the order the export tries them: `count` and
    friends of `functions_aggregate_decimal_output` return a decimal, so the
    generic YAML's come first."""
    impls = _extensions().get(name, [])
    return sorted(impls, key=lambda i: i["urn"].endswith("decimal_output"))


def _compound(name: str, impl: Json) -> str:
    """The impl's compound name, such as `add:i64_i64`."""
    decls = impl["args"]
    return f"{name}:{'_'.join(_short(d) for d in decls)}" if decls else name


def _exported_urn(compound: str) -> str | None:
    """The URN the export writes for the function `compound`; None for one it never
    writes, such as a function that takes a lambda."""
    name = compound.partition(":")[0]
    for impl in _impls(name):
        if any(a.get("type", "").startswith("func<") for a in impl["args"]):
            continue
        if _compound(name, impl) == compound:
            return impl["urn"]
    return None


def _check_urns(plan: Json) -> None:
    """Each function of an imported plan has the URN the export writes for it. The
    checker reads a function by its name, so another extension's `add` would be
    taken for Substrait's (#6433, ruling 638)."""
    urns: dict[int, set[str]] = {}
    for u in plan.get("extensionUrns", []):
        urns.setdefault(u.get("extensionUrnAnchor", 0), set()).add(u.get("urn", ""))
    for x in plan.get("extensions", []):
        if (f := x.get("extensionFunction")) is None:
            continue
        name = f.get("name", "")
        want = _exported_urn(name)
        got = urns.get(f.get("extensionUrnReference", 0), set())
        if want is not None and got == {want}:
            continue
        declared = " and ".join(map(repr, sorted(got)))
        raise ValueError(
            f"the plan's function {name!r} "
            + (f"is from the extension {declared}" if got else "names no extension URN")
            + (
                f"; sverify reads it from {want!r}"
                if want
                else "; sverify exports no such function"
            )
            + ". Import a plan that `to_substrait` wrote"
        )


def resolve(name: str, kinds: Sequence[str], args: Sequence[Ty | str]) -> Resolved:
    """The YAML impl of `name` for these argument types (`str`: an enum
    argument's value)."""
    impls = [i for i in _impls(name) if i["kind"] in kinds]
    if not impls:
        gap = FUNCTION_GAPS.get(name)
        raise ExportError(
            f"{name} is not a function of Substrait's YAMLs"
            + (f" ({gap})" if gap else "")
            + f": a conforming consumer would not know it; {_TO_SQL}"
        )
    for impl in impls:
        decls = impl["args"]
        variadic = impl.get("variadic")
        if variadic is None and len(decls) != len(args):
            continue
        if variadic is not None and (not decls or len(args) < max(variadic, len(decls) - 1)):
            continue
        env: dict[str, Any] = {}
        ok = True
        for k, a in enumerate(args):
            d = decls[min(k, len(decls) - 1)]
            if "enum" in d:
                ok = isinstance(a, str) and a in d["enum"]
            else:
                ok = isinstance(a, Ty) and _match(_decl(d["type"]), a, env)
            if not ok:
                break
        if not ok:
            continue
        return Resolved(
            impl["urn"], _compound(name, impl), _return(impl, env), impl.get("options") or {}
        )
    shown = ", ".join(a if isinstance(a, str) else _show(a) for a in args)
    raise ExportError(
        f"no impl of {name} in Substrait's YAMLs takes ({shown}); "
        "cast the arguments to the types of one of its impls"
    )


def _show(t: Ty) -> str:
    if not t.params:
        return t.name
    return f"{t.name}<{', '.join(_show(p) if isinstance(p, Ty) else str(p) for p in t.params)}>"


# -- the plan: types, URNs, compound names ------------------------------------


@dataclasses.dataclass
class Call:
    """A function call of the exported plan, as `_Typer` found it."""

    node: Json
    """The call's JSON (scalarFunction, measure, windowFunction), edited in place."""
    name: str
    """sverify's name of the function, by which `_groups` finds its options (`ALIASES`)."""
    resolved: Resolved
    args: tuple[Ty | str, ...]
    holder: Json | None = None
    """The expression the call is (`{"scalarFunction": node}`); None for
    measures and window functions."""


@dataclasses.dataclass
class Agg:
    """An aggregate relation of the plan, as `_Typer` found it."""

    container: Json
    """The relation (`{"aggregate": body}`), edited in place by shims."""
    body: Json
    key_types: list[Ty]


#: The anchors `_canonical` declares `is_nan` and `add` under, before the
#: anchors are renumbered.
_IS_NAN, _ADD = -1, -2

#: The written plan's operations whose double result may be `-0.0` or a
#: negative NaN under IEEE arithmetic (the writer's `.fadd`, `.fneg`,
#: `.fmath` and the rest, `Functions.lean`).
_DOUBLE_OPS = frozenset(
    {
        "add", "subtract", "multiply", "divide", "sverify_fmod", "power", "atan2", "logb",
        "negate", "floor", "ceil", "round", "sqrt", "exp", "ln", "log10", "log2", "sin",
        "cos", "tan", "asin", "acos", "atan",
    }
)  # fmt: skip
_FP64 = Ty("fp64")
#: Marks a call `_canonical` wrote or wrapped, which it leaves as it is.
_DONE = "__sverify_canonical"


class _Typer:
    """Types every expression of a written plan, and rewrites each call to
    name its impl: a new anchor per URN and compound name, and its output
    type."""

    def __init__(self, plan: Json, *, wrap: bool = True):
        self.plan = plan
        self.names = function_names(plan)
        self.anchors: dict[tuple[str, str], int] = {}
        self.calls: list[Call] = []
        self.canonical = False
        """Whether the plan canonicalises doubles (`_canonical`)."""
        self.wrap = wrap
        """Whether to canonicalise doubles: off while `_peek` types a copy, and
        on every pass after the first, which typed and wrapped them already."""
        self.aggregates: list[Agg] = []
        self.sorts: list[tuple[Json, Ty]] = []
        self.casts: list[tuple[Json, Ty]] = []

    def anchor(self, r: Resolved) -> int:
        key = (r.urn, r.compound)
        if key not in self.anchors:
            self.anchors[key] = len(self.anchors) + 1
        return self.anchors[key]

    # relations

    def rel(self, r: Json) -> list[Ty]:
        if len(r) != 1:
            raise ExportError(
                f"cannot read the relation {sorted(r)}",
                hint=_MALFORMED,
            )
        [(kind, body)] = r.items()
        out = self._rel(kind, body)
        if kind == "aggregate":
            self.aggregates.append(Agg(r, body, self._keys))
        emit = (body.get("common") or {}).get("emit")
        if emit is not None:
            out = [out[i] for i in emit.get("outputMapping", [])]
        return out

    def _rel(self, kind: str, b: Json) -> list[Ty]:
        if kind == "read":
            return [ty_of(t) for t in b["baseSchema"]["struct"].get("types", [])] + self._exprs(
                b, [ty_of(t) for t in b["baseSchema"]["struct"].get("types", [])]
            )
        if kind in ("filter", "fetch", "sort"):
            cols = self.rel(b["input"])
            if kind == "filter":
                self.expr(b["condition"], cols)
            if kind == "fetch":
                for k in ("offsetExpr", "countExpr"):
                    if k in b:
                        self.expr(b[k], cols)
            for s in b.get("sorts", []):
                self._sort(s, cols)
            return cols
        if kind == "project":
            cols = self.rel(b["input"])
            return cols + [self.expr(e, cols) for e in b.get("expressions", [])]
        if kind == "aggregate":
            cols = self.rel(b["input"])
            keys = [self.expr(e, cols) for e in b.get("groupingExpressions", [])]
            for g in b.get("groupings", []):
                for e in g.get("groupingExpressions", []):
                    keys.append(self.expr(e, cols))
            ms = [self.measure(m, cols) for m in b.get("measures", [])]
            self._keys = keys
            order = []
            for g in b.get("groupings", []):
                for k in g.get("expressionReferences", []):
                    if int(k) not in order:
                        order.append(int(k))
            if b.get("groupingExpressions"):
                keys = [keys[k] for k in order]
            return keys + ms
        if kind in ("join", "cross"):
            left, right = self.rel(b["left"]), self.rel(b["right"])
            cols = left + right
            for k in ("expression", "postJoinFilter"):
                if k in b:
                    self.expr(b[k], cols)
            if b.get("type") in (
                "JOIN_TYPE_LEFT_SEMI",
                "JOIN_TYPE_LEFT_ANTI",
                "JOIN_TYPE_SEMI",
                "JOIN_TYPE_ANTI",
            ):
                return left
            return cols
        if kind == "set":
            outs = [self.rel(i) for i in b["inputs"]]
            if any(o != outs[0] for o in outs[1:]):
                outs = self._one_set_type(b, outs)
            return outs[0]
        raise ExportError(
            f"the plan has a {kind} relation, which to_substrait does not write for "
            f"other consumers yet; {_TO_SQL}"
        )

    def _one_set_type(self, b: Json, outs: list[list[Ty]]) -> list[list[Ty]]:
        """Give every input of a set relation one schema, which Substrait asks
        (#1904): an input whose integer column is narrower than another's, or whose
        decimal column is, at the same scale, gets a projection casting it to the
        widest, which changes no value. Other differences stay a refusal."""
        n = len(outs[0])
        if any(len(o) != n for o in outs):
            raise ExportError(
                "the inputs of a set relation differ in their column count",
                hint=_MALFORMED,
            )
        target = []
        for j in range(n):
            cs = [o[j] for o in outs]
            if (width := _widest(cs)) is not None:
                target.append(width)
                continue
            wide = max(cs, key=lambda t: t.params[0] if t.name == "decimal" else 0)
            if any(
                c != wide
                and not (c.name == wide.name == "decimal" and c.params[1] == wide.params[1])
                for c in cs
            ):
                raise ExportError(
                    "the inputs of a set relation differ in their column types (for example "
                    "a decimal and an integer), which Substrait does not allow (#1904); "
                    f"{_TO_SQL}"
                )
            target.append(wide)
        for k, o in enumerate(outs):
            todo = [j for j in range(n) if o[j] != target[j]]
            if not todo:
                continue
            exprs = [_cast(field_ref(j), target[j]) for j in todo]
            mapping = [n + todo.index(j) if j in todo else j for j in range(n)]
            b["inputs"][k] = {
                "project": {
                    "common": {"emit": {"outputMapping": mapping}},
                    "input": b["inputs"][k],
                    "expressions": exprs,
                }
            }
        return [target for _ in outs]

    def _exprs(self, b: Json, cols: list[Ty]) -> list[Ty]:
        if "filter" in b:
            self.expr(b["filter"], cols)
        vt = b.get("virtualTable")
        if vt:
            for row in vt.get("expressions", []):
                for f in row.get("fields", []):
                    self.expr(f, cols)
        return []

    def _sort(self, s: Json, cols: list[Ty]) -> None:
        if (
            s.get("direction", "SORT_DIRECTION_UNSPECIFIED") == "SORT_DIRECTION_UNSPECIFIED"
            and "comparisonFunctionReference" not in s
        ):
            # ST-7: an unspecified direction leaves the NULL order open.
            raise ExportError(
                "a sort key has no direction (ST-7): Substrait leaves its NULL order open",
                hint="give the sort key a direction (asc or desc)",
            )
        self.sorts.append((s, self.expr(s["expr"], cols)))

    # expressions

    @staticmethod
    def _one_branch_type(slots: list[tuple[Json, str]], outs: list[Ty]) -> None:
        """Give an `ifThen`'s branches, each a clause and its key, one type, which
        Substrait asks of them (#862): integers take the widest one's (#5557), and
        a NULL the writer could not type (it writes i64) and a decimal literal
        written at the precision of its digits take the other branches' type, at
        the same scale. None changes a value."""
        pairs = list(zip((at[key] for at, key in slots), outs, strict=True))
        typed = [t for b, t in pairs if "literal" not in b]
        typed = typed or [t for b, t in pairs if "null" not in b["literal"]]
        wide = _widest([t for b, t in pairs if "null" not in b.get("literal", {})])
        if wide is not None:
            typed = [wide]
        if not typed or any(t != typed[0] for t in typed):
            return
        target = typed[0]
        for i, (at, key) in enumerate(slots):
            lit = at[key].get("literal", {})
            if outs[i] == target:
                continue
            if "null" in lit:
                at[key]["literal"] = {"null": target.json()}
            elif wide is not None:
                at[key] = _widened(at[key], outs[i], target)
            elif (
                "decimal" in lit
                and target.name == "decimal"
                and outs[i].params[1] == target.params[1]
                and outs[i].params[0] <= target.params[0]
            ):
                lit["decimal"]["precision"] = target.params[0]
            else:
                continue
            outs[i] = target

    def expr(self, e: Json, cols: list[Ty], checked: Ty | None = None) -> Ty:
        """The type of `e`; `checked`: the type a cast right around it raises at."""
        if "selection" in e:
            sel = e["selection"]
            if "rootReference" not in sel and "expression" not in sel:
                raise ExportError(f"to_substrait does not write outer references yet; {_TO_SQL}")
            t: Ty = (
                self.expr(sel["expression"], cols)
                if "expression" in sel
                else Ty("struct", tuple(cols))
            )
            ref = sel.get("directReference")
            of_row = "expression" not in sel  # the next step picks a column of the row
            while ref:
                if "structField" in ref:
                    sf = ref["structField"]
                    t = t.params[int(sf.get("field", 0))]
                    t = t if of_row else _taken_wide(t)
                    ref = sf.get("child")
                elif "listElement" in ref:
                    t = _taken_wide(t.params[0])
                    ref = ref["listElement"].get("child")
                else:
                    raise ExportError(
                        f"cannot read the reference {sorted(ref)}",
                        hint=_MALFORMED,
                    )
                of_row = False
            return t
        if "literal" in e:
            return _literal(e["literal"])
        if "cast" in e:
            to = ty_of(e["cast"]["type"])
            raises = e["cast"].get("failureBehavior") != "FAILURE_BEHAVIOR_RETURN_NULL"
            t = self.expr(e["cast"]["input"], cols, to if raises else None)
            self.casts.append((e["cast"], t))
            if (
                e["cast"].get("failureBehavior", "FAILURE_BEHAVIOR_UNSPECIFIED")
                == "FAILURE_BEHAVIOR_UNSPECIFIED"
            ):
                # ST-6: the reference throws (the parser's default).
                e["cast"]["failureBehavior"] = "FAILURE_BEHAVIOR_THROW_EXCEPTION"
            return to
        if "scalarFunction" in e:
            f = e["scalarFunction"]
            name = self.names.get(f.get("functionReference", 0), "")
            if (
                not f.pop(_DONE, False)
                and self.wrap
                and name.split(":")[0] in _DOUBLE_OPS
                and self._peek(e, cols) == _FP64
            ):
                self._canonical(e)
                return self.expr(e, cols)
            return self.call(f, cols, ("scalar",), holder=e, checked=checked)
        if "windowFunction" in e:
            w = e["windowFunction"]
            for p in w.get("partitions", []):
                self.expr(p, cols)
            for s in w.get("sorts", []):
                self._sort(s, cols)
            return self.call(w, cols, ("window", "aggregate"))
        if "ifThen" in e:
            it = e["ifThen"]
            outs = []
            for c in it.get("ifs", []):
                self.expr(c["if"], cols)
                outs.append(self.expr(c["then"], cols))
            slots = [(c, "then") for c in it.get("ifs", [])]
            if "else" in it:
                outs.append(self.expr(it["else"], cols))
                slots.append((it, "else"))
            wide = any(t.wide for t in outs)
            self._one_branch_type(slots, outs)
            return _taken_wide(outs[0]) if wide else outs[0]
        if "singularOrList" in e:
            s = e["singularOrList"]
            self.expr(s["value"], cols)
            for o in s.get("options", []):
                self.expr(o, cols)
            return Ty("boolean")
        if "nested" in e:
            n = e["nested"]
            if "list" in n:
                ts = [self.expr(v, cols) for v in n["list"].get("values", [])]
                return Ty("list", (ts[0],))
            if "struct" in n:
                return Ty(
                    "struct", tuple(self.expr(v, cols) for v in n["struct"].get("fields", []))
                )
        raise ExportError(
            f"to_substrait does not write {sorted(e)[0]} expressions for other consumers yet; "
            + _TO_SQL
        )

    def _peek(self, e: Json, cols: list[Ty]) -> Ty:
        """The type of `e`, from a copy typed apart: `e` and this typer stay
        as they were."""
        t = copy.copy(self)
        t.names, t.anchors = dict(self.names), dict(self.anchors)
        t.calls, t.aggregates, t.sorts, t.casts = [], [], [], []
        t.wrap = False
        return t.expr(copy.deepcopy(e), cols)

    def _canonical(self, e: Json) -> None:
        """A double operation `x` as the portable semantics has its result, with one
        zero and one NaN (ST-4): `y = x + 0.0` has no `-0.0`, and
        `if is_nan(y) then NaN else y` makes every NaN the positive one."""
        fp64 = {"literal": {"fp64": 0.0}}
        nan = {"literal": {"fp64": "NaN"}}

        orig = copy.deepcopy(e)

        def y() -> Json:
            x = copy.deepcopy(orig)
            x["scalarFunction"][_DONE] = True
            args = [{"value": x}, {"value": fp64}]
            return {"scalarFunction": {"functionReference": _ADD, "arguments": args, _DONE: True}}

        self.names[_IS_NAN], self.names[_ADD] = "is_nan", "add"
        test = {"scalarFunction": {"functionReference": _IS_NAN, "arguments": [{"value": y()}]}}
        e.clear()
        e["ifThen"] = {"ifs": [{"if": test, "then": nan}], "else": y()}
        self.canonical = True

    def measure(self, m: Json, cols: list[Ty]) -> Ty:
        if "filter" in m:
            self.expr(m["filter"], cols)
        f = m["measure"]
        for s in f.get("sorts", []):
            self._sort(s, cols)
        return self.call(f, cols, ("aggregate",))

    def call(
        self,
        f: Json,
        cols: list[Ty],
        kinds: Sequence[str],
        holder: Json | None = None,
        checked: Ty | None = None,
    ) -> Ty:
        name = self.names.get(f.get("functionReference", 0))
        if name is None:
            raise ExportError(
                f"the plan calls an undeclared function {f.get('functionReference')}",
                hint=_MALFORMED,
            )
        own = name.split(":")[0]
        base = ALIASES.get(own, own)
        if base in FUNCTION_GAPS:
            raise ExportError(
                f"{base} maps non-ASCII text by a rule Substrait leaves open "
                f"({FUNCTION_GAPS[base]}, docs/upstream/bugs/{FUNCTION_GAPS[base]}.json); {_TO_SQL}"
            )
        args: list[Ty | str] = []
        for a in f.get("arguments", []):
            if "value" in a:
                args.append(self.expr(a["value"], cols))
            elif "enum" in a:
                args.append(a["enum"])
            elif "type" in a:
                args.append(ty_of(a["type"]))
            else:
                raise ExportError(
                    f"cannot read an argument of {base}",
                    hint=_MALFORMED,
                )
        if base in _COMPARISONS and len(args) == 2 and args[0] != args[1]:
            args = self._unify(f, args)
        args = self._one_width(f, base, kinds, args, checked)
        if base in ("shift_left", "shift_right") and len(args) == 2 and args[1] == Ty("i64"):
            # The YAML's count is an `i32`. The cast raises only on counts
            # outside `[0, 63]`, where the reference raises (ST-1).
            arg = f["arguments"][1]
            arg["value"] = _cast(arg["value"], Ty("i32"))
            args[1] = Ty("i32")
        r = resolve(base, kinds, args)
        f["functionReference"] = self.anchor(r)
        f["outputType"] = r.output.json()
        self.calls.append(Call(f, own, r, tuple(args), holder))
        wide = any(isinstance(a, Ty) and a.wide for a in args)
        return _taken_wide(r.output) if wide or base not in _OPERAND_WIDE else r.output

    def _unify(self, f: Json, args: list[Ty | str]) -> list[Ty | str]:
        """A comparison's arguments cast to a common type where the writer
        relies on the consumer's coercion (a decimal against an integer, two
        integer widths): each cast widens exactly."""
        a, b = args
        if not (isinstance(a, Ty) and isinstance(b, Ty)):
            return args
        common = _common(a, b)
        if common is None:
            return args
        for k, t in enumerate((a, b)):
            if t != common:
                arg = f["arguments"][k]
                arg["value"] = _cast(arg["value"], common)
        return [common, common]

    def _one_width(
        self, f: Json, base: str, kinds: Sequence[str], args: list[Ty | str], checked: Ty | None
    ) -> list[Ty | str]:
        """A call's integer arguments cast to the width the written plan computes at.

        The written form states no type (`docs/trusted-base.md`): `+`, `-`, `*`, a negation
        and a left shift are 64-bit over columns of any width, and a narrower check is the
        cast right around the call, at its operands' width. Typed by its arguments alone, the
        call would be narrow (#5557), and so would a division with an operand that the
        checker takes for 64 bits (`Ty.wide`). Any other call is written as it stands, or at
        its widest argument's width where Substrait has none of mixed widths."""
        n = 1 if base == "shift_left" else len(args)
        width = _widest(args[:n])
        if width is None:
            return args
        if base == "shift_left":
            width = Ty("i64")
        elif base in _WIDE_ARITHMETIC or (
            base == "divide" and any(isinstance(t, Ty) and t.wide for t in args)
        ):
            if checked != width and not _narrow_overflow(f):
                width = Ty("i64")
        elif _known(base, kinds, args):
            return args
        for arg, t in zip(f["arguments"][:n], args[:n], strict=True):
            if isinstance(t, Ty):  # each is, or there would be no widest
                arg["value"] = _widened(arg["value"], t, width)
        return [width] * n + args[n:]

    def run(self) -> None:
        for rel in self.plan.get("relations", []):
            root = rel.get("root") or {}
            self.rel(root.get("input") or rel.get("rel"))
        urns = sorted({u for u, _ in self.anchors})
        anchor_of = {u: k + 1 for k, u in enumerate(urns)}
        self.plan["extensionUrns"] = [{"extensionUrnAnchor": anchor_of[u], "urn": u} for u in urns]
        self.plan["extensions"] = [
            {
                "extensionFunction": {
                    "extensionUrnReference": anchor_of[u],
                    "functionAnchor": a,
                    "name": c,
                }
            }
            for (u, c), a in sorted(self.anchors.items(), key=lambda kv: kv[1])
        ]


_COMPARISONS = frozenset(
    {"equal", "not_equal", "lt", "gt", "lte", "gte", "is_distinct_from", "is_not_distinct_from"}
)
_INT_DIGITS = {"i8": 3, "i16": 5, "i32": 10, "i64": 19}
_INT_ORDER = ("i8", "i16", "i32", "i64")
#: The arithmetic the written form means at 64 bits, unless a cast around it says less.
_WIDE_ARITHMETIC = frozenset({"add", "subtract", "multiply", "negate"})
#: The calls whose integer result the checker takes at its operands' width; at 64 bits for any
#: other (Lean's `Expr.bits`, `Measure.bits` and `WinFn.bits`).
_OPERAND_WIDE = frozenset(
    {"modulus", "divide", "min", "max", "lag", "lead", "first_value", "last_value", "nth_value"}
)


def _taken_wide(t: Ty) -> Ty:
    """`t`, taken for 64 bits where it is a narrower integer."""
    return dataclasses.replace(t, wide=True) if t.name in ("i8", "i16", "i32") else t


def _widest(ts: Sequence[Ty | str]) -> Ty | None:
    """The widest of integer types; None where one is no integer."""
    if not ts or any(not isinstance(t, Ty) or t.name not in _INT_ORDER for t in ts):
        return None
    return max((t for t in ts if isinstance(t, Ty)), key=lambda t: _INT_ORDER.index(t.name))


def _widened(e: Json, was: Ty, to: Ty) -> Json:
    """The integer `e` of type `was` at the width of `to`, no narrower."""
    if was == to:
        return e
    if "literal" in e and was.name in e["literal"]:
        return {"literal": {to.name: e["literal"][was.name]}}
    return _cast(e, to)


def _narrow_overflow(f: Json) -> bool:
    """Does the call wrap or saturate, which it does at its operands' width?"""
    return any(
        o["name"] == "overflow" and {"SILENT", "SATURATE"} & set(o["preference"])
        for o in f.get("options", [])
    )


def _known(name: str, kinds: Sequence[str], args: Sequence[Ty | str]) -> bool:
    """Has Substrait an impl of `name` for these argument types?"""
    try:
        resolve(name, kinds, args)
    except ExportError:
        return False
    return True


def _common(a: Ty, b: Ty) -> Ty | None:
    """The type both widen to exactly, if there is one."""
    if a.name in _INT_DIGITS and b.name in _INT_DIGITS:
        return max(a, b, key=lambda t: _INT_ORDER.index(t.name))
    if {a.name, b.name} <= {"decimal", *_INT_DIGITS}:

        def ps(t: Ty) -> tuple[int, int]:
            return (t.params[0], t.params[1]) if t.name == "decimal" else (_INT_DIGITS[t.name], 0)

        (p1, s1), (p2, s2) = ps(a), ps(b)
        scale = max(s1, s2)
        prec = max(p1 - s1, p2 - s2) + scale
        if prec > 38:
            return None
        return Ty("decimal", (prec, scale))
    return None


def _cast(e: Json, t: Ty) -> Json:
    return {
        "cast": {
            "type": t.json(),
            "input": e,
            "failureBehavior": "FAILURE_BEHAVIOR_THROW_EXCEPTION",
        }
    }


def _literal(lit: Json) -> Ty:
    keys = [k for k in lit if k not in ("nullable", "typeVariationReference")]
    if not keys:
        raise ExportError(
            "a literal without a value",
            hint=_MALFORMED,
        )
    k = keys[0]
    v = lit[k]
    simple = {
        "boolean": "boolean",
        "i8": "i8",
        "i16": "i16",
        "i32": "i32",
        "i64": "i64",
        "fp32": "fp32",
        "fp64": "fp64",
        "string": "string",
        "binary": "binary",
        "date": "date",
        "intervalYearToMonth": "interval_year",
        "uuid": "uuid",
    }
    if k in simple:
        return Ty(simple[k])
    if k == "decimal":
        return Ty("decimal", (int(v.get("precision", 0)), int(v.get("scale", 0))))
    if k in ("precisionTimestamp", "precisionTimestampTz", "precisionTime"):
        name = {
            "precisionTimestamp": "precision_timestamp",
            "precisionTimestampTz": "precision_timestamp_tz",
            "precisionTime": "precision_time",
        }[k]
        return Ty(name, (int(v.get("precision", 6)),))
    if k == "intervalDayToSecond":
        return Ty("interval_day", (int(v.get("precision", 6)),))
    if k == "intervalCompound":
        return Ty("interval_compound")
    if k == "null":
        return ty_of(v)
    if k == "emptyList":
        return Ty("list", (ty_of(v["type"]),))
    if k == "list":
        return Ty("list", (_literal(v["values"][0]),))
    if k == "struct":
        return Ty("struct", tuple(_literal(f) for f in v.get("fields", [])))
    if k in ("varChar", "fixedChar"):
        return Ty("string")
    raise ExportError(
        f"to_substrait cannot type the literal {k}",
        hint=_MALFORMED,
    )


# -- the options --------------------------------------------------------------


def _groups(call: Call) -> set[str]:
    """The function groups of `Functions.lean` a call belongs to, from its
    name and the kind of its arguments."""
    from sverify import routes

    rows = [r for r in routes._functions_json() if r.get("name") == call.name and r.get("group")]
    tys = [a for a in call.args if isinstance(a, Ty)]
    names = {t.name for t in tys}
    fp = bool(names & {"fp32", "fp64"})
    prefix = (
        "fp."
        if fp
        else "dec."
        if "decimal" in names
        else "time."
        if names
        & {
            "date",
            "precision_timestamp",
            "precision_timestamp_tz",
            "interval_day",
            "interval_year",
            "precision_time",
        }
        else "int."
        if names & {"i8", "i16", "i32", "i64"}
        else None
    )
    if call.name == "avg" and "decimal" not in names:
        # `parseMeasure` reads `avg`'s options as of doubles.
        return {r["group"] for r in rows if r["group"] == "agg.fsum"} or {r["group"] for r in rows}
    narrowed = [r for r in rows if (r.get("reads") == "float") == fp]
    rows = narrowed or rows
    if call.resolved and call.name in _AGG_NAMES and len(rows) > 1:
        mark = ".f" if fp else ".d" if "decimal" in names else ".i"
        rows = [r for r in rows if mark in r["group"]] or rows
    if prefix is not None and any(r["group"].startswith(prefix) for r in rows):
        rows = [r for r in rows if r["group"].startswith(prefix)]
    return {r["group"] for r in rows}


_AGG_NAMES = frozenset({"sum", "sum0", "min", "max"})


def _yaml_names() -> dict[str, str | None]:
    """sverify's option ids, each with its name in Substrait's YAMLs (None:
    sverify's own)."""
    from sverify import routes

    return {o["id"]: o.get("substrait") for o in routes._options_json().get("options", [])}


@dataclasses.dataclass
class Handling:
    """What the export did at the options the proof depends on."""

    pinned: list[Json] = dataclasses.field(default_factory=list)
    unexercised: list[Json] = dataclasses.field(default_factory=list)
    up_to: list[Json] = dataclasses.field(default_factory=list)
    shims: list[Json] = dataclasses.field(default_factory=list)
    assumptions: list[Json] = dataclasses.field(default_factory=list)


def _dependencies(plan_json: str) -> list[Json]:
    from sverify.engine import run_checker

    code, out, err = run_checker(("--dependencies",), plan_json)
    if code != 0:
        raise ExportError(
            f"substrait-check --dependencies failed: {(err or out).strip()}",
            hint=_REBUILD,
        )
    return json.loads(out).get("options", [])


#: The mark `_project_inputs` gives a projection of a plan's copy.
_MARK = "sverify_mark"


def _project_inputs(plan: Json) -> list[list[Ty]]:
    """The column types of the input of each projection of `plan` (`_substrait_ranges.Inputs`)."""
    from sverify._substrait_ranges import rels

    marked = copy.deepcopy(plan)
    for k, r in enumerate(rels(marked["relations"], "project")):
        r["project"][_MARK] = k
    found: dict[int, list[Ty]] = {}

    class Typer(_Typer):
        def _rel(self, kind: str, b: Json) -> list[Ty]:
            out = super()._rel(kind, b)
            if _MARK in b:
                found[b[_MARK]] = out[: len(out) - len(b.get("expressions", []))]
            return out

    Typer(marked, wrap=False).run()
    return [found[k] for k in range(len(found))]


def _without_guards(report: Report) -> tuple[Json, list[Json]]:
    """`report`'s plan without the guards of its RANGE frames, and those frames, once the
    checker's own answer has no raise left: an issue that a check of the run covers
    (`split_assumed`) counts, since an export has no run (ruling 633 R2)."""
    from sverify import _substrait_ranges
    from sverify.engine import run_checker

    assert report.internal_plan is not None
    found = _substrait_ranges.without_guards(json.loads(report.internal_plan), _project_inputs)
    if found is None:
        raise ExportError(
            "the plan has a RANGE frame over an integer key without the check of its bound that "
            "this version of sverify writes",
            hint="verify the query again and export that report",
        )
    if found[1]:
        request = report._contract
        code, out, err = run_checker(("--contract",), json.dumps(request))
        if code not in (0, 4):
            raise ExportError(f"substrait-check --contract failed: {err.strip()}", hint=_REBUILD)
        issues = _reply.contract(request or {}, json.loads(out))["issues"]
        if any(i["kind"] == "raised" for i in issues):
            keys = " and ".join(dict.fromkeys(f["key"] for f in found[1]))
            raise ExportError(
                f"a RANGE frame's bound over {keys} may leave the key's type unless a check of "
                "the run passes, which an export doesn't make",
                hint=f"state a bound on {keys} in requires=, or {_TO_SQL}",
            )
    return found


def _pin(report: Report, plan: str, typer: _Typer, shims: Shims) -> Handling:
    """Pin every option the proof of `plan` depends on, and account for the rest."""
    from sverify import _substrait_shims, routes
    from sverify.report import INFINITE

    calls = typer.calls
    canonical = typer.canonical
    builder = _substrait_shims.Builder(typer.plan)
    applied_by: dict[Any, Json | None] = {}

    def run_shim(o: str) -> Json | None:
        fn = _substrait_shims.SHIMS.get(o)
        if fn is None:
            return None
        if fn not in applied_by:
            applied_by[fn] = fn(typer, builder)
        return applied_by[fn]

    h = Handling()
    reads = _dependencies(plan)
    used = (
        {(d.get("group"), d["option"]) for d in report._depends}
        if report._depends is not None
        else {(r["group"], r["option"]) for r in reads}
    )
    yaml_name = _yaml_names()
    by_key: dict[tuple[str, str], list[Json]] = {}
    for r in reads:
        if (r["group"], r["option"]) in used or (None, r["option"]) in used:
            by_key.setdefault((r["group"], r["option"]), []).append(r)
    rows = []
    for (g, o), rs in by_key.items():
        ref = list(dict.fromkeys(b for r in rs for b in r["reference"]["allows"]))
        sub = rs[0]["substrait"]["choice"] or {}
        prefs: list[str] = []
        yname = yaml_name.get(o)
        if sub.get("kind") == "asked" and yname is not None:
            values = sub.get("behaviours") or []
            prefs = [b for b in ref if b in values]
            if rs[0].get("tool") == "raise" and "ERROR" in prefs:
                # Where the reference raises, the consumer raises first.
                prefs = ["ERROR", *(b for b in prefs if b != "ERROR")]
            targets = [c for c in calls if g in _groups(c)]
            if prefs and targets and all(yname in c.resolved.options for c in targets):
                for c in targets:
                    _set_option(c.node, yname, prefs)
                h.pinned.append(
                    {
                        "group": g,
                        "option": o,
                        "yaml_option": yname,
                        "values": prefs,
                        "functions": sorted({c.resolved.compound for c in targets}),
                    }
                )
            else:
                prefs = []
        rows.append(
            {
                "group": g,
                "option": o,
                "behaviours": ref,
                "preferences": prefs or sorted({p for r in rs for p in r.get("preferences", [])}),
                "tool": rs[0].get("tool"),
            }
        )
    result = routes.lean_transfer(
        "reference",
        "substrait",
        [{k: r[k] for k in ("group", "option", "behaviours", "preferences")} for r in rows],
    )
    if result is None:
        raise ExportError(
            "this checker has no transfer check (substrait-check --transfer)",
            hint=_REBUILD,
        )
    tool = {(r["group"], r["option"]): r["tool"] for r in rows}
    assumed_options = set()
    for i in report.assumed:
        assumed_options.add("float_overflow" if i.kind == INFINITE else "overflow")
    problems = []
    for f in result["failures"]:
        if "function" in f:
            problems.append(f"{f['function']} has no Substrait form")
            continue
        g, o = f.get("group"), f["option"]
        gap = GAPS.get(o)
        where = f"{g}'s {o}" if g else o
        r = routes.row("substrait", g, o) or {}
        uses = f.get("from") or []
        if (
            o in ("zero_sign", "nan_kind")
            and canonical
            and g not in ("rel.keys", "rel.sort", "cmp")
        ):
            # The exported plan canonicalises each double an operation gives
            # (`_Typer._canonical`): one zero and one NaN, as the reference
            # has.
            _note(
                h.shims,
                {
                    "option": "zero_sign/nan_kind",
                    "gap": "ST-4",
                    "shim": "x + 0.0, then if is_nan(y) then NaN else y, after each "
                    "double operation that can give -0.0 or a NaN",
                    "source": "written plan",
                },
            )
            continue
        if tool.get((g, o)) == "leave_open":
            # The reference leaves the choice open too: the proof covers
            # every behaviour, Substrait's among them.
            h.unexercised.append(
                {"group": g, "option": o, "why": "the portable semantics leaves it open as well"}
            )
            continue
        if (
            o == "rounding"
            and list(uses) == ["TIE_TO_EVEN"]
            and (g or "").startswith(("fp.", "agg.f"))
        ):
            # A double operation whose YAML has no `rounding` option: fp64 is
            # IEEE 754's (`type_classes.md`), whose default rounding is ties
            # to even (ST-9).
            h.up_to.append(
                {
                    "group": g,
                    "option": o,
                    "gap": "ST-9",
                    "lenses": {},
                    "why": "IEEE 754's default rounding, which fp64 follows; tested, "
                    "not stated by the YAML",
                }
            )
            continue
        if tool.get((g, o)) == "raise":
            # The reference raises there, and the plan is proved not to on
            # inputs that meet the preconditions, which the export ships: a
            # consumer never meets the choice. An assumed issue at the option
            # is a precondition too (`Report.assumed`, shipped as "assumed").
            h.unexercised.append(
                {
                    "group": g,
                    "option": o,
                    **({"gap": gap} if gap else {}),
                    "why": "the portable semantics raises there, and the preconditions rule those "
                    "inputs out"
                    + ("; an assumed precondition covers it" if o in assumed_options else ""),
                }
            )
            continue
        if o == "decimal_rescale" and (done := run_shim(o)) is not None:
            # No rewrite: the plan never rescales (every mode).
            h.unexercised.append({"group": g, "option": o, "gap": gap, "why": done["shim"]})
            continue
        observed = None
        if r.get("class") in ("refines_up_to", "approx") and r.get("q") is not None:
            from sverify.observation import from_json

            q = from_json(r["q"])
            missed = q.coarser_than(report.lenses)
            if not missed:
                h.up_to.append({"group": g, "option": o, "lenses": r["q"]})
                continue
            if missed == ["floats"] and q.floats == "plan" and (met := _plan_bound_met(report)):
                # D25: the consumer adds in its own order, within the plan's
                # proved bound, which meets the postconditions' tolerance.
                h.up_to.append({"group": g, "option": o, "lenses": {"floats": met}})
                continue
            observed = (
                f"{where}: a Substrait consumer agrees with the portable semantics only up to {q}, "
                f"and the postconditions observe its {', '.join(missed)} ({report.lenses}); "
                f"state {', '.join(missed)} in sv.equivalent(...)"
            )
        # A cast of a double to a decimal: Substrait leaves open which value is
        # rounded too, so the assumption and the refusal name it (ruling 278).
        ftod = g == "cast.dec" and _substrait_shims.double_to_decimal(typer)
        if shims == "annotate":
            h.assumptions.append(
                {
                    "group": g,
                    "option": o,
                    **({"gap": gap} if gap else {}),
                    "assumes": uses,
                    "text": f"the consumer gives {', '.join(uses)} at {where}"
                    + (f", and {_substrait_shims.DOUBLE_TO_DECIMAL}" if ftod else ""),
                }
            )
            continue
        if shims == "apply" and (done := run_shim(o)) is not None:
            h.shims.append({"group": g, "option": o, **({"gap": gap} if gap else {}), **done})
            continue
        if observed is not None:
            problems.append(observed)
            continue
        problems.append(
            f"{where}: Substrait allows {', '.join(f.get('to') or ['any behaviour'])} where the "
            f"proof uses {', '.join(uses)}"
            + (
                "; a cast of a double to a decimal leaves open which value is rounded and how"
                if ftod
                else ""
            )
            + (f" ({gap}, docs/upstream/bugs/{gap}.json)" if gap else "")
            + (
                "; no shim writes it for this plan: export with shims='annotate' to ship it "
                "as an assumption"
                if shims == "apply"
                else "; export with shims='apply' or 'annotate'"
                if shims == "refuse"
                else ""
            )
        )
    if problems:
        raise ExportError(
            "refused for Substrait: " + "; ".join(problems),
            hint=f"change what the reasons name, or {_TO_SQL}",
        )
    return h


def _note(rows: list[Json], row: Json) -> None:
    if row not in rows:
        rows.append(row)


def _set_option(f: Json, name: str, prefs: Sequence[str]) -> None:
    opts = f.setdefault("options", [])
    for o in opts:
        if o.get("name") == name:
            # A preference the plan states (Lean wrote it) stays first.
            o["preference"] = list(dict.fromkeys([*o.get("preference", []), *prefs]))
            return
    opts.append({"name": name, "preference": list(prefs)})


# -- the contract message -----------------------------------------------------


@functools.cache
def _messages() -> tuple[type, type]:
    """`Contract` and `Condition` (`contract.proto`), built in the default
    descriptor pool next to Substrait's own messages."""
    from google.protobuf import descriptor_pb2, descriptor_pool, message_factory, struct_pb2
    from substrait import plan_pb2

    pool = descriptor_pool.Default()
    name = f"{PACKAGE}.Contract"
    try:
        pool.FindMessageTypeByName(name)
    except KeyError:
        F = descriptor_pb2.FieldDescriptorProto
        fdp = descriptor_pb2.FileDescriptorProto(
            name="io/sverify/substrait/v1/contract.proto",
            package=PACKAGE,
            syntax="proto3",
            dependency=[plan_pb2.DESCRIPTOR.name, struct_pb2.DESCRIPTOR.name],
        )

        def field(msg, n, num, typ, label=F.LABEL_OPTIONAL, type_name=None):
            f = msg.field.add(name=n, number=num, type=typ, label=label)
            if type_name:
                f.type_name = type_name

        c = fdp.message_type.add(name="Contract")
        field(c, "manifest", 1, F.TYPE_MESSAGE, type_name=".google.protobuf.Struct")
        field(c, "requires", 2, F.TYPE_MESSAGE, F.LABEL_REPEATED, f".{PACKAGE}.Condition")
        field(c, "ensures", 3, F.TYPE_MESSAGE, F.LABEL_REPEATED, f".{PACKAGE}.Condition")
        d = fdp.message_type.add(name="Condition")
        field(d, "text", 1, F.TYPE_STRING)
        field(d, "table", 2, F.TYPE_STRING)
        field(d, "kind", 3, F.TYPE_STRING)
        field(d, "inferred", 4, F.TYPE_BOOL)
        field(d, "plan", 5, F.TYPE_MESSAGE, type_name=".substrait.Plan")
        field(d, "entry", 6, F.TYPE_MESSAGE, type_name=".google.protobuf.Value")
        field(d, "proved", 7, F.TYPE_BOOL)
        pool.Add(fdp)
    contract = message_factory.GetMessageClass(pool.FindMessageTypeByName(name))
    condition = message_factory.GetMessageClass(pool.FindMessageTypeByName(f"{PACKAGE}.Condition"))
    return contract, condition


def _text_fact(text: str, entry: Json) -> Any:
    """A text column's fact read back: the inferred condition the export
    recorded, which a run checks by its SQL (#862)."""
    from sverify.conditions import Inferred

    out = Inferred(entry["sql"], text)
    out.column, out.fact = entry["column"], entry["fact"]
    return out


#: A relation's kind in protobuf JSON: the one key that is not `common`.
_REL_KINDS = frozenset(
    {"read", "filter", "fetch", "aggregate", "sort", "join", "project", "set", "cross"}
    | {"extensionSingle", "extensionMulti", "extensionLeaf", "reference", "write", "ddl"}
    | {"hashJoin", "mergeJoin", "nestedLoopJoin", "window", "exchange", "expand", "update"}
)


def _well_formed(node: Any) -> Any:
    """`node` (a plan or part of one, changed in place) in the form
    `substrait-validator` checks (#862), with the same meaning:

    * a project with no expressions, the writer's way to put an emit on any
      relation, becomes that emit on its input (composed with the input's
      own), since a `ProjectRel` takes one or more expressions;
    * a typed NULL literal's type is nullable;
    * a virtual table's literal is nullable where its column is, so that each
      row has the schema's type."""
    if isinstance(node, list):
        for v in node:
            _well_formed(v)
        return node
    if not isinstance(node, dict):
        return node
    for v in node.values():
        _well_formed(v)
    if isinstance(node.get("null"), dict):  # a typed NULL literal
        for t in node["null"].values():
            if isinstance(t, dict):
                t.setdefault("nullability", "NULLABILITY_NULLABLE")
    proj = node.get("project")
    if isinstance(proj, dict) and not proj.get("expressions") and "input" in proj:
        inner = proj["input"]
        (kind,) = [k for k in inner if k in _REL_KINDS] or [None]
        mapping = proj.get("common", {}).get("emit", {}).get("outputMapping")
        if kind is not None and mapping is not None:
            common = inner[kind].setdefault("common", {})
            below = common.get("emit", {}).get("outputMapping")
            if below is not None:
                mapping = [below[int(i)] for i in mapping]
            common.pop("direct", None)
            common["emit"] = {"outputMapping": mapping}
            del node["project"]
            node.update(inner)
    read = node.get("read")
    if isinstance(read, dict) and "virtualTable" in read:
        types = read.get("baseSchema", {}).get("struct", {}).get("types", [])
        nullable = [
            next(iter(t.values()), {}).get("nullability") == "NULLABILITY_NULLABLE" for t in types
        ]
        for row in read["virtualTable"].get("expressions", []):
            for f, n in zip(row.get("fields", []), nullable, strict=False):
                lit = f.get("literal")
                if n and isinstance(lit, dict) and "null" not in lit:
                    lit["nullable"] = True
    return node


def _plan_message(plan: Json) -> Any:
    from google.protobuf import json_format
    from substrait import plan_pb2

    try:
        return json_format.ParseDict(_well_formed(copy.deepcopy(plan)), plan_pb2.Plan())
    except json_format.ParseError as e:
        raise ExportError(
            f"the plan is not Substrait {_version()}: {e}",
            hint="export a plan sverify produced, or fix the field the error names",
        ) from e


def _plan_dict(msg: Any) -> Json:
    from google.protobuf import json_format

    return json_format.MessageToDict(msg)


def _version() -> str:
    return ".".join(map(str, SUBSTRAIT_VERSION))


#: The largest integer a protobuf `Struct`'s double holds exactly.
_EXACT_INTEGER = 2**53


def _table_condition_json(c: Any) -> Json:
    fields: dict[str, Any] = {}
    for f in dataclasses.fields(c):
        v = getattr(c, f.name)
        if isinstance(v, int) and not isinstance(v, bool) and abs(v) > _EXACT_INTEGER:
            raise ExportError(
                f"{type(c).__name__}.{f.name} = {v} is more than 2**53, which the export's number "
                "type (a double) would round and so change the contract",
                hint="use a bound of at most 2**53",
            )
        fields[f.name] = (
            v.total_seconds()
            if isinstance(v, timedelta)
            else list(v)
            if isinstance(v, tuple)
            else v
        )
    return {"class": type(c).__name__, "fields": fields}


def _table_condition(j: Mapping[str, Any]) -> Any:
    from sverify import conditions

    allowed = {"Unique", "References", "ArrivesWithin", "MaxRows", "RowsPer", "NonOverlapping"}
    cls = j.get("class")
    if cls not in allowed:
        raise ValueError(f"unknown table condition {cls!r}")
    fields = dict(j.get("fields") or {})
    if cls == "References" and ("col" in fields or "other" in fields):
        raise ValueError(
            "this export has a foreign key with one column (`col`, `other`), as sverify "
            "before 0.9 wrote it, and this version reads `cols` and `others`: export the "
            "report again with sverify 0.9 or later, or this version "
            "(docs/upgrading.md, 'References has cols, table and others')"
        )
    if cls == "ArrivesWithin":
        fields["lateness"] = timedelta(seconds=fields["lateness"])
    for k in ("cols", "others"):
        if k in fields:
            fields[k] = tuple(fields[k])
    if "n" in fields:
        fields["n"] = int(fields["n"])
    return getattr(conditions, cls)(**fields)


def _condition(plan: Json, name: str | None = None) -> Json:
    """A condition's plan, as Lean writes it and with URNs, compound names
    and output types; a postcondition's column is named by its label."""
    from sverify.engine import written_plan

    out = _conform(json.loads(written_plan(json.dumps(plan))))
    if name is not None:
        out["relations"][0]["root"]["names"] = [name]
    return out


def _conform(plan: Json) -> Json:
    """`plan` with URNs, compound names and output types."""
    out = copy.deepcopy(plan)
    _Typer(out).run()
    return out


# -- the export ---------------------------------------------------------------


def export(report: Report, format: Format = "json", *, shims: Shims = "apply") -> str | bytes:
    """`Report.to_substrait`: see there."""
    _check_format(format)
    plan, contract = _export(report, shims)
    msg = _plan_message(plan)
    from google.protobuf import any_pb2, json_format

    packed = any_pb2.Any()
    packed.Pack(contract, type_url_prefix="type.googleapis.com/")
    msg.advanced_extensions.optimization.append(packed)
    # A plan declares the `Any` messages it carries (#862).
    msg.expected_type_urls.append(TYPE_URL)
    if format == "binary":
        return msg.SerializeToString(deterministic=True)
    return json_format.MessageToJson(msg, sort_keys=True)


def contract_json(report: Report, *, shims: Shims = "apply") -> Json:
    """`Report.substrait_contract`: the contract as JSON, for a sidecar."""
    from google.protobuf import json_format

    _, contract = _export(report, shims)
    return json_format.MessageToDict(contract)


def _refuse_unverified(report: Report) -> None:
    if report.internal_plan is None or report._contract is None:
        raise ExportError(
            "this report has no plan to export: it was not made by sv.verify",
            hint="export a report that sv.verify returned",
        )
    if not report._proved:
        raise ExportError(
            "not verified: " + "; ".join(report._unproved_reasons()),
            hint="fix what it names and verify again",
        )


def _export(report: Report, shims: Shims = "apply") -> tuple[Json, Any]:
    import ibis
    from google.protobuf import struct_pb2

    from sverify import routes
    from sverify._substrait_ranges import without_guards
    from sverify._text_conditions import declared_text
    from sverify.conditions import Inferred, TableCondition, label
    from sverify.engine import written_plan
    from sverify.report import _assumption

    if shims not in SHIMS:
        raise ValueError(f"shims must be one of {', '.join(map(repr, SHIMS))}, not {shims!r}")
    _refuse_unverified(report)
    assert report._contract is not None
    bare, frames = _without_guards(report)
    internal = json.dumps(bare) if frames else report.internal_plan
    assert internal is not None
    plan = json.loads(written_plan(internal))
    typer = _Typer(plan)
    typer.run()
    if report.semantics == "substrait":
        handling = Handling()
    elif report.semantics == "portable":
        handling = _pin(report, internal, typer, shims)
        # Shims add calls: type the plan again, for their URNs and types. The
        # first pass wrapped each double operation, and the shims' doubles are
        # canonical as written (`Builder.canonical`), so this pass wraps none
        # (#2743).
        _Typer(plan, wrap=False).run()
    else:
        raise ExportError(
            f"a plan verified with semantics={report.semantics!r} holds on that engine only; "
            "verify it with semantics='portable' or 'substrait' to export it"
        )
    handling.unexercised += [
        {
            "group": "window.range",
            "option": "overflow",
            "gap": "ST-20",
            **frame,
            "why": "no row's bound leaves the key's type under the preconditions",
        }
        for frame in frames
    ]
    major, minor, patch = SUBSTRAIT_VERSION
    plan["version"] = {
        "majorNumber": major,
        "minorNumber": minor,
        "patchNumber": patch,
        "producer": f"sverify {_meta.VERSION}",
    }
    contract_cls, condition_cls = _messages()
    c = contract_cls()
    requires_plans = iter(report._contract.get("requires", []))
    for table, conds in report._conditions.items():
        inferred = {str(x) for x in report._inferred.get(table, [])}
        for cond in conds:
            # A text condition on a bound table or in a lambda has no label that says
            # what it states: the export keeps the Ibis code on `_` (#6636).
            told = None
            if not isinstance(cond, str) and table in report.inputs:
                told = declared_text(cond, ibis.table(report.inputs[table], name=table))
            entry = condition_cls(
                table=table,
                text=label(cond) if told is None else told.text,
                inferred=str(cond) in inferred and isinstance(cond, str),
            )
            if isinstance(cond, TableCondition):
                entry.kind = type(cond).__name__
                entry.entry.struct_value.update(_table_condition_json(cond))
            elif isinstance(cond, Inferred) and cond.fact:
                # A text column's fact has no plan: the checker reads it from
                # the request's `text`, which the manifest keeps (#862).
                entry.kind = "text"
                entry.entry.struct_value.update(
                    {"column": cond.column, "fact": cond.fact, "sql": str(cond)}
                )
            else:
                entry.kind = "row"
                entry.plan.CopyFrom(_plan_message(_condition(next(requires_plans))))
            c.requires.append(entry)
    for i in report.assumed:
        c.requires.append(condition_cls(text=_assumption(i), kind="assumed", inferred=True))
    ens_plans = iter(report._contract.get("ensures", []))
    posts = report._postconditions or []
    if len(posts) != len(report.ensures):
        raise ExportError(
            "this report keeps no postconditions to export",
            hint="re-run sv.verify",
        )
    for cond, checked in zip(posts, report.ensures, strict=True):
        entry = condition_cls(text=checked.label, proved=report._holds(checked))
        if isinstance(cond, TableCondition):
            entry.kind = type(cond).__name__
            entry.entry.struct_value.update(_table_condition_json(cond))
        else:
            entry.kind = "row"
            condition = next(ens_plans)
            post = without_guards(condition, _project_inputs) if frames else (condition, [])
            assert post is not None, "a postcondition selects from the plan itself"
            entry.plan.CopyFrom(_plan_message(_condition(post[0], checked.label)))
        c.ensures.append(entry)
    observation = report.lenses
    manifest: Json = {
        "format": FORMAT,
        "sverify": _meta.VERSION,
        "substrait": _version(),
        "extension_urns": [u["urn"] for u in plan.get("extensionUrns", [])],
        "semantics": report.semantics,
        "class": "assumed"
        if handling.assumptions
        else "observed"
        if any(u.get("lenses") for u in handling.up_to)
        or routes.plan_bound(report._epsilon) is not None
        else "exact",
        "evidence": "tested" if any(u.get("gap") == "ST-9" for u in handling.up_to) else "proved",
        "shims_mode": shims,
        "lenses": str(observation),
        "lenses_components": {
            k: (str(v) if not isinstance(v, str) else v)
            for k, v in dataclasses.asdict(observation).items()
            if k != "bound"
        },
        "pinned": handling.pinned,
        "unexercised": handling.unexercised,
        "up_to": handling.up_to,
        "shims": handling.shims,
        "assumptions": handling.assumptions,
        "deterministic": report.deterministic,
        "rows": report.rows,
        "params": list(report._params),
        # A key of the manifest that holds nothing since #3824: an as-of
        # join runs as the engine's own, with no cap on its pairs.
        "asof_max_pairs": None,
        "output": {k: str(v) for k, v in report.output.items()},
        # What `Report.run` checks on the data before the plan and an exported plan
        # leaves to its consumer (#5208), in words; the report's JSON holds the plans.
        "run_checks": {
            "margin": [
                {k: chk[k] for k in ("label", "column", "threshold", "conditions")}
                for chk in report._margin_checks
            ]
        },
        # Everything the request held but its plans, so that the recheck asks
        # what verify asked (#3597).
        "checker_contract": contract_facts(report._contract),
        # The context's columns, whose one row a run binds (D80), so an
        # import binds it too (#4475).
        "context": _context_columns(report._context),
    }
    s = struct_pb2.Struct()
    s.update(json.loads(json.dumps(manifest)))
    c.manifest.CopyFrom(s)
    return plan, c


def _context_columns(context: Any) -> list[list[str]] | None:
    """The context's columns and their types, in order, as the manifest holds
    them: pairs, since the manifest's objects keep no order."""
    import ibis

    if context is None:
        return None
    return [[f, str(t)] for f, t in ibis.Schema.from_pyarrow(context).items()]


# -- the import ---------------------------------------------------------------


@dataclasses.dataclass(frozen=True)
class Imported:
    """A plan read back by `Report.from_substrait`."""

    plan: Json
    """The plan, without the contract."""
    manifest: Json
    requires: list[Json]
    ensures: list[Json]


#: The manifest's keys that formats 2 (K1, K2) and 3 (`Report.lenses`)
#: renamed, by their earlier names; an `up_to` entry's key moved with them.
_RENAMED = {
    "profile": "semantics",
    "observation": "lenses",
    "observation_components": "lenses_components",
    "equivalence": "lenses",
    "equivalence_components": "lenses_components",
}


def _manifest(m: Mapping[str, Any]) -> Json:
    """The manifest in this version's format: an earlier format's keys
    renamed and its `"reference"` semantics `"portable"`, `rows` an integer
    (a Struct holds every number as a double).

    Raises:
        ValueError: The manifest's format is not a whole number of at least 1, or is
            newer than this version reads; its Substrait revision is missing or one
            this version does not read; or a lens component or value is unknown to it.
    """
    fmt = m.get("format", 1)
    if isinstance(fmt, bool) or not isinstance(fmt, int | float) or fmt < 1 or fmt != int(fmt):
        raise ValueError(
            f"the plan's sverify contract has format {fmt!r}, not a whole number of 1 or more"
        )
    if fmt > FORMAT:
        raise ValueError(
            f"the plan's sverify contract has format {fmt!r}, and this version of sverify "
            f"reads format {FORMAT} or older: upgrade sverify"
        )
    _check_substrait(m.get("substrait"))
    out = dict(m)
    if fmt < FORMAT:
        out = {_RENAMED.get(k, k): v for k, v in out.items()}
        out["up_to"] = [
            {_RENAMED.get(k, k): v for k, v in u.items()} for u in out.get("up_to") or []
        ]
        out["format"] = FORMAT
    _check_lenses(out.get("lenses_components") or {})
    if "semantics" in out:
        from sverify.report_json import _portable

        out["semantics"] = _portable(out["semantics"], fmt < FORMAT)
    if isinstance(out.get("rows"), float) and out["rows"].is_integer():
        out["rows"] = int(out["rows"])
    if isinstance(out.get("format"), float):
        out["format"] = int(out["format"])
    return out


def read(data: str | bytes | Mapping[str, Any]) -> Imported:
    """The plan and its contract from an export (`to_substrait`'s output, in
    either format, or its JSON as a dict)."""
    from google.protobuf import json_format
    from google.protobuf.message import DecodeError
    from substrait import plan_pb2

    contract_cls, _ = _messages()
    msg = plan_pb2.Plan()
    try:
        if isinstance(data, bytes):
            msg.ParseFromString(data)
        elif isinstance(data, str):
            json_format.Parse(data, msg)
        else:
            json_format.ParseDict(dict(data), msg)
    except (json_format.ParseError, DecodeError) as e:
        # Substrait's older `extensionUris` too.
        raise ValueError(f"the plan is not Substrait {_version()}: {e}") from e
    found = None
    rest = []
    for a in msg.advanced_extensions.optimization:
        if a.type_url == TYPE_URL:
            found = contract_cls()
            try:
                a.Unpack(found)
            except DecodeError as e:
                raise ValueError(f"the plan's sverify contract can't be read: {e}") from e
        else:
            rest.append(a)
    if found is None:
        raise ValueError(f"the plan carries no sverify contract ({TYPE_URL})")
    del msg.advanced_extensions.optimization[:]
    msg.advanced_extensions.optimization.extend(rest)
    urls = [u for u in msg.expected_type_urls if u != TYPE_URL]
    del msg.expected_type_urls[:]
    msg.expected_type_urls.extend(urls)
    if not rest and not msg.advanced_extensions.HasField("enhancement"):
        msg.ClearField("advanced_extensions")
    d = json_format.MessageToDict(found)
    plan, manifest = _plan_dict(msg), _manifest(d.get("manifest", {}))
    conditions = [*d.get("requires", []), *d.get("ensures", [])]
    for p in (plan, *(c["plan"] for c in conditions if "plan" in c)):
        _check_urns(p)
    _check_plan_version(plan, manifest)
    imported = Imported(
        plan,
        manifest,
        list(d.get("requires", [])),
        list(d.get("ensures", [])),
    )
    _check_extremum_names(imported)
    return imported


def _check_extremum_names(imp: Imported) -> None:
    """An export of sverify says which `greatest` and `least` it means (#5905, ruling 568).

    Up to 0.12, `to_substrait` wrote the ones that skip a NULL by Substrait's names of the
    others, so such an export isn't the plan that was proved."""
    if (version := imp.manifest.get("sverify")) is None:
        return
    plans = [imp.plan, *(e["plan"] for e in (*imp.requires, *imp.ensures) if e.get("plan"))]
    for plan in plans:
        for e in plan.get("extensions", []):
            name = e.get("extensionFunction", {}).get("name", "").split(":")[0]
            if name in ("greatest", "least"):
                raise ValueError(
                    f"sverify {version} exported this plan's {name.upper()} as "
                    f"Substrait's {name}, which is NULL where any argument is, while the "
                    "verified query skips NULLs: verify the query and export it again"
                )


def _check_substrait(declared: Any) -> None:
    """The manifest names a Substrait revision this version reads (ruling 508)."""
    try:
        got = tuple(int(n) for n in str(declared).split("."))
    except ValueError:
        got = ()
    if got not in READABLE_SUBSTRAIT:
        known = ", ".join(".".join(map(str, v)) for v in sorted(READABLE_SUBSTRAIT))
        raise ValueError(
            f"the plan's sverify contract names Substrait {declared!r}, and this version of "
            f"sverify reads {known}: upgrade sverify"
        )


def _check_plan_version(plan: Mapping[str, Any], manifest: Mapping[str, Any]) -> None:
    """The plan's own version is the manifest's revision: the two agree."""
    v = plan.get("version") or {}
    got = tuple(int(v.get(k, 0)) for k in ("majorNumber", "minorNumber", "patchNumber"))
    if ".".join(map(str, got)) != manifest["substrait"]:
        raise ValueError(
            f"the plan is Substrait {'.'.join(map(str, got))}, but its sverify contract "
            f"names {manifest['substrait']}: export it again"
        )


def _check_lenses(components: Mapping[str, Any]) -> None:
    """Every component of the manifest's observation is one this version knows,
    with a value it knows: a missing one keeps its default (ruling 508)."""
    import typing

    from sverify.observation import Lenses

    known = {k: v for k, v in typing.get_type_hints(Lenses).items() if k != "bound"}
    for k, v in components.items():
        if k not in known:
            raise ValueError(
                f"the plan's sverify contract has the observation component {k!r}, "
                "which this version of sverify does not know: upgrade sverify"
            )
        if k == "floats":
            _floats_component({"floats": v})
        elif v not in typing.get_args(known[k]):
            raise ValueError(
                f"the plan's sverify contract has {k}={v!r} in its observation, "
                "which this version of sverify does not know: upgrade sverify"
            )


def _floats_component(components: Mapping[str, Any]) -> Any:
    """The `floats` of a manifest's observation: `"exact"`, `"plan"` (also
    where the manifest has none), or a tolerance, written as its fields.

    Raises:
        ValueError: The value is none of these.
    """
    import ast

    from sverify.observation import Within

    v = components.get("floats", "plan")
    if v in ("exact", "plan"):
        return v
    try:
        fields = ast.literal_eval(v)
        return Within(fields.get("abs"), fields.get("rel"), fields.get("ulps"))
    except (ValueError, SyntaxError, AttributeError, TypeError) as e:
        raise ValueError(
            f"the plan's sverify contract has floats={v!r} in its observation, "
            "which this version of sverify does not know: upgrade sverify"
        ) from e


def _recheck(data: str | bytes | Mapping[str, Any]) -> Report:
    """Prove a stored plan's contract again: `Report.from_substrait`."""
    from sverify._substrait_ranges import with_guards
    from sverify._verdict import apply_open_measures, split_assumed, verdict
    from sverify.conditions import PlannedCondition, Postcondition
    from sverify.engine import run_checker
    from sverify.observation import Lenses
    from sverify.report import Issue, column_facts

    imp = read(data)
    m = imp.manifest
    transform = _lean_plan(imp.plan)
    ensures = []
    for e in imp.ensures:
        if e.get("kind") == "row":
            p = _over(transform, _lean_plan(e["plan"]), e["text"])
            p["relations"][0]["root"]["names"] = [e["text"]]
            ensures.append(with_guards(p, _project_inputs)[0])
    # The text has no guards, so the checker and every run of the report get them back.
    imp = dataclasses.replace(imp, plan=with_guards(imp.plan, _project_inputs)[0])
    request = _request(imp, ensures, keys=True)
    code, stdout, stderr = run_checker(("--contract",), json.dumps(request))
    if code not in (0, 4):
        raise ValueError(f"substrait-check --contract failed on the import: {stderr.strip()}")
    out = _reply.contract(request, json.loads(stdout))
    rows = iter(out["ensures"])
    keys = iter(out["keys"])
    key_allowed = [False]

    def next_key() -> tuple[bool, None]:
        row = next(keys)
        key_allowed[0] = row.get("allowed") is True
        return row["proved"], None

    checked = []
    for e in imp.ensures:
        if e.get("kind") == "row":
            r = next(rows)
            checked.append(
                Postcondition(e["text"], r["proved"], r["value"], allowed=r.get("allowed") is True)
            )
        else:
            # A key proved on every allowed result proves its condition there
            # too, as in `verify` (D1).
            key_allowed[0] = False
            checked.append(_table_condition(e["entry"])._ensured(out, next_key))
            if key_allowed[0] and checked[-1].proved:
                checked[-1] = dataclasses.replace(checked[-1], allowed=True)
    requires: dict[str, list[str]] = {}
    conditions: dict[str, list[Any]] = {}
    # The k-th row condition is the request's k-th `requires` plan: counted by
    # `_request`'s own predicate, so the two agree whether or not it has a table.
    rows = [r for r in imp.requires if r.get("kind") == "row"]
    index = {id(r): k for k, r in enumerate(rows)}
    for r in imp.requires:
        if r.get("table"):
            requires.setdefault(r["table"], []).append(r["text"])
            # What a run checks on the data: a row condition by its own plan, a
            # table condition as `check_inputs` checks it for `sv.verify`.
            conditions.setdefault(r["table"], []).append(
                PlannedCondition(r["text"], json.dumps(_lean_plan(r["plan"])), index[id(r)])
                if r.get("kind") == "row"
                else _text_fact(r["text"], r["entry"])
                if r.get("kind") == "text"
                else _table_condition(r["entry"])
            )
    components = {
        k: v for k, v in (m.get("lenses_components") or {}).items() if k not in ("floats", "bound")
    }
    observation = dataclasses.replace(
        Lenses(floats=_floats_component(m.get("lenses_components") or {})), **components
    )
    # An open measure: the proofs cover one of its results (rulings 377, 383).
    no_facts = apply_open_measures(out, imp.plan, checked)
    report = verdict(
        out,
        request=request,
        issues=[
            Issue(
                i["kind"],
                i["expr"],
                i["error"] or i["assumed"],
                assumed=i["assumed"],
                _rests_on=i["rests_on"],
            )
            for i in out["issues"]
        ],
        semantics=m.get("semantics", "portable"),
        requires=requires,
        ensures=checked,
        facts={}
        if no_facts
        else {
            f["name"]: column_facts(f.get("abstract") or {}, None, f["value"]) for f in out["facts"]
        },
        _no_facts=no_facts,
        internal_plan=json.dumps(imp.plan),
        lenses=observation,
        _params=list(m.get("params") or []),
    )
    report._conditions = conditions
    # The context's one row: a run binds it, as it does for `verify` (#4475).
    if (context := context_of(m)) is not None:
        report._context = context.to_pyarrow()
    report = split_assumed(report)
    report._settle_meaning()
    return report


def _precondition_facts(imp: Imported, columns: Mapping[str, Any], stored: Json) -> Json:
    """The facts of a `--contract` request that preconditions state (keys,
    references, row caps and floors, rows per key, ranges, text facts), from
    the export's own preconditions as `verify` derives them, never from the
    stored copy: a run checks exactly these, so the proof assumes nothing
    more (#4475). The context's are `verify`'s own: one row, unique, which
    a run binds (`context_of`). An export older
    than the context's schema keeps its stored ones."""
    import ibis

    from sverify import _context, _hooks
    from sverify.conditions import unique

    declared_text = _hooks.contracts()._declared_text
    by_table: dict[str, list[Any]] = {}
    texts: dict[str, list[Any]] = {}
    for r in imp.requires:
        if t := r.get("table"):
            kind = r.get("kind")
            if kind == "text":
                texts.setdefault(t, []).append(_text_fact(r["text"], r["entry"]))
            elif kind == "row":
                texts.setdefault(t, []).append(r["text"])
            else:
                by_table.setdefault(t, []).append(_table_condition(r["entry"]))
    context = context_of(imp.manifest)
    if context is not None:  # its clock's ranges are row preconditions, among the export's
        by_table.setdefault(_context.CONTEXT, []).append(unique())

    def names(t: str) -> list[str]:
        if t not in columns:
            raise ValueError(f"the plan's sverify contract names no columns of table {t!r}")
        return list(columns[t])

    tables = {*by_table, *texts}

    def entries(kind: str) -> dict[str, list[Any]]:
        return {
            t: [c._plan_entry(t, names) for c in by_table.get(t, []) if c._entry == kind]
            for t in tables
        }

    out = {
        "keys": entries("keys"),
        "references": entries("references"),
        "max_rows": {t: min(ns) for t, ns in entries("max_rows").items() if ns},
        "min_rows": {_context.CONTEXT: 1} if context is not None else {},
        "rows_per": {t: ps for t, ps in entries("rows_per").items() if ps},
        "ranges": {t: rs for t, rs in entries("ranges").items() if rs},
        # The export names a condition's columns and no types: a text condition's is text.
        "text": {
            t: declared_text(ibis.schema(dict.fromkeys(names(t), "string")), texts.get(t, []))
            for t in tables
        },
    }
    if context is None and _context.CONTEXT in columns:
        for kind, value in out.items():
            if (old := (stored.get(kind) or {}).get(_context.CONTEXT)) is not None:
                value[_context.CONTEXT] = old
    return out


def context_of(manifest: Mapping[str, Any]) -> ibis.Schema | None:
    """The context's schema an export states, which a run binds; None where
    the plan reads no context, or the export is older than the key."""
    from sverify.sql_lift.surface import context_schema

    columns = manifest.get("context")
    return context_schema(dict(columns)) if columns else None


def _check_reads(imp: Imported, stated: Mapping[str, Any]) -> dict[str, list[str]]:
    """Each table's columns, as the plans read them, after raising where the
    export disagrees with itself on what they read: a table read under other
    column names, or in another order, than another read or the contract's
    `stated` columns (the proof reads a column by position, a run by name),
    or a row precondition with more than one output (the proof assumes each,
    a run checks the first) (#4475)."""
    columns = {t: list(cs) for t, cs in stated.items()}
    nested: dict[str, list[str]] = {}
    plans = [imp.plan, *(r["plan"] for r in imp.requires if r.get("kind") == "row")]
    for plan in plans:
        for read in _reads(plan):
            table = ".".join(read.get("namedTable", {}).get("names", []))
            schema = read.get("baseSchema", {})
            names = column_names(schema)
            if not table:
                continue
            if columns.setdefault(table, names) != names:
                raise ValueError(
                    f"the plan reads table {table!r} as columns {names}, and its sverify "
                    f"contract states {columns[table]}"
                )
            every = list(schema.get("names", []))  # the fields of its structs too
            if nested.setdefault(table, every) != every:
                raise ValueError(
                    f"the plans read table {table!r} under different names: {nested[table]} "
                    f"and {every}"
                )
    for r in imp.requires:
        if r.get("kind") == "row":
            roots = [rel.get("root", {}) for rel in r["plan"].get("relations", [])]
            out = [n for root in roots for n in root.get("names", [])]
            if len(out) != 1:
                raise ValueError(
                    f"the precondition {r['text']!r} has {len(out)} outputs; a precondition "
                    "is one condition"
                )
    return columns


def _reads(node: Any) -> Iterator[Json]:
    """Every `read` relation in a plan's protobuf JSON."""
    if isinstance(node, dict):
        if isinstance(node.get("read"), dict):
            yield node["read"]
        for v in node.values():
            yield from _reads(v)
    elif isinstance(node, list):
        for v in node:
            yield from _reads(v)


def _request(imp: Imported, ensures: list[Json], *, keys: bool) -> Json:
    """The checker's `--contract` request for the plan of `imp`, under its
    preconditions, proving `ensures` and, with `keys`, its key postconditions."""
    stored = imp.manifest.get("checker_contract") or {}
    columns = _check_reads(imp, stored.get("columns") or {})
    request = contract_request(
        [_lean_plan(r["plan"]) for r in imp.requires if r.get("kind") == "row"],
        ensures,
        _lean_plan(imp.plan),
        {**stored, **_precondition_facts(imp, columns, stored)},
    )
    # The manifest's numbers are doubles (`Struct`): whole ones go back as ints.
    request = json.loads(json.dumps(request), parse_float=_num)
    if keys:
        from sverify.conditions import ensures_keys

        # The keys the export's own postconditions state, never the stored
        # copy: the checker proves these positions (#4475).
        posts = [_table_condition(e["entry"]) for e in imp.ensures if e.get("kind") != "row"]
        request["ensures_keys"] = ensures_keys(posts, imp.plan["relations"][0]["root"]["names"])
    else:
        # Other postconditions than the stored ones: no key, and no observation,
        # which describes the stored postconditions one by one.
        request["ensures_keys"] = []
        request.pop("observation", None)
    if imp.manifest.get("semantics") == "substrait":
        request["profile"] = "substrait"
    return request


def assumable(
    data: str | bytes | Mapping[str, Any], report: Report, schema: Any, sql: Sequence[str]
) -> list[Any]:
    """What a reader of the output of the exported plan `data` may assume,
    given `report`, its `Report.from_substrait`: each table postcondition
    the report proves, as the export states it (`unique`, `max_rows`, ...),
    and each SQL condition of `sql` the checker proves of every row of the
    output, its columns read as `schema` (an Ibis schema) names and types
    them (`openlineage.Upstream.requires`, #3127). A condition sverify cannot
    plan over `schema`, or a `schema` that is not the output's, is not proved."""
    import ibis

    from sverify.engine import plan_and_differences, run_checker
    from sverify.report import condition_query

    imp = read(data)
    out: list[Any] = [
        _table_condition(e["entry"])
        for e, c in zip(imp.ensures, report.ensures, strict=True)
        if e.get("kind") != "row" and report._holds(c)
    ]
    transform = _lean_plan(imp.plan)
    root = transform["relations"][0]["root"]
    if not sql or list(schema.names) != list(root.get("names") or []):
        return out
    whole = root["input"]
    t = ibis.table(schema, name="t")
    planned: list[tuple[str, Json]] = []
    for cond in sql:
        try:
            text, _ = plan_and_differences(
                {"t": schema}, condition_query(t, cond, "portable"), "portable"
            )
            plan = _condition(json.loads(text), cond)
            reads = plan["relations"][0]["root"]["input"]["project"]["input"]
            if _types(plan, reads) != _types(transform, whole):
                continue
            planned.append((cond, _select(transform, plan)))
        except Exception:  # noqa: BLE001 - a condition sverify cannot plan over the schema
            continue
    if not planned:
        return out
    request = _request(imp, [p for _, p in planned], keys=False)
    code, stdout, _ = run_checker(("--contract",), json.dumps(request))
    if code in (0, 4):
        rows = _reply.contract(request, json.loads(stdout))["ensures"]
        out += [cond for (cond, _), r in zip(planned, rows, strict=True) if r["proved"]]
    return out


def _num(s: str) -> Any:
    f = float(s)
    return int(f) if f.is_integer() else f


def _skeleton(rel: Json) -> Json:
    """A relation's shape without its expressions: the kind of each relation,
    its emit and its reads. Shims change expressions, and wrap an aggregate
    in a project (`_substrait_shims._wrap`), so an aggregate's emit and a
    project right over an aggregate are left out."""
    [(kind, body)] = rel.items()
    if kind == "project" and "aggregate" in body["input"]:
        return _skeleton(body["input"])
    out: Json = {"kind": kind}
    if kind != "aggregate":
        out["emit"] = (body.get("common") or {}).get("emit")
    for c in ("input", "left", "right"):
        if c in body:
            out[c] = _skeleton(body[c])
    if "inputs" in body:
        out["inputs"] = [_skeleton(x) for x in body["inputs"]]
    if kind == "read":
        out["read"] = {k: body.get(k) for k in ("baseSchema", "namedTable", "virtualTable")}
    return out


def _types(plan: Json, rel: Json) -> list[Any]:
    """The column types of `rel`, a relation of `plan`."""
    return _Typer(copy.deepcopy(plan), wrap=False).rel(copy.deepcopy(rel))


def _over(transform: Json, cond: Json, text: str) -> Json:
    """`cond`'s selection of its condition over `transform`'s output: the
    checker proves a postcondition only over the transformation itself
    (`ContractCheck.postOf`, #1484), and an export's plan carries the shims
    its postconditions' plans don't. The shims keep the plan's relations
    (`_skeleton`) and its columns' types, so the condition reads the same
    columns; an export whose condition reads another relation is refused.
    The condition's functions join `transform`'s extensions, under new
    anchors."""
    reads = cond["relations"][0]["root"]["input"].get("project", {}).get("input")
    whole = transform["relations"][0]["root"]["input"]
    if (
        reads is None
        or _skeleton(reads) != _skeleton(whole)
        or _types(cond, reads) != _types(transform, whole)
    ):
        raise ValueError(
            f"the postcondition {text!r} of this export does not select from the exported "
            "plan, so it cannot be proved of it (#1484); verify the transformation again "
            "and export it with this version of sverify"
        )
    return _select(transform, cond)


def _select(transform: Json, cond: Json) -> Json:
    """`cond`'s projection over `transform`'s relation in place of its own
    input, its functions joining `transform`'s extensions under new anchors."""
    out = copy.deepcopy(transform)
    urns = out.setdefault("extensionUrns", [])
    exts = out.setdefault("extensions", [])
    urn_of = {u["urn"]: u["extensionUrnAnchor"] for u in urns}
    fn_of = {
        (f["extensionUrnReference"], f["name"]): f["functionAnchor"]
        for x in exts
        if (f := x.get("extensionFunction"))
    }
    cond_urns = {u["extensionUrnAnchor"]: u["urn"] for u in cond.get("extensionUrns", [])}
    anchors: dict[int, int] = {}
    for x in cond.get("extensions", []):
        f = x["extensionFunction"]
        urn = cond_urns[f["extensionUrnReference"]]
        if urn not in urn_of:
            urn_of[urn] = max(urn_of.values(), default=0) + 1
            urns.append({"extensionUrnAnchor": urn_of[urn], "urn": urn})
        key = (urn_of[urn], f["name"])
        if key not in fn_of:
            fn_of[key] = max(fn_of.values(), default=0) + 1
            exts.append(
                {
                    "extensionFunction": {
                        "functionAnchor": fn_of[key],
                        "name": f["name"],
                        "extensionUrnReference": urn_of[urn],
                    }
                }
            )
        anchors[f.get("functionAnchor", 0)] = fn_of[key]

    if 0 in anchors:
        # Protobuf's JSON leaves out a `functionReference` of 0.
        raise ValueError("a postcondition's plan uses function anchor 0; export it again")

    def remap(node: Any) -> Any:
        if isinstance(node, dict):
            return {
                k: anchors[v] if k == "functionReference" else remap(v) for k, v in node.items()
            }
        if isinstance(node, list):
            return [remap(v) for v in node]
        return node

    project = cond["relations"][0]["root"]["input"]["project"]
    root = out["relations"][0]["root"]
    root["input"] = {
        "project": {
            **remap({k: v for k, v in project.items() if k != "input"}),
            "input": root["input"],
        }
    }
    root["names"] = cond["relations"][0]["root"]["names"]
    return out


def _lean_plan(plan: Json) -> Json:
    """A plan as protobuf JSON for the checker, with the field 0 of a
    reference written out: protobuf's JSON leaves out zero values."""
    return _fill_defaults(copy.deepcopy(plan))


def _fill_defaults(node: Any) -> Any:
    if isinstance(node, dict):
        if isinstance(node.get("structField"), dict):
            node["structField"].setdefault("field", 0)
        for v in node.values():
            _fill_defaults(v)
    elif isinstance(node, list):
        for v in node:
            _fill_defaults(v)
    return node


def _check_format(format: str) -> None:
    if format not in ("json", "binary"):
        raise ValueError(f"format must be 'json' or 'binary', not {format!r}")


__all__ = [
    "FORMAT",
    "GAPS",
    "TYPE_URL",
    "ExportError",
    "Imported",
    "contract_json",
    "export",
    "read",
    "resolve",
]


def _plan_bound_met(report: Any) -> dict[str, float] | None:
    """The plan's proved bound on its doubles (`Report._epsilon`) as a
    tolerance, when it meets the one the postconditions state on every
    double column; None otherwise."""
    from sverify.observation import Within
    from sverify.routes import _bounds

    floats = report.lenses.floats
    if not isinstance(floats, Within) or not report._epsilon:
        return None
    met: dict[str, float] = {}
    for eps in report._epsilon.values():
        ok = False
        for kind, (v, proved) in _bounds(eps).items():
            tol = getattr(floats, kind)
            if tol is not None and proved and v <= tol:
                ok = True
                met[kind] = max(met.get(kind, 0.0), v)
        if not ok:
            return None
    return met or None

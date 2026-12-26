"""Contracts in the Open Data Contract Standard (ODCS).

ODCS (Bitol, Linux Foundation AI & Data) describes a dataset's contract in
YAML: its schema, quality rules, descriptions and owners. Sverify writes
each node's contract as ODCS and reads ODCS contracts back as conditions.

    from sverify import odcs

    doc = odcs.export(paid_node)              # a dict, ODCS v3.2.0
    odcs.write(paid_node, "paid.odcs.yaml")   # YAML (sverify[odcs]) or JSON

    orders = odcs.read("orders.odcs.yaml")
    @sv.transform(requires={"orders": orders.conditions()})
    def paid(orders): ...

* `export` maps the node's proved contract to ODCS: NOT NULL columns to
  `required`, keys to `primaryKey` and `unique` (or a `duplicateValues`
  rule over several columns), value sets to `invalidValues` rules, row caps
  to `rowCount`, and every other row condition to a `sql` rule. Each rule
  and flag carries a custom property `sverify` (vendor `sverify`) whose
  `status` says how sverify knows it: `proved` by Lean, `checked` on the
  data at every refresh (`on_unproved="check"`), or `declared` and neither.
  Descriptions stay text.
* `read` gives an `ODCSContract`: the conditions sverify reads, per schema
  object, for `requires` on an input or `ensures` on a node, and in
  `unread` every rule it cannot read, with the reason. Unread rules are
  never dropped silently: `read` warns (`UnreadRuleWarning`) and, with
  `strict=True`, raises.

`ODCS_VERSION` is the ODCS release sverify writes (`apiVersion`) and is
tested against; `read` accepts the 3.x releases.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
import uuid
import warnings
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

import sqlglot as sg

from sverify._meta import VERSION
from sverify._plan_read import simple_regex
from sverify._plugins import SQL_DIALECT
from sverify._unsupported import SverifyWarning
from sverify.io._common import public_uri

if TYPE_CHECKING:
    import ibis

    from sverify.nodes import Node
    from sverify.report import Condition

__all__ = [
    "ODCSContract",
    "Unread",
    "UnreadRuleWarning",
    "export",
    "read",
    "write",
]

#: The ODCS release `export` writes (`apiVersion`), whose JSON schema the
#: tests validate against.
ODCS_VERSION = "v3.2.0"

_READS = ("v3.0.0", "v3.0.1", "v3.0.2", "v3.1.0", "v3.2.0")
_VENDOR = "sverify"
_ZERO = ({"mustBe": 0}, {"mustBeLessThan": 1}, {"mustBeLessOrEqualTo": 0})
_ZERO_SHARE = ({"mustBe": 0}, {"mustBeLessOrEqualTo": 0})


class UnreadRuleWarning(SverifyWarning):
    """`read` met rules it cannot read as conditions; `ODCSContract.unread`
    lists them with the reason."""


# -- export ---------------------------------------------------------------------


def _logical(t: Any) -> str:
    if t.is_integer():
        return "integer"
    if t.is_floating() or t.is_decimal():
        return "number"
    if t.is_boolean():
        return "boolean"
    if t.is_timestamp():
        return "timestamp"
    if t.is_date():
        return "date"
    if t.is_time():
        return "time"
    if t.is_array():
        return "array"
    if t.is_map():
        return "map"
    if t.is_struct():
        return "object"
    return "string"


def _physical(t: Any) -> str:
    from ibis.backends.sql.datatypes import DuckDBType

    return DuckDBType.to_string(t)


def _sverify(value: Mapping[str, Any]) -> list[dict[str, Any]]:
    return [{"property": "sverify", "vendor": _VENDOR, "value": dict(value)}]


def _rule_id(label: str) -> str:
    return "sverify_" + hashlib.sha256(label.encode()).hexdigest()[:12]


def _status(c: Any) -> str:
    from sverify.report import Report

    return "proved" if Report._holds(c) else "checked" if c.checked else "declared"


def _quote(col: str) -> str:
    return sg.exp.to_identifier(col, quoted=True).sql(SQL_DIALECT)


def _value_set(sql: str) -> tuple[str, list[Any]] | None:
    """`col IN (literals)` as its column and values."""
    e = sg.parse_one(sql, read="postgres")
    if isinstance(e, sg.exp.Paren):
        e = e.this
    if not isinstance(e, sg.exp.In) or not isinstance(e.this, sg.exp.Column):
        return None
    if e.args.get("query") or not e.expressions:
        return None
    values: list[Any] = []
    for v in e.expressions:
        if isinstance(v, sg.exp.Neg) and isinstance(v.this, sg.exp.Literal):
            v = sg.exp.Literal.number(f"-{v.this.this}")
        if not isinstance(v, sg.exp.Literal):
            return None
        values.append(v.this if v.is_string else _number(v.this))
    return e.this.name, values


def _number(text: str) -> int | float:
    try:
        return int(text)
    except ValueError:
        return float(text)


def _columns(sql: str) -> set[str]:
    return {c.name for c in sg.parse_one(sql, read="postgres").find_all(sg.exp.Column)}


def _sql_rule(sql: str, *, written: bool) -> str:
    """The ODCS query counting the rows where `sql` is not TRUE: sverify's
    conditions hold where they are TRUE, so a NULL counts against them. SQL the
    user wrote (`written`) stays as it is, in sverify's dialect (#5295); an Ibis
    condition's is Postgres's."""
    duck = sql if written else sg.parse_one(sql, read="postgres").sql(SQL_DIALECT)
    return f"SELECT COUNT(*) FROM {{object}} WHERE NOT COALESCE({_closed(duck)}, FALSE)"


def _closed(sql: str) -> str:
    """`sql`, to be followed by more: after a line comment, on a new line."""
    return f"{sql}\n" if "--" in sql else sql


def export(
    node: Node,
    *,
    id: str | None = None,  # noqa: A002 - ODCS's name
    version: str = "1.0.0",
    status: str = "active",
    description: str | None = None,
    descriptions: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    """The contract of `node` as an ODCS document (`ODCS_VERSION`).

    One schema object, named after the node, with a property per column:
    its logical and physical (DuckDB) type, `required` where the node proves
    the column NOT NULL, and `primaryKey` or `unique` for its keys. Value
    sets become `invalidValues` rules, row caps `rowCount` rules, keys over
    several columns `duplicateValues` rules, and other row conditions `sql`
    rules (`SELECT COUNT(*) FROM {object} WHERE NOT COALESCE(<condition>,
    FALSE)`, which must be 0). Every flag and rule carries the custom
    property `sverify` with its `status`: `proved`, `checked` (on the data,
    `on_unproved="check"`) or `declared`. The document's own `sverify`
    property names the node, the plan's sha256 (as the sink's contract
    record has it) and whether the whole contract is proved.

    Args:
        node: A node with a contract (a transform's result, stored or not).
        id: The contract's `id`. Default: a UUID derived from the node's name,
            the same on every export.
        version: The contract's `version`. Default "1.0.0".
        status: The contract's `status`. Default "active".
        description: The dataset's purpose (`description.purpose` and the
            schema object's `description`). Default: the first paragraph of
            the transform's docstring, if any.
        descriptions: A description per column, by name.

    Returns:
        The document as a dict, ready for `json.dump` or `yaml.safe_dump`.

    Raises:
        ValueError: `node` has no contract (a source, or a transform without
            one).
    """
    from sverify.conditions import MaxRows, References, RowsPer, Unique, label
    from sverify.contracts import _lookup
    from sverify.incremental import plan_digest
    from sverify.io._common import condition_sql, not_null_column
    from sverify.report import proved_not_null

    report = node.report
    if report is None:
        raise ValueError(f"{node.name} has no contract to export: it is a source, or no transform")
    schema = node.schema
    prov = _lookup(node._query()._expr.op())
    fn = getattr(getattr(prov, "transform", None), "fn", None)
    if description is None and fn is not None and fn.__doc__:
        description = fn.__doc__.strip().split("\n\n")[0].replace("\n", " ").strip() or None
    descriptions = dict(descriptions or {})

    flags: dict[str, dict[str, str]] = {c: {} for c, _t in schema.items()}
    rules: dict[str | None, list[dict[str, Any]]] = {c: [] for c, _t in schema.items()}
    rules[None] = []
    relationships: dict[str | None, list[dict[str, Any]]] = {}
    uniques: list[tuple[tuple[str, ...], str]] = []
    rank = {"proved": 2, "checked": 1, "declared": 0}

    def flag(col: str, name: str, st: str) -> None:
        if col in flags and rank[st] > rank.get(flags[col].get(name, ""), -1):
            flags[col][name] = st

    for col in proved_not_null(report):
        flag(col, "required", "proved")
    for c in report.ensures:
        cond, st, lab = c.condition, _status(c), c.label
        if cond is None:
            continue
        meta = _sverify({"status": st, "label": lab})
        rule_id = _rule_id(lab)
        if isinstance(cond, Unique) and cond.cols:
            uniques.append((tuple(cond.cols), st))
            continue
        if isinstance(cond, MaxRows | Unique):  # `unique()` of no column: one row at most
            rules[None].append(
                {
                    "id": rule_id,
                    "name": lab,
                    "metric": "rowCount",
                    "mustBeLessOrEqualTo": cond.n if isinstance(cond, MaxRows) else 1,
                    "customProperties": meta,
                }
            )
            continue
        if isinstance(cond, RowsPer):
            cols = ", ".join(_quote(x) for x in cond.cols)
            rules[None].append(
                {
                    "id": rule_id,
                    "name": lab,
                    "type": "sql",
                    "query": f"SELECT COUNT(*) FROM (SELECT {cols} FROM {{object}} "
                    f"GROUP BY {cols} HAVING COUNT(*) > {cond.n})",
                    "mustBe": 0,
                    "dimension": "uniqueness",
                    "customProperties": meta,
                }
            )
            continue
        if isinstance(cond, References):
            to = [f"{cond.table}.{o}" for o in cond.others]
            if len(cond.cols) == 1:
                relationships.setdefault(cond.cols[0], []).append(
                    {"type": "foreignKey", "to": to[0]}
                )
            else:  # a composite key is the object's (ODCS's `from` and `to` lists)
                src = [f"{node.name}.{c}" for c in cond.cols]
                relationships.setdefault(None, []).append(
                    {"type": "foreignKey", "from": src, "to": to}
                )
            for c in cond.cols:
                flag(c, "relationship", st)
            continue
        try:
            sql = condition_sql(cond, schema)
        except Exception:  # noqa: BLE001 - not a row condition sverify can write as SQL
            sql = None
        if sql is None:
            rules[None].append(
                {
                    "id": rule_id,
                    "name": lab,
                    "type": "text",
                    "description": lab,
                    "customProperties": meta,
                }
            )
            continue
        if (col := not_null_column(sql)) is not None:
            flag(col, "required", st)
            continue
        if (vs := _value_set(sql)) is not None and vs[0] in rules:
            # TRUE only where the column is not NULL.
            flag(vs[0], "required", st)
            rules[vs[0]].append(
                {
                    "id": rule_id,
                    "name": lab,
                    "metric": "invalidValues",
                    "arguments": {"validValues": vs[1]},
                    "mustBe": 0,
                    "dimension": "conformity",
                    "customProperties": meta,
                }
            )
            continue
        cols = _columns(sql)
        where = next(iter(cols)) if len(cols) == 1 and next(iter(cols)) in rules else None
        rules[where].append(
            {
                "id": rule_id,
                "name": lab,
                "type": "sql",
                "query": _sql_rule(sql, written=isinstance(cond, str)),
                "mustBe": 0,
                "dimension": "conformity",
                "customProperties": meta,
            }
        )

    # The first key whose columns are all NOT NULL is the primary key.
    primary: tuple[str, ...] | None = None
    for cols, st in uniques:
        if primary is None and all(flags.get(c, {}).get("required") for c in cols):
            primary = cols
            for c in cols:
                flag(c, "primaryKey", st)
            if len(cols) > 1:
                continue
        if len(cols) == 1:
            flag(cols[0], "unique", st)
        elif cols != primary:
            lab = label(Unique(cols))
            rules[None].append(
                {
                    "id": _rule_id(lab),
                    "name": lab,
                    "metric": "duplicateValues",
                    "arguments": {"properties": list(cols)},
                    "mustBe": 0,
                    "dimension": "uniqueness",
                    "customProperties": _sverify({"status": st, "label": lab}),
                }
            )

    properties = []
    for col, t in schema.items():
        p: dict[str, Any] = {
            "name": col,
            "logicalType": _logical(t),
            "physicalType": _physical(t),
        }
        if col in descriptions:
            p["description"] = descriptions[col]
        f = flags[col]
        if "required" in f:
            p["required"] = True
        if "unique" in f:
            p["unique"] = True
        if "primaryKey" in f and primary is not None:
            p["primaryKey"] = True
            p["primaryKeyPosition"] = primary.index(col) + 1
        if col in relationships:
            p["relationships"] = relationships[col]
        if rules[col]:
            p["quality"] = rules[col]
        if f:
            p["customProperties"] = _sverify({k: v for k, v in f.items()})
        properties.append(p)

    obj: dict[str, Any] = {
        "name": node.name,
        "logicalType": "object",
        "physicalType": "table",
        "properties": properties,
    }
    if (location := getattr(getattr(node, "sink", None), "location", None)) is not None:
        obj["physicalName"] = public_uri(str(location))
    if description:
        obj["description"] = description
    if None in relationships:
        obj["relationships"] = relationships[None]
    if rules[None]:
        obj["quality"] = rules[None]

    doc: dict[str, Any] = {
        "apiVersion": ODCS_VERSION,
        "kind": "DataContract",
        "id": id or str(uuid.uuid5(uuid.NAMESPACE_URL, f"sverify:node:{node.name}")),
        "name": node.name,
        "version": version,
        "status": status,
    }
    if description:
        doc["description"] = {"purpose": description}
    doc["schema"] = [obj]
    doc["customProperties"] = _sverify(
        {
            "node": node.name,
            "plan": plan_digest(node.internal_plan, semantics=report.semantics),
            "proved": report._proved,
            "semantics": report.semantics,
            "sverify": VERSION,
        }
    )
    return doc


def write(node: Node, path: str | Path, **kwargs: Any) -> dict[str, Any]:
    """Write `export(node, **kwargs)` to `path`: JSON for a `.json` file,
    YAML otherwise (which needs PyYAML: `pip install sverify[odcs]`).

    Args:
        node: The node, as for `export`.
        path: The file to write.
        **kwargs: `export`'s keyword arguments.

    Returns:
        The document written.
    """
    doc = export(node, **kwargs)
    Path(path).write_text(
        dumps(doc, "json" if str(path).endswith(".json") else "yaml"), encoding="utf-8"
    )
    return doc


def dumps(doc: Mapping[str, Any], fmt: str = "yaml") -> str:
    """`doc` as YAML or JSON text."""
    if fmt == "json":
        return json.dumps(doc, indent=2) + "\n"
    try:
        import yaml
    except ImportError as e:  # pragma: no cover - the extra installs it
        raise ImportError(
            "writing ODCS as YAML needs PyYAML: pip install 'sverify[odcs]', or write JSON"
        ) from e
    return yaml.safe_dump(dict(doc), sort_keys=False, allow_unicode=True)


# -- import ---------------------------------------------------------------------


@dataclass(frozen=True)
class Unread:
    """A rule of an ODCS contract that `read` could not read as a condition.

    Attributes:
        table: The schema object it is on.
        column: The property it is on, or None for a rule on the object.
        rule: The rule (or the property's field) as the document has it.
        why: Why sverify cannot read it.
        kind: The code of its kind in `sverify.DATASET_KINDS` when it is a
            check on the object as a whole, which sverify refuses; None
            otherwise.
    """

    table: str
    column: str | None
    rule: Any
    why: str
    kind: str | None = None

    def __str__(self) -> str:
        where = self.table if self.column is None else f"{self.table}.{self.column}"
        return f"{where}: {self.why}: {json.dumps(self.rule, default=str)}"


@dataclass
class ODCSContract:
    """An ODCS contract as `read` gives it.

    Attributes:
        document: The document as read.
        tables: The conditions sverify reads, per schema object, in the
            document's order.
        unread: The rules sverify cannot read, with the reason.
    """

    document: dict[str, Any]
    tables: dict[str, list[Condition]] = field(default_factory=dict)
    unread: list[Unread] = field(default_factory=list)

    def _table(self, table: str | None) -> str:
        if table is None:
            if len(self.tables) != 1:
                raise ValueError(
                    f"the contract has {len(self.tables)} schema objects "
                    f"({', '.join(self.tables) or 'none'}): name one"
                )
            return next(iter(self.tables))
        if table not in self.tables:
            raise KeyError(f"the contract has no schema object {table!r}")
        return table

    def conditions(self, table: str | None = None) -> list[Condition]:
        """The conditions on schema object `table` (the only one by default),
        for `requires={"orders": ...}` or `ensures=...`.

        Args:
            table: The schema object's name. Default: the contract's only one.

        Returns:
            The conditions: SQL strings, `sv.unique`, `sv.key`,
            `sv.max_rows`, `sv.rows_per` and `sv.references`.
        """
        return list(self.tables[self._table(table)])

    def schema(self, table: str | None = None) -> ibis.Schema:
        """The columns of schema object `table` and their types: the
        physical type where DuckDB reads it, else the logical type.

        Args:
            table: The schema object's name. Default: the contract's only one.

        Returns:
            An Ibis schema.
        """
        import ibis

        name = self._table(table)
        obj = next(o for o in self.document.get("schema") or [] if o.get("name") == name)
        cols = {}
        for p in obj.get("properties") or []:
            cols[p["name"]] = _ibis_type(p)
        return ibis.schema(cols)


_LOGICAL_IBIS = {
    "string": "string",
    "integer": "int64",
    "number": "float64",
    "boolean": "boolean",
    "date": "date",
    "timestamp": "timestamp",
    "time": "time",
}


#: A time zone after a timestamp's time of day: `Z`, `+10:00`, `-0530`. A
#: date alone (`2020-01-01`) has none.
_OFFSET = re.compile(r"\d{2}:\d{2}(:\d{2}(\.\d+)?)?\s*(Z|[+-]\d{2}(:?\d{2})?)$")


def _ibis_type(p: Mapping[str, Any]) -> Any:
    import ibis.expr.datatypes as dt
    from ibis.backends.sql.datatypes import DuckDBType

    from sverify._enums import plain
    from sverify._plugins import declared_types

    nullable = not p.get("required", False)
    if (phys := p.get("physicalType")) is not None:
        try:
            t = plain(declared_types(DuckDBType).from_string(str(phys), nullable=nullable))
        except Exception:  # noqa: BLE001 - another database's type: use the logical one
            t = None
        # DuckDB reads `varchar[3]` as an array, where ODCS's AdventureWorks
        # example writes it for a string of three (its logical type says
        # `string`). The logical type decides: an array only where it says
        # `array` or says nothing.
        if t is not None and (not t.is_array() or p.get("logicalType", "array") == "array"):
            return t
    logical = _LOGICAL_IBIS.get(p.get("logicalType", "string"), "string")
    return dt.dtype(logical).copy(nullable=nullable)


def _load(source: str | Path | Mapping[str, Any]) -> dict[str, Any]:
    if isinstance(source, Mapping):
        return dict(source)
    text = str(source)
    path = Path(text) if "\n" not in text and len(text) < 4096 else None
    if path is not None and path.is_file():
        text = path.read_text(encoding="utf-8")
        if path.suffix == ".json":
            return json.loads(text)
    stripped = text.lstrip()
    if stripped.startswith("{"):
        return json.loads(text)
    try:
        import yaml
    except ImportError as e:  # pragma: no cover - the extra installs it
        raise ImportError("reading ODCS YAML needs PyYAML: pip install 'sverify[odcs]'") from e
    # libyaml's parser where PyYAML has it (its wheels do): the same
    # documents, read about ten times as fast.
    return yaml.load(text, Loader=getattr(yaml, "CSafeLoader", yaml.SafeLoader))  # noqa: S506


def _ident(col: str) -> sg.exp.Expr:
    return sg.exp.column(col, quoted=True)


def _lit(v: Any) -> sg.exp.Expr:
    if isinstance(v, bool):
        return sg.exp.Boolean(this=v)
    if isinstance(v, int | float):
        return sg.exp.Literal.number(v)
    return sg.exp.Literal.string(str(v))


def _or_null(col: str, e: sg.exp.Expr, required: bool) -> str:
    """`e`, or NULL in `col` too where the column may be NULL: ODCS's rules
    on values leave NULLs to `required`."""
    if required:
        return e.sql(SQL_DIALECT)
    return sg.exp.or_(sg.exp.paren(e), _ident(col).is_(sg.exp.null())).sql(SQL_DIALECT)


def _is_zero(rule: Mapping[str, Any]) -> bool:
    """Whether the rule lets no row fail. Under one is none only for a count
    of rows: under 1 % lets some through (#4273)."""
    zero = _ZERO if rule.get("unit") != "percent" else _ZERO_SHARE
    return any(all(rule.get(k) == v for k, v in z.items()) for z in zero)


#: ODCS's threshold keys, as datacontract-cli writes them for Soda
#: (`to_sodacl_thresholds`): each a comparison the count must meet.
_THRESHOLD_KEYS = {
    "mustBe": "=",
    "mustNotBe": "!=",
    "mustBeGreaterThan": ">",
    "mustBeGreaterOrEqualTo": ">=",
    "mustBeLessThan": "<",
    "mustBeLessOrEqualTo": "<=",
}


def _comparisons(rule: Mapping[str, Any]) -> list[str]:
    out = [f"{op} {rule[k]}" for k, op in _THRESHOLD_KEYS.items() if rule.get(k) is not None]
    for k, neg in (("mustBeBetween", ""), ("mustNotBeBetween", "not ")):
        if isinstance(v := rule.get(k), list) and len(v) == 2:
            out.append(f"{neg}between {v[0]} and {v[1]}")
    return out


def _trivial_count(key: str, value: Any) -> bool:
    """A row-count comparison every table meets: at least 0 (or more than -1)."""
    try:
        if key == "mustBeGreaterOrEqualTo":
            return value <= 0
        if key == "mustBeGreaterThan":
            return value < 0
    except TypeError:
        pass
    return False


_COUNT_WHERE = re.compile(
    r"^\s*SELECT\s+COUNT\s*\(\s*\*\s*\)\s+FROM\s+\{object\}\s+WHERE\s+(?P<where>.+?)\s*;?\s*$",
    re.IGNORECASE | re.DOTALL,
)


#: `NOT COALESCE(X, FALSE)`, as `export` writes it.
_NOT_COALESCE = re.compile(
    r"\s*NOT\s+COALESCE\s*\((?P<x>.+),\s*FALSE\s*\)\s*", re.IGNORECASE | re.DOTALL
)


def _not_coalesce(e: sg.exp.Expr) -> sg.exp.Expr | None:
    """X of `NOT COALESCE(X, FALSE)`."""
    if isinstance(e, sg.exp.Paren):
        e = e.this
    if not isinstance(e, sg.exp.Not):
        return None
    inner = e.this
    if isinstance(inner, sg.exp.Paren):
        inner = inner.this
    if (
        isinstance(inner, sg.exp.Coalesce)
        and len(inner.expressions) == 1
        and isinstance(inner.expressions[0], sg.exp.Boolean)
        and not inner.expressions[0].this
    ):
        return inner.this
    return None


_COUNT_SHAPE = "sverify reads SELECT COUNT(*) FROM {object} WHERE <rows that break it>"
"""The shape of the SQL rules `_Reader.sql` reads, for its unread reasons."""


_STRING = re.compile(r"'(?:[^']|'')*'")
"""A SQL string literal, its quotes doubled inside."""


def _outside_strings(query: str, f: Callable[[str], str]) -> str:
    """`query` with `f` applied to its text outside string literals: a
    placeholder or the object's name inside a quoted value stays as written,
    since it is data (#4354)."""
    out, at = [], 0
    for m in _STRING.finditer(query):
        out += [f(query[at : m.start()]), m.group()]
        at = m.end()
    return "".join([*out, f(query[at:])])


def _parse(query: str) -> sg.exp.Expr | None:
    """A SQL rule's query, `{object}` as a table; None where it does not parse."""
    try:
        text = _outside_strings(query, lambda t: t.replace("{object}", "__object__"))
        return sg.parse_one(text, read=SQL_DIALECT)
    except sg.errors.ParseError:
        return None


def _condition(text: str) -> sg.exp.Expr | None:
    try:
        return sg.parse_one(text, read=SQL_DIALECT)
    except sg.errors.SqlglotError:
        return None


def _aggregate(e: sg.exp.Expr | None) -> str | None:
    """The one aggregate a query selects, as SQL, where it is not COUNT
    (`MAX(x)`, a percentile): its threshold bounds that value, not a count of
    rows (#3134)."""
    if not isinstance(e, sg.exp.Select) or len(e.expressions) != 1:
        return None
    x = e.expressions[0].unalias()
    if isinstance(x, sg.exp.AggFunc) and not isinstance(x, sg.exp.Count):
        return x.sql(SQL_DIALECT)
    return None


def _count_star(e: Any) -> bool:
    return isinstance(e, sg.exp.Count) and isinstance(e.this, sg.exp.Star)


def _only(e: sg.exp.Expr, *clauses: str) -> bool:
    """Whether `e` sets no clause but `clauses`."""
    return not {k for k, v in e.args.items() if v} - set(clauses)


def _plain(source: sg.exp.Expr) -> bool:
    """Whether a table or subquery in FROM stands as it is: no sample, pivot or
    column list, which change its rows or their columns' names (#5333)."""
    return _only(source, "this", "alias") and not source.alias_column_names


def _where(e: sg.exp.Expr | None) -> sg.exp.Expr | None:
    """W of a parsed `SELECT COUNT(*) FROM {object} WHERE W` with no other
    clause, so the rule's WHERE is not parsed a second time; None otherwise."""
    if not isinstance(e, sg.exp.Select) or e.args.get("where") is None:
        return None
    if not _only(e, "expressions", "from_", "where"):
        return None
    return e.args["where"].this


def _rows_per(e: sg.exp.Expr | None, cols: set[str]) -> Any | None:
    """`rows_per` of `SELECT COUNT(*) FROM (SELECT k FROM {object} GROUP BY k
    HAVING COUNT(*) > n)`, parsed, as `export` writes it and nothing more: a
    filter, a join or another count states something else (#4273)."""
    from sverify.conditions import rows_per

    if not isinstance(e, sg.exp.Select) or not _only(e, "expressions", "from_"):
        return None
    if len(e.expressions) != 1 or not _count_star(e.expressions[0].unalias()):
        return None
    sub = e.args["from_"].this
    inner = sub.this if isinstance(sub, sg.exp.Subquery) else None
    if not isinstance(inner, sg.exp.Select) or not _plain(sub):
        return None
    if not _only(inner, "expressions", "from_", "group", "having"):
        return None
    source = inner.args["from_"].this
    if not (isinstance(source, sg.exp.Table) and source.name == "__object__" and _plain(source)):
        return None
    group, having = inner.args.get("group"), inner.args.get("having")
    if group is None or having is None or not _only(group, "expressions"):
        return None
    keys = [k.name for k in group.expressions if isinstance(k, sg.exp.Column)]
    picked = [k.name for k in inner.expressions if isinstance(k, sg.exp.Column)]
    cond = having.this
    if (
        len(keys) != len(group.expressions)
        or picked != keys
        or len(picked) != len(inner.expressions)
        or not keys
        or not set(keys) <= cols
        or not isinstance(cond, sg.exp.GT)
        or not _count_star(cond.this)
        or not isinstance(cond.expression, sg.exp.Literal)
        or not cond.expression.is_int
    ):
        return None
    return rows_per(*keys, at_most=int(cond.expression.this))


def _resolver(doc: Mapping[str, Any]) -> Callable[[Any], tuple[str, str] | None]:
    """Reads a reference of a relationship as `(table, column)`: the shorthand
    `table.column`, or an id path `[/]schema/<object id>/properties/<property
    id>` through the `id`s of the objects and their properties (#1956). An
    object or property without an `id` is named by its `name`, as ODCS's own
    example `schema/relationships.odcs.yaml` does. A segment that names two
    objects, or two properties of one object (one's `id` the other's
    `name`), resolves to neither."""

    def named(items: Any, segment: str) -> Mapping[str, Any] | None:
        found = [o for o in items or [] if "name" in o and o.get("id", o["name"]) == segment]
        return found[0] if len(found) == 1 else None

    def resolve(ref: Any) -> tuple[str, str] | None:
        if not isinstance(ref, str):
            return None
        parts = ref.lstrip("/").split("/")
        if len(parts) == 4 and parts[0] == "schema" and parts[2] == "properties":
            obj = named(doc.get("schema"), parts[1])
            prop = obj and named(obj.get("properties"), parts[3])
            return (obj["name"], prop["name"]) if obj and prop else None
        if ref.count(".") == 1 and "/" not in ref:
            table, col = ref.split(".")
            return table, col
        return None

    return resolve


_UNDEFINED = "a reference to no single column the contract defines"
"""A relationship whose `from` or `to` names no object and property of the
contract, or two (`_resolver`), or whose two lists differ in length."""


_RULE_KEYS = (
    "required",
    "unique",
    "primaryKey",
    "enum",
    "logicalTypeOptions",
    "relationships",
    "quality",
)
"""The keys of a property that state rules (`_Reader.property`)."""


class _Reader:
    def __init__(
        self,
        table: str,
        cols: Mapping[str, Mapping[str, Any]],
        resolve: Callable[[Any], tuple[str, str] | None] = lambda ref: None,
    ):
        self.table = table
        self.cols = cols
        self.resolve = resolve
        self.out: list[Any] = []
        self.unread: list[Unread] = []
        self.valued: set[str] = set()
        """Required columns an IN list covers: TRUE only on a value, it
        implies NOT NULL, which the checker does not always derive."""

    def skip(self, column: str | None, rule: Any, reason: str) -> None:
        self.unread.append(Unread(self.table, column, rule, reason))

    def refuse(self, column: str | None, rule: Any, kind: str, what: str) -> None:
        """Skip a check on the object as a whole, with its kind named."""
        from sverify.conditions import DATASET_KINDS

        why = f"{what}: {DATASET_KINDS[kind].refusal()}"
        self.unread.append(Unread(self.table, column, rule, why, kind))

    def required(self, col: str | None) -> bool:
        return col is not None and bool(self.cols.get(col, {}).get("required"))

    def sql(self, column: str | None, rule: Mapping[str, Any]) -> None:
        def code(text: str) -> str:
            if column is not None:
                text = text.replace("{property}", _quote(column))
            # The object by its own name, as ODCS's examples write it (#864).
            # A quoted name matches with its case, a bare one without (DuckDB's).
            text = re.sub(
                rf"(\b(?i:FROM)\s+){re.escape(_quote(self.table))}(?=\s|;|$)",
                r"\1{object}",
                text,
            )
            return re.sub(
                rf"(\bFROM\s+){re.escape(self.table)}(?=\s|;|$)",
                r"\1{object}",
                text,
                flags=re.IGNORECASE,
            )

        query = _outside_strings(str(rule.get("query", "")), code)
        parsed = _parse(query)
        if (agg := _aggregate(parsed)) is not None:
            if agg.upper().startswith(("MAX(", "MIN(")):
                self.skip(column, rule, f"a rule on {agg}, not on a count: {_COUNT_SHAPE}")
            else:
                self.refuse(column, rule, "aggregate_statistic", f"a rule on {agg}")
            return
        if (rp := _rows_per(parsed, set(self.cols))) is not None:
            self.out.append(rp)
            return
        m = _COUNT_WHERE.match(query)
        if m is None:
            self.skip(column, rule, f"a SQL rule of another shape: {_COUNT_SHAPE}")
            return
        where = _where(parsed)
        if where is None:
            where = _condition(m["where"])
            if where is None:
                self.skip(column, rule, "SQL that does not parse")
                return
        unknown = {c.name for c in where.find_all(sg.exp.Column)} - set(self.cols)
        if unknown or where.find(sg.exp.Select):
            self.skip(column, rule, f"reads columns the object lacks: {sorted(unknown)}")
            return
        # The rule's own text, not SQL written back from the tree: the lift
        # refuses what the tree no longer shows (`INTERVAL '1 day ago'`, #5295).
        text = m["where"]
        n, x = _NOT_COALESCE.fullmatch(text), _not_coalesce(where)
        if n is not None and x is not None and _condition(n["x"]) == x:
            self.out.append(_closed(n["x"].strip()))
        else:
            self.out.append(f"NOT COALESCE(({_closed(text)}), FALSE)")

    def library(self, column: str | None, rule: Mapping[str, Any]) -> None:
        from sverify.conditions import max_rows, unique

        metric = rule.get("metric") or rule.get("rule")
        args = rule.get("arguments") or {}
        if metric == "rowCount":
            n = used = None
            if "mustBeLessOrEqualTo" in rule:
                n, used = math.floor(rule["mustBeLessOrEqualTo"]), "mustBeLessOrEqualTo"
            elif "mustBeLessThan" in rule:
                n, used = math.ceil(rule["mustBeLessThan"]) - 1, "mustBeLessThan"
            elif "mustBeBetween" in rule and min(rule["mustBeBetween"]) <= 0:
                n, used = math.floor(max(rule["mustBeBetween"])), "mustBeBetween"
            # One bound is read; another comparison would be lost silently (#5974).
            more = [
                k
                for k in (*_THRESHOLD_KEYS, "mustBeBetween", "mustNotBeBetween")
                if rule.get(k) is not None and k != used and not _trivial_count(k, rule[k])
            ]
            if n is None or n < 0 or more:
                self.refuse(column, rule, "row_count_lower_bound", "a rule on the row count")
            else:
                self.out.append(max_rows(n))
            return
        if metric == "duplicateValues":
            cols = args.get("properties") or ([column] if column else [])
            if not cols or not set(cols) <= set(self.cols):
                self.skip(column, rule, "a key over columns the object lacks")
            else:
                self.out.append(unique(*cols))
            return
        if column is None:
            self.skip(column, rule, f"metric {metric!r} on a whole object")
            return
        if metric == "nullValues":
            self.out.append(_ident(column).is_(sg.exp.null()).not_().sql(SQL_DIALECT))
        elif metric == "missingValues":
            values = [v for v in args.get("missingValues") or [] if v is not None]
            e = sg.exp.not_(_ident(column).is_(sg.exp.null()))
            if values:
                e = sg.exp.and_(
                    e,
                    sg.exp.not_(
                        sg.exp.In(this=_ident(column), expressions=[_lit(v) for v in values])
                    ),
                )
            self.out.append(e.sql(SQL_DIALECT))
        elif metric == "invalidValues" and "validValues" in args and "pattern" not in args:
            values = list(args["validValues"])
            e = sg.exp.In(this=_ident(column), expressions=[_lit(v) for v in values])
            self.out.append(_or_null(column, e, self.required(column)))
            if self.required(column):
                self.valued.add(column)
        elif metric == "invalidValues":
            self.skip(
                column,
                rule,
                "a pattern: ODCS's regular expressions are ECMA-262, the engines' differ",
            )
        else:
            self.skip(column, rule, f"metric {metric!r} sverify does not read")

    def relationship(self, rel: Any) -> None:
        """A relationship on the object: a foreign key from its columns to the
        columns of one table (`from` and `to` as one reference each, or lists
        of the same length)."""
        from sverify.conditions import references

        def refs(v: Any) -> list[tuple[str, str] | None]:
            return [self.resolve(r) for r in (v if isinstance(v, list) else [v])]

        if not (isinstance(rel, Mapping) and rel.get("type", "foreignKey") == "foreignKey"):
            self.skip(None, rel, "a relationship that is not a foreign key")
            return
        src, dst = refs(rel.get("from")), refs(rel.get("to"))
        if None in src or None in dst or len(src) != len(dst):
            self.skip(None, rel, _UNDEFINED)
        elif {t for t, _ in src} != {self.table}:  # type: ignore[misc]
            self.skip(None, rel, "a foreign key from another table")
        elif len({t for t, _ in dst}) > 1:  # type: ignore[misc]
            self.skip(None, rel, "a foreign key to the columns of several tables")
        else:
            cols = [c for _, c in src]  # type: ignore[misc]
            to = (dst[0][0], [c for _, c in dst])  # type: ignore[index, misc]
            try:
                self.out.append(references(*cols, to=to))
            except ValueError as e:  # a column repeated
                self.skip(None, rel, str(e))

    def rule(self, column: str | None, rule: Any) -> None:
        if not isinstance(rule, Mapping):
            self.skip(column, rule, "not a rule")
            return
        if _is_zero(rule) or rule.get("metric") == "rowCount":
            self.dispatch(column, rule)
            return
        from sverify.conditions import threshold

        # A rule that lets some rows fail: what it counts, stated on every
        # row, proves it (`sverify.threshold`), never assumed of an input.
        # datacontract-cli runs it as a Soda check with these thresholds
        # (sodacl_check_builder.to_sodacl_thresholds, v1.2.12); with no row
        # counted, Soda's count and percent are 0, the empty table included
        # (soda-core v3.5.6, derived_metric.derive_*_percentage).
        start, valued, unread = len(self.out), set(self.valued), len(self.unread)
        self.dispatch(column, {**rule, "mustBe": 0, "unit": None})
        self.valued = valued
        if len(self.unread) > unread:
            self.unread[unread:] = [
                Unread(self.table, column, rule, u.why, u.kind) for u in self.unread[unread:]
            ]
            return
        try:
            self.out[start:] = [threshold(c, passes=_comparisons(rule)) for c in self.out[start:]]
        except ValueError as e:
            del self.out[start:]
            self.skip(column, rule, str(e).removeprefix("threshold: "))

    def dispatch(self, column: str | None, rule: Mapping[str, Any]) -> None:
        kind = rule.get("type") or ("library" if rule.get("metric") or rule.get("rule") else None)
        if kind == "library":
            self.library(column, rule)
        elif kind == "sql":
            self.sql(column, rule)
        elif kind == "text":
            self.skip(column, rule, "free text")
        elif kind == "custom":
            self.skip(column, rule, f"a rule for engine {rule.get('engine')!r}")
        else:
            self.skip(column, rule, f"a rule of type {kind!r}")

    def property(self, p: Mapping[str, Any]) -> None:
        from sverify.conditions import references, unique

        col = p["name"]
        start = len(self.out)
        # A single-column primary key is the column's uniqueness; a member of a
        # composite key is unique on its own only if the contract says so.
        alone = sum(1 for q in self.cols.values() if q.get("primaryKey")) == 1
        if p.get("unique") and not (p.get("primaryKey") and alone):
            self.out.append(unique(col))
        if enum := p.get("enum"):
            values = [v.get("value") if isinstance(v, Mapping) else v for v in enum]
            e = sg.exp.In(this=_ident(col), expressions=[_lit(v) for v in values])
            self.out.append(_or_null(col, e, self.required(col)))
            if self.required(col):
                self.valued.add(col)
        opts = p.get("logicalTypeOptions") or {}
        logical = p.get("logicalType")
        # A temporal bound is a literal of the column's own type.
        t = _ibis_type(p)
        cast = (
            ("TIMESTAMP" if t.timezone is None else "TIMESTAMPTZ")
            if t.is_timestamp()
            else "DATE"
            if t.is_date()
            else "TIME"
            if t.is_time()
            else None
        )
        bounds = [
            ("minimum", sg.exp.GTE),
            ("exclusiveMinimum", sg.exp.GT),
            ("maximum", sg.exp.LTE),
            ("exclusiveMaximum", sg.exp.LT),
        ]
        for key, op in bounds:
            if key not in opts:
                continue
            v = opts[key]
            lit = _lit(v)
            if t.is_timestamp() and t.timezone is not None and not _OFFSET.search(str(v)):
                # DuckDB reads it in the session's time zone (D53).
                self.skip(col, {key: v}, f"a {key} without a time zone on a timestamp with one")
                continue
            if t.is_timestamp() and t.timezone is None and _OFFSET.search(str(v)):
                # DuckDB's CAST to TIMESTAMP drops the offset (#864).
                self.skip(col, {key: v}, f"a {key} with a time zone on a timestamp without one")
                continue
            if cast is not None:
                lit = sg.exp.cast(sg.exp.Literal.string(str(v)), cast)
            elif not isinstance(v, int | float) or isinstance(v, bool):
                self.skip(col, {key: v}, f"a {key} sverify cannot read for {logical}")
                continue
            self.out.append(_or_null(col, op(this=_ident(col), expression=lit), self.required(col)))
        for key, op in (("minLength", sg.exp.GTE), ("maxLength", sg.exp.LTE)):
            if key in opts:
                e = op(this=sg.exp.Length(this=_ident(col)), expression=_lit(int(opts[key])))
                self.out.append(_or_null(col, e, self.required(col)))
        if "pattern" in opts:
            pat = opts["pattern"]
            if isinstance(pat, str) and simple_regex(pat):
                e = sg.exp.RegexpLike(this=_ident(col), expression=_lit(pat))
                self.out.append(_or_null(col, e, self.required(col)))
            else:
                self.skip(
                    col,
                    {"pattern": pat},
                    "a pattern outside the regular expressions all engines agree on",
                )
        for key in ("format", "multipleOf"):
            if key in opts:
                self.skip(col, {key: opts[key]}, f"logicalTypeOptions.{key}")
        for rel in p.get("relationships") or []:
            if not (isinstance(rel, Mapping) and rel.get("type", "foreignKey") == "foreignKey"):
                self.skip(col, rel, "a relationship that is not a foreign key")
            elif to := self.resolve(rel.get("to")):
                self.out.append(references(col, to=to))
            else:
                self.skip(col, rel, _UNDEFINED)
        for r in p.get("quality") or []:
            self.rule(col, r)
        if p.get("required") and col not in self.valued:
            self.out.insert(start, _ident(col).is_(sg.exp.null()).not_().sql(SQL_DIALECT))
        self.nested(col, p)

    def nested(self, path: str, p: Mapping[str, Any]) -> None:
        """List the rules on the fields under `p` (an object's `properties`, an
        array's `items`) as unread: sverify's conditions are on top-level
        columns only."""
        items = p.get("items")
        children = [*(p.get("properties") or []), *([items] if isinstance(items, Mapping) else [])]
        for child in children:
            if not isinstance(child, Mapping):
                continue
            sub = f"{path}.{child.get('name', 'items')}"
            rules = {k: child[k] for k in _RULE_KEYS if child.get(k)}
            if rules:
                self.skip(sub, rules, "a rule on a nested field")
            self.nested(sub, child)


def read(
    source: str | Path | Mapping[str, Any],
    *,
    strict: bool = False,
) -> ODCSContract:
    """Read an ODCS contract as conditions.

    Each schema object gives a list of conditions (`ODCSContract.conditions`):
    `required` columns NOT NULL, the `primaryKey` columns `sv.key`,
    `unique` columns and `duplicateValues` rules `sv.unique`, value sets
    (`enum`, `invalidValues` with `validValues`) `IN` lists, the bounds in
    `logicalTypeOptions` comparisons, `rowCount` caps `sv.max_rows`, foreign
    keys `sv.references`, and `sql` rules of the form `SELECT COUNT(*) FROM
    {object} WHERE <rows that break it>` that must be 0 the condition that
    no row is counted. ODCS leaves NULLs to `required`, so on a column that
    may be NULL a rule on values lets NULL through.

    Every other rule (free text, a custom engine's, a pattern, a threshold
    other than 0, a share of rows) is listed in `unread`, with the reason,
    and `read` warns.

    Args:
        source: A file (YAML, or JSON by its `.json` suffix), the document's
            text, or the document as a dict.
        strict: Raise if any rule is unread. Default False: warn.

    Returns:
        An `ODCSContract`.

    Raises:
        ValueError: The document is no ODCS 3.x contract; it names a schema
            object, or an object's property, twice; a `required`, `unique` or
            `primaryKey` is not true or false; or, with `strict`, some rule is
            unread.
    """
    doc = _load(source)
    if not isinstance(doc, dict) or doc.get("kind", "DataContract") != "DataContract":
        raise ValueError("not an ODCS data contract (kind: DataContract)")
    api = doc.get("apiVersion")
    if api not in _READS:
        raise ValueError(
            f"ODCS apiVersion {api!r}: sverify reads {', '.join(_READS)}; it writes {ODCS_VERSION}"
        )
    from sverify.conditions import key

    out = ODCSContract(doc)
    resolve = _resolver(doc)
    for obj in doc.get("schema") or []:
        name = obj.get("name")
        if name in out.tables:
            raise ValueError(f"the contract names two schema objects {name!r}")
        props = _properties(name, obj)
        r = _Reader(name, props, resolve)
        pk = sorted(
            (p for p in props.values() if p.get("primaryKey")),
            key=lambda p: p.get("primaryKeyPosition", -1),
        )
        if pk:
            r.out.append(key(*(p["name"] for p in pk)))
        for p in props.values():
            r.property(p)
        for rel in obj.get("relationships") or []:
            r.relationship(rel)
        for rule in obj.get("quality") or []:
            r.rule(None, rule)
        out.tables[name] = _dedupe(r.out)
        out.unread += r.unread
    if out.unread:
        text = "\n".join(f"  {u}" for u in out.unread)
        if strict:
            raise ValueError(f"{len(out.unread)} ODCS rule(s) sverify cannot read:\n{text}")
        warnings.warn(
            f"{len(out.unread)} ODCS rule(s) sverify cannot read (ODCSContract.unread):\n{text}",
            UnreadRuleWarning,
            stacklevel=2,
        )
    return out


_FLAGS = ("required", "unique", "primaryKey")
"""The properties' flags that make a condition, Booleans in ODCS's schema."""


def _properties(table: str, obj: Mapping[str, Any]) -> dict[str, dict[str, Any]]:
    """Schema object `table`'s properties by name. Two properties of one name,
    or a flag that is not a Boolean (`required: "false"`), raise: either
    would make conditions the contract does not state (#4354)."""
    props: dict[str, dict[str, Any]] = {}
    for p in obj.get("properties") or []:
        if "name" not in p:
            continue
        if p["name"] in props:
            raise ValueError(f"schema object {table!r} names two properties {p['name']!r}")
        for f in _FLAGS:
            if f in p and not isinstance(p[f], bool):
                raise ValueError(
                    f"{table}.{p['name']}: {f} is {p[f]!r}; ODCS gives it as true or false"
                )
        props[p["name"]] = p
    return props


def _dedupe(conds: Sequence[Any]) -> list[Any]:
    from sverify.conditions import label

    seen: set[str] = set()
    out = []
    for c in conds:
        lab = label(c)
        if lab not in seen:
            seen.add(lab)
            out.append(c)
    return out

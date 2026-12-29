"""Untidy tables for the random tests: the types, values and names that real tables have.

Of 81 confirmed wrong results, 32 needed a type, a value or a name the generators never
drew. A `Table` has a plain key beside one to three columns of any type DuckDB can
declare, from `KINDS`, with NULL and the type's extreme values, and names that may clash
with sverify's own helper columns (`helper_names`), DuckDB's words or another table's
column.

Everything is drawn from a `random.Random`, which Hypothesis has as well
(`st.randoms(use_true_random=False)`). Values are kept as SQL literals, so that a table
goes into a finding's record as it is (`Table.record`) and DuckDB makes it again.
"""

from __future__ import annotations

import dataclasses
import functools
import importlib.util
import math
import random
import re
from collections.abc import Sequence
from decimal import Decimal
from pathlib import Path
from typing import Any

import duckdb


@dataclasses.dataclass(frozen=True)
class Kind:
    """A column type: its name in DuckDB, the part it plays in a query, and its values."""

    sql: str
    role: str
    """`n`: an integer, `f`: a float32, `r`: a double, `m`: a decimal, `s`: text,
    `b`: a boolean, `e`: an ENUM, `o`: any other, only stored, compared and counted."""
    plain: tuple[str, ...]
    """Everyday values, as literals."""
    extreme: tuple[str, ...] = ()
    """The type's ends, and those that compare or print oddly."""
    weight: int = 4
    foreign: bool = False
    """A type no plan holds. Sverify refuses a query that reads the column, and every
    condition on its table (#350, #5651), and Arrow has it as another type."""

    def literal(self, value: str) -> str:
        return f"CAST({value} AS {self.sql})"


def _integer(sql: str, bits: int, weight: int = 4, signed: bool = True) -> Kind:
    least, most = (-(2 ** (bits - 1)), 2 ** (bits - 1) - 1) if signed else (0, 2**bits - 1)
    ends = (str(least), str(most), str(most - 1))
    return Kind(sql, "n", ("0", "1", "2", "3", "100"), ends, weight, foreign=not signed)


_REALS = ("0.1", "0.2", "0.3", "0.5", "0.7", "1", "2.5")
_ODD_REALS = ("'nan'", "'inf'", "'-inf'", "'-0.0'", "16777217", "1e-30")

#: The types DuckDB can declare, but for BIT and UHUGEINT, which have no name in Ibis.
KINDS: tuple[Kind, ...] = (
    _integer("TINYINT", 8, weight=6),
    _integer("SMALLINT", 16, weight=6),
    _integer("INTEGER", 32, weight=6),
    _integer("BIGINT", 64),
    # DuckDB writes a HUGEINT to Arrow as a DECIMAL(38, 0) and crashes on reading one of 39 digits.
    _integer("HUGEINT", 127, weight=2),
    Kind("FLOAT", "f", _REALS, (*_ODD_REALS, "3.4e38"), 10),
    Kind("DOUBLE", "r", _REALS, (*_ODD_REALS, "1.7e308"), 6),
    Kind("DECIMAL(4, 1)", "m", ("0.0", "0.5", "1.5", "-2.5"), ("999.9", "-999.9")),
    Kind("DECIMAL(18, 3)", "m", ("0.000", "0.125", "2.500"), ("999999999999999.999",)),
    Kind("DECIMAL(38, 10)", "m", ("0.1", "2.5"), (f"{'9' * 28}.{'9' * 10}",), 2),
    Kind(
        "VARCHAR",
        "s",
        ("'x'", "'y'", "'abc'"),
        ("''", "' '", "'007'", "'7'", "'true'", "'2024-01-01'", "'NaN'", "'1e3'", "'X'", "'ä'"),
        6,
    ),
    # Not in the order of the alphabet, which is what an ENUM sorts by.
    Kind("ENUM('low', 'high', 'a', '')", "e", ("'low'", "'high'"), ("'a'", "''"), 6),
    Kind("BOOLEAN", "b", ("true", "false")),
    Kind("DATE", "o", ("'2024-01-01'", "'2024-02-29'"), ("'0001-01-01'", "'9999-12-31'")),
    Kind("TIME", "o", ("'10:00:00'", "'00:00:00'"), ("'23:59:59.999999'",)),
    Kind("TIMESTAMP", "o", ("'2024-01-01'", "'2024-01-01 10:00:00'"), ("'1969-12-31 23:59:59'",)),
    Kind("TIMESTAMP_S", "o", ("'2024-01-01'", "'2024-01-01 10:00:00'"), weight=2),
    Kind("TIMESTAMP_MS", "o", ("'2024-01-01'", "'2024-01-01 10:00:00.001'"), weight=2),
    Kind("TIMESTAMP_NS", "o", ("'2024-01-01'", "'2024-01-01 10:00:00.000000001'"), weight=2),
    Kind("TIMESTAMPTZ", "o", ("'2024-01-01 00:00+00'", "'2024-01-01 00:00+02'"), weight=2),
    Kind("BLOB", "o", ("'ab'", "'AB'"), ("''",), 2),
    Kind("INTEGER[]", "o", ("[1, 2]", "[1]"), ("[]", "[NULL]"), 2),
    Kind(
        "STRUCT(x INTEGER, y VARCHAR)", "o", ("{'x': 1, 'y': 'a'}",), ("{'x': NULL, 'y': ''}",), 2
    ),
    Kind("MAP(VARCHAR, INTEGER)", "o", ("MAP {'a': 1}",), ("MAP {}",), 1),
    _integer("UTINYINT", 8, weight=1, signed=False),
    _integer("UBIGINT", 64, weight=1, signed=False),
    Kind("TIMETZ", "o", ("'10:00:00+02'", "'08:00:00+00'"), weight=1, foreign=True),
    Kind("UUID", "o", ("'00000000-0000-0000-0000-000000000001'",), weight=1, foreign=True),
    Kind("INTERVAL", "o", ("'1 month'", "'30 days'"), weight=1, foreign=True),
)
BY_SQL = {kind.sql: kind for kind in KINDS}

#: The packages whose helper names a table's column may have as well.
PACKAGES = ("sverify", "sverify_duckdb")
_HELPER = re.compile(r"(?<![\w$])(?:__[a-z]\w*[a-z0-9]|\$[a-z][a-z_]*[a-z])(?![\w$])")


@functools.cache
def helper_names() -> tuple[str, ...]:
    """The names sverify's source gives columns and tables of its own (`__hi`, `$delta`),
    read from it, so that a new one is drawn here without being listed."""
    found: set[str] = set()
    for package in PACKAGES:
        spec = importlib.util.find_spec(package)
        for folder in (spec.submodule_search_locations if spec else None) or ():
            for file in Path(folder).rglob("*.py"):
                found.update(_HELPER.findall(file.read_text(encoding="utf-8")))
    return tuple(sorted(found))


def helper_name(rng: random.Random) -> str:
    """One of them, by `random` and not `choice`: a new helper leaves a seed's other draws alone."""
    names = helper_names()
    return names[int(rng.random() * len(names))]


PLAIN_NAMES = ("x", "y", "h", "price", "day")
#: DuckDB's words and hidden columns, names that need their quotes, and those of the other
#: tables' columns, also in another case.
ODD_NAMES = (
    *("rowid", "order", "select", "end", "value", "count", "offset", "row_number", "all"),
    *("two words", "1st", "ä", "Price", "a", "b", "A", "B"),
    # What a parser of names may read as another one, `k` or `a` (#6359).
    *("$k", "@k", ":k", '"k"', "'k'", "k;", "k--", "t.a", "$a"),
)
TABLE_NAMES = ("$o", "@z", '"z"', "main.z", "two words", "order", "Z", "__k")


def same(a: str, b: str) -> bool:
    """Whether DuckDB takes the two for one name."""
    return a.lower() == b.lower()


def column_name(rng: random.Random) -> str:
    """A name: every third one is a helper's of sverify, every fifth is odd."""
    kind = rng.random()
    if kind < 0.33:
        return helper_name(rng)
    return rng.choice(ODD_NAMES if kind < 0.53 else PLAIN_NAMES)


def quoted(name: str) -> str:
    """The name as a query writes it."""
    if name in PLAIN_NAMES or name in ("k", "z"):
        return name
    return '"' + name.replace('"', '""') + '"'


def key(name: str) -> str:
    """The name as `tables=` takes it: one with a dot or a quote is written as in SQL, since a
    key is a path of names there. Any other stands for itself."""
    return quoted(name) if "." in name or '"' in name else name


@dataclasses.dataclass(frozen=True)
class Table:
    """A table: its columns, by name and type, its rows as literals, and its name."""

    columns: tuple[tuple[str, str], ...]
    rows: tuple[tuple[str, ...], ...]
    name: str = "z"

    def kinds(self) -> list[tuple[str, Kind]]:
        return [(name, BY_SQL[sql]) for name, sql in self.columns]

    @property
    def foreign(self) -> bool:
        """Has it a column of a type no plan holds?"""
        return any(kind.foreign for _, kind in self.kinds())

    def create(self, con: duckdb.DuckDBPyConnection, rows: Sequence[Any]) -> None:
        """Store it in `con`, with `rows` of its own."""
        name = quoted(self.name)
        columns = ", ".join(f"{quoted(c)} {sql}" for c, sql in self.columns)
        con.execute(f"CREATE OR REPLACE TABLE {name} ({columns})")
        if rows:
            values = ", ".join(f"({', '.join(row)})" for row in rows)
            con.execute(f"INSERT INTO {name} VALUES {values}")

    def requires(self) -> list[str]:
        """What its numbers meet: the bounds under which arithmetic on them is proved."""
        if self.foreign:
            return []
        out = []
        for i, (name, kind) in enumerate(self.kinds()):
            values = {row[i] for row in self.rows} - {"NULL"}
            if kind.role not in "nfrm" or not values or any("'" in v for v in values):
                continue
            least, most = min(map(Decimal, values)), max(map(Decimal, values))
            if kind.role in "fr":  # a float32 is a little beside its literal
                least, most = math.floor(least), math.ceil(most)
                if max(-least, most) > 2**24:
                    continue
            if max(-least, most) >= 2**63:
                continue  # a condition's integers are BIGINTs
            c = quoted(name)
            out.append(f"{c} IS NULL OR {c} BETWEEN {least} AND {most}")
        return out

    def record(self) -> dict[str, Any]:
        """It as JSON holds it."""
        return dataclasses.asdict(self)

    @classmethod
    def read(cls, record: dict[str, Any]) -> Table:
        """The table of a `record`."""
        columns, rows = (tuple(map(tuple, record[key])) for key in ("columns", "rows"))
        return cls(columns, rows, record["name"])


def _pool(rng: random.Random, kind: Kind) -> tuple[str, ...]:
    """The values a column draws from: every second one meets its type's extremes."""
    return (*kind.plain, *(kind.extreme if rng.random() < 0.5 else ()), "NULL")


def beside(rng: random.Random, first: Table) -> Table:
    """A second table, which a `NATURAL JOIN` or a `USING` joins to `first`: `k` and most of
    its untidy columns come again, some in another case or of another type, with values the
    two share, and one column of its own (#6382)."""
    columns = [("k", BY_SQL["INTEGER"])]
    values: list[tuple[str, ...]] = [("1", "2", "3")]
    for i, (name, kind) in enumerate(first.kinds()):
        if i == 0 or (len(first.columns) > 2 and rng.random() < 0.3):
            continue
        swapped = name.swapcase() if rng.random() < 0.1 else name
        if rng.random() < 0.15:
            kind = rng.choices(KINDS, [k.weight for k in KINDS])[0]
            seen: tuple[str, ...] = ()
        else:
            seen = tuple(row[i] for row in first.rows)
        columns.append((swapped, kind))
        values.append((*seen, *_pool(rng, kind)))
    own = rng.choices(KINDS, [k.weight for k in KINDS])[0]
    name = column_name(rng)
    while any(same(name, other) for other, _ in columns):
        name = column_name(rng)
    # Anywhere but before `k`, so that a column list or a join doesn't end with it.
    at = rng.randint(1, len(columns))
    columns.insert(at, (name, own))
    values.insert(at, _pool(rng, own))
    rows = tuple(tuple(map(rng.choice, values)) for _ in range(rng.randint(2, 5)))
    names = [n for n in TABLE_NAMES if not same(n, first.name)]
    table = rng.choice(names) if rng.random() < 0.2 else "w"
    return Table(tuple((n, kind.sql) for n, kind in columns), rows, table)


def draw(rng: random.Random) -> Table:
    """A table with a plain key `k` and one to three untidy columns, often two of one type:
    what goes wrong between two columns needs both."""
    kinds: list[Kind] = []
    for _ in range(rng.choice([1, 2, 2, 3])):
        again = kinds and rng.random() < 0.4
        kinds.append(kinds[-1] if again else rng.choices(KINDS, [k.weight for k in KINDS])[0])
    names = ["k"]
    while len(names) <= len(kinds):
        name = column_name(rng)
        if not any(same(name, n) for n in names):
            names.append(name)
    pools = [_pool(rng, kind) for kind in kinds]
    rows = [
        (str(rng.choice([1, 2, 3, i])), *(rng.choice(pool) for pool in pools))
        for i in range(rng.randint(3, 7))
    ]
    types = ["INTEGER", *(kind.sql for kind in kinds)]
    name = rng.choice(TABLE_NAMES) if rng.random() < 0.2 else "z"
    return Table(tuple(zip(names, types, strict=True)), tuple(rows), name)

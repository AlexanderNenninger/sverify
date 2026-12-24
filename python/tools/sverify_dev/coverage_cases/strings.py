"""Coverage cases: strings."""

from __future__ import annotations

from typing import cast

import ibis
import ibis.expr.types as ir

from sverify._engines import SUPPORTED
from sverify_dev.coverage_cases._common import (
    Case,
    R,
    V,
    case,
    t,
)

SEP = cast(ir.StringValue, ibis.literal(", "))

CASES: list[Case] = [
    case("strings", "upper", V, lambda: t.select(x=t.name.upper())),
    case("strings", "length", V, lambda: t.select(x=t.name.length())),
    case("strings", "concat", V, lambda: t.select(x=t.name + "!")),
    case("strings", "substr", V, lambda: t.select(x=t.name.substr(0, 2))),
    case("strings", "split", V, lambda: t.select(x=t.name.split("a"), y=t.name.split("a")[0])),
    case("strings", "contains", V, lambda: t.filter(t.name.contains("a"))),
    case("strings", "startswith", V, lambda: t.filter(t.name.startswith("a"))),
    case("strings", "like", V, lambda: t.filter(t.name.like("a%"))),
    case("strings", "re_search", V, lambda: t.filter(t.name.re_search("^a"))),
    case("strings", "strip", V, lambda: t.select(x=t.name.strip())),
    case("strings", "lpad", V, lambda: t.select(x=t.name.lpad(5, "-"))),
    case("strings", "rpad", V, lambda: t.select(x=t.name.rpad(t.qty))),
    case("strings", "repeat", V, lambda: t.select(x=t.name.repeat(t.qty))),
    case("strings", "reverse", V, lambda: t.select(x=t.name.reverse())),
    case("strings", "right", V, lambda: t.select(x=t.name.right(t.qty))),
    case("strings", "replace", V, lambda: t.select(x=t.name.replace("a", "o"))),
    case("strings", "replace ''", V, lambda: t.select(x=t.name.replace("", "-"))),
    case("strings", "ilike", V, lambda: t.filter(t.name.ilike("A%"))),
    # A start other than a non-negative integer literal is refused (ruling 425).
    case("strings", "find from", V, lambda: t.select(x=t.name.find("a", 2))),
    case("strings", "find from a column", R, lambda: t.select(x=t.name.find("a", t.qty))),
    case("strings", "ascii", V, lambda: t.select(x=t.name.ascii_str())),
    case("strings", "join", V, lambda: t.select(x=SEP.join([t.name, "x", t.name]))),
    case("strings", "levenshtein", V, lambda: t.select(x=t.name.levenshtein("bob"))),
    case("strings", "find_in_set", V, lambda: t.select(x=t.name.find_in_set(["bob", "ada"]))),
    case("strings", "capitalize", V, lambda: t.select(x=t.name.capitalize())),
    case("strings", "slice", V, lambda: t.select(x=t.name[1:3], y=t.name[:2], z=t.name[1:])),
    case("strings", "translate", R, lambda: t.select(x=t.name.translate("ab", "xy"))),
    case("strings", "re_extract", V, lambda: t.select(x=t.name.re_extract("^(a|b)(.)", 2))),
    case("strings", "re_replace", V, lambda: t.select(x=t.name.re_replace("[aeiou]", r"<\0>"))),
    case(
        "strings",
        "hexdigest",
        V,
        lambda: t.select(m=t.name.hexdigest("md5"), s=t.name.hexdigest("sha256")),
    ),
    # DuckDB's `hash()` is its own, and changes between versions.
    case("strings", "hash", R, lambda: t.select(x=t.name.hash())),
    case("strings", "host", R, lambda: t.select(x=t.name.host())),
]

#: Snowflake's case mapping is recorded privately (D51): its writer runs `UPPER` and
#: `LOWER` on literals only until the private fact shows the table.
CASE_MAPPING = {"snowflake": "case mapping is not stated"}

REFUSED: dict[str, dict[str, str]] = {
    "upper": CASE_MAPPING,
    "capitalize": CASE_MAPPING,
    "re_extract": {"snowflake": "see the open coverage issues"},
    "re_replace": {"snowflake": "see the open coverage issues"},
    # A black box of DuckDB's own.
    "split": {
        **{e: "the black box string_split" for e in SUPPORTED if e != "duckdb"},
        "snowflake": "see the open coverage issues",
    },
    # Polars has no digests (polars-string-functions-missing).
    "hexdigest": {
        "polars": "polars-string-functions-missing",
        "snowflake": "see the open coverage issues",
    },
    # Polars has no levenshtein (#1270).
    "levenshtein": {"polars": "polars-string-functions-missing"},
}

NO_DUCKDB_SQL = {
    # The whole case: its strings may be non-ASCII.
    "levenshtein": "D43: the reference raises nonAscii where DuckDB's levenshtein counts",
}

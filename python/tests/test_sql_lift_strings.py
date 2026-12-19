"""Strings in DuckDB SQL through sverify's own lift (`sverify.sql_lift`):
the eval and round-trip checks, and the refusals."""

import json

import ibis
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from _sql_lift import SCHEMAS, TABLES
from sverify import Verdict
from sverify.engine import run_checker
from sverify.plan_json import Unsupported as Refused
from sverify_dev.lift import check
from sverify_duckdb.sql import lift_duckdb as lift

SCHEMA_T = ibis.schema({"s": "string", "a": "int64"})

pytestmark = pytest.mark.backend("duckdb")

#: Queries of the subset, each through the eval and round-trip checks.
QUERIES = [
    # `||` casts an integer or boolean to VARCHAR first, as DuckDB does (dbt-real).
    "SELECT id, customer || qty AS a, qty || id AS b, customer || (amount > 4) AS c,"
    " 'n' || -5 AS d, 'n' || true AS e, 'n' || NULL::INTEGER AS f FROM orders",
    # Strings: DuckDB counts characters (code points) from 1; LIKE has no
    # escape character; `||` is NULL with a NULL, `concat` leaves NULLs out.
    "SELECT id, length(customer) AS l, substring(customer, 2, 2) AS a,"
    " substring(customer, -2, 2) AS b, substring(customer, 0, 2) AS c, substr(customer, 2) AS d"
    " FROM orders",
    # The ends of the offsets and lengths DuckDB takes (#336).
    "SELECT substring(customer, 4294967295, 2) AS a, substring(customer, -4294967296, 4294967295)"
    " AS b, substring(customer, 1, 4294967295) AS c FROM orders",
    "SELECT id, trim('  ' || customer || ' ') AS t, ltrim(customer, 'a') AS l,"
    " rtrim(customer, 'y') AS r FROM orders",
    "SELECT id, strpos(customer, 'a') AS p, position('d' IN customer) AS q,"
    " contains(customer, 'd') AS c, starts_with(customer, 'a') AS s, ends_with(customer, 'b') AS e,"
    " prefix(customer, 'c') AS pf, suffix(customer, 'y') AS sf FROM orders",
    "SELECT id FROM orders WHERE customer LIKE 'a%' OR customer NOT LIKE '_o_'",
    "SELECT id, customer ILIKE 'ADA' AS i, customer NOT ILIKE '%B' AS n FROM orders",
    "SELECT id, customer || '!' AS a, concat(customer, '-', customer) AS b,"
    " replace(customer, 'a', 'A') AS r, repeat(customer, qty) AS t, left(customer, 2) AS f,"
    " upper(customer) AS u, lower(customer) AS lo FROM orders",
    # `ascii` is the code point of the first character, 0 for '' (#328);
    # `levenshtein` the edit distance in characters. Both agree with DuckDB on
    # ASCII text, which the reference requires (D43).
    "SELECT id, ascii(customer) AS a, ascii('') AS e, levenshtein(customer, 'bob') AS l,"
    " levenshtein(customer, customer || 'x') AS m FROM orders",
    # Digests: lowercase hex of the UTF-8 bytes (#725), and the surrogate key
    # dbt_utils.generate_surrogate_key writes.
    "SELECT id, md5(customer) AS m, sha256(customer) AS s FROM orders",
    "SELECT md5(cast(coalesce(cast(id AS TEXT), '_dbt_utils_surrogate_key_null_') || '-'"
    " || coalesce(cast(customer AS TEXT), '_dbt_utils_surrogate_key_null_') AS TEXT)) AS k"
    " FROM orders",
    # Regular expressions (#808): RE2's, which Lean evaluates; `regexp_extract`
    # is '' without a match or past the groups, `regexp_replace` replaces the
    # first match, every one with 'g'.
    "SELECT id, regexp_matches(customer, '^a') AS m, regexp_full_match(customer, 'a|bob|c.') AS f,"
    " regexp_extract(customer || '42', '([a-z]+)([0-9]+)', 2) AS e,"
    " regexp_extract(customer, 'x(y)', 1) AS n, regexp_extract(customer, 'a(d)', 3) AS g,"
    " regexp_extract(customer, '[a-c]') AS z, regexp_replace(customer, '[ab]', '_') AS r1,"
    " regexp_replace(customer, '[ab]', '_', 'g') AS r2,"
    # A `-` that starts or ends a character class is a literal dash (#3131).
    " regexp_matches(customer || '-1', '^[a-z0-9-]+$') AS d,"
    " regexp_matches(customer, '[^-a]') AS d2"
    " FROM orders",
    # `right` counts characters, all but the first `-n` for a negative `n`;
    # `lpad` and `rpad` cut `s` to `n` characters, or fill it with the fill
    # repeated and cut (#808).
    "SELECT id, right(customer, 2) AS r, right(customer, -1) AS r2, right(customer, 10) AS r3,"
    " right(customer, 0) AS r4, right(customer, -9223372036854775808) AS r5,"
    " right(customer, qty - 3) AS r6, right(customer, 2 - qty) AS r7, right(customer, NULL) AS r8,"
    " lpad(customer, 5, 'xy') AS l, rpad(customer, 2, '0') AS p,"
    " rpad(customer, 6, 'é-') AS q, lpad(customer, 0, '*') AS z, lpad(customer, -1, '*') AS n"
    " FROM orders",
    # `split_part` and `string_split(s, sep)[n]`: from 1, from the end for a
    # negative `n`, '' past the pieces; '' splits into characters (#808).
    "SELECT id, split_part(customer || ',x,,y', ',', 1) AS a,"
    " split_part(customer || ',x,,y', ',', 3) AS b, split_part(customer || ',x,,y', ',', -1) AS c,"
    " split_part(customer || ',x,,y', ',', -5) AS c2, split_part(customer, ',', 5) AS d,"
    " split_part(customer, '', 2) AS e, split_part(customer, ',', 0) AS f,"
    " string_split(customer || '--' || customer, '--')[2] AS g, str_split(customer, 'a')[-1] AS h,"
    " str_split(str_split(customer || '//x?y', '//')[2], '?')[1] AS nested"
    " FROM orders",
    # `concat_ws` leaves out NULLs: '' if all are NULL (#808).
    "SELECT o.id, concat_ws('-', o.customer, c.region, NULL) AS k, concat_ws(', ', c.name) AS n,"
    " concat_ws('', c.region, o.customer) AS m FROM orders o LEFT JOIN customers c"
    " ON o.customer = c.name",
]


@pytest.mark.parametrize("query", QUERIES)
def test_eval_and_round_trip(query):
    # A: DuckDB on the SQL, and Lean on the lifted plan. C: DuckDB on the
    # plan Lean writes back.
    result = check(query, TABLES)
    assert result.ok, f"{result.stage}: {result.detail}"


@pytest.mark.parametrize("query", [q for q in QUERIES if isinstance(q, str)])
def test_the_reference_lift_is_checked_too(query):
    plan = json.dumps(lift(query, SCHEMAS, "portable").plan)
    code, out, err = run_checker((), plan)
    assert code == 0, err or out


@pytest.mark.parametrize(
    ("query", "message"),
    [
        ("SELECT reverse(customer) FROM orders", "grapheme clusters"),
        ("SELECT id FROM orders WHERE customer LIKE 'a\\%'", "backslash"),
        ("SELECT id FROM orders WHERE customer LIKE customer", "not a constant"),
        ("SELECT substring(customer, 1, -1) FROM orders", "negative length"),
        ("SELECT customer || price FROM orders", "|| of a float64"),
        ("SELECT sha2(customer, 512) FROM orders", "length other than 256"),
        ("SELECT regexp_matches(customer, 'a', 'i') FROM orders", "with options"),
        # DuckDB's `~` matches anywhere; SQLGlot reads it as a full match (SG-10).
        ("SELECT customer ~ 'a' AS m FROM orders", "operator ~"),
        ("SELECT customer !~ 'a' AS m FROM orders", "operator ~"),
        # Outside `Text.simpleRegex`, and past DuckDB's nine groups.
        ("SELECT regexp_matches(customer, '*') FROM orders", "outside the supported subset"),
        ("SELECT regexp_matches(customer, '\\x{0020}') FROM orders", "outside the supported"),
        ("SELECT regexp_extract(customer, '(a)', 10) FROM orders", "from 0 to 9"),
        ("SELECT regexp_matches(customer, customer) FROM orders", "constant pattern"),
        ("SELECT regexp_replace(customer, 'a', 'b', 'i') FROM orders", "only 'g'"),
        ("SELECT lpad(customer, qty, 'x') FROM orders", "lpad needs a constant int"),
        ("SELECT rpad(customer, 3, '') FROM orders", "empty fill"),
        ("SELECT lpad(customer, 1100000000, 'x') FROM orders", "more than 1048576"),
        ("SELECT split_part(customer, ',', qty) FROM orders", "constant int"),
        ("SELECT right(customer, qty * 1.5) FROM orders", "right by a"),
        # The model's substring takes a constant length (#4351, L72).
        ("SELECT substring(customer, 1, qty) FROM orders", "not a constant integer"),
    ],
)
def test_refusals_say_what(query, message):
    with pytest.raises(Refused, match=message):
        lift(query, SCHEMAS)


def _kinds(sql: str, **kw) -> list[str]:
    import sverify as sv

    kw.setdefault("on_inferred", "off")
    return [i.kind for i in sv.verify(sql, tables=SCHEMAS, counterexamples=0, **kw).errors]


@pytest.mark.parametrize(
    "sql",
    [
        # DuckDB raises outside `[-2³², 2³²)` offsets and `2³²` lengths (#336).
        "SELECT substring(customer, 4294967296, 2) AS s FROM orders",
        "SELECT substring(customer, -4294967297, 2) AS s FROM orders",
        "SELECT substring(customer, 0, 4294967296) AS s FROM orders",
        "SELECT substring(customer, 9223372036854775807, 9223372036854775807) AS s FROM orders",
        # An offset from a column may be anything.
        "SELECT substring(customer, amount) AS s FROM orders",
    ],
)
def test_substring_out_of_range_is_an_error(sql):
    assert "domain error" in _kinds(sql)


def test_substring_in_range_is_proved_safe():
    assert _kinds("SELECT substring(customer, 4294967295, 4294967295) AS s FROM orders") == []
    # A column's type gives its bound (D46): an INTEGER offset is in range.
    assert "domain error" not in _kinds("SELECT substring(customer, qty, 2) AS s FROM orders")
    sql = "SELECT substring(customer, amount, 2) AS s FROM orders"
    within = {"orders": ["amount >= -4294967296", "amount < 4294967296"]}
    assert "domain error" not in _kinds(sql, requires=within)


@pytest.mark.parametrize("start", [-(2**32) - 1, -(2**40), 2**32, 2**40])
def test_the_written_plan_raises_out_of_range(start):
    # DuckDB raises for the offset it sees; the wrap-around arithmetic shifts
    # a negative one, so the written plan guards it.
    import pyarrow as pa

    from sverify.engine import connect, run_plan, written_plan

    con = connect()
    con.put("t", pa.table({"s": ["hello"], "a": pa.array([start], pa.int64())}))
    plan = json.dumps(lift("SELECT substring(s, a, 2) AS x FROM t", {"t": SCHEMA_T}).plan)
    with pytest.raises(Exception, match="(?i)substring offset outside of supported range"):
        run_plan(con, written_plan(plan), "duckdb")


def test_a_surrogate_key_is_never_null():
    """`md5` of a string that is never NULL is never NULL: the `not_null`
    test of a dbt surrogate key is proved (#725)."""
    import sverify as sv

    key = "md5(cast(coalesce(cast(id AS TEXT), '_n_') || '-' || coalesce(customer, '_n_') AS TEXT))"
    report = sv.verify(
        f"SELECT {key} AS k FROM orders",
        tables=SCHEMAS,
        semantics="duckdb",
        ensures=["k IS NOT NULL"],
        counterexamples=0,
    )
    assert report.verdict == Verdict.PROVED


@settings(max_examples=60, deadline=None)
@given(p=st.text(alphabet="ab.*+?()[]{}|^$\\-0129,:dxC", max_size=8))
def test_simple_regex_is_leans(p):
    """`_plan_read.simple_regex` mirrors `Text.simpleRegex`: Lean reads a
    plan's `regexp_extract` of the pattern exactly when Python accepts it."""
    from sverify._plan_read import simple_regex

    plan = json.dumps(lift("SELECT regexp_extract(s, 'a') AS e FROM t", {"t": SCHEMA_T}).plan)
    code, out, err = run_checker((), plan.replace('"a"', json.dumps(p)))
    assert (code == 0) == simple_regex(p), (p, err or out)


def test_a_long_fill_under_the_bound_builds_only_n_characters():
    """`lpad`'s fill constant is `p` repeated as often as `n` needs, not `n`
    times (#2135): a 1,000-character fill to `PAD_MAX` characters writes a
    constant of `PAD_MAX` characters, not of a billion."""
    from sverify.sql_lift.strings import PAD_MAX

    fill = "ab" * 500
    plan = json.dumps(lift(f"SELECT lpad(customer, {PAD_MAX}, '{fill}') FROM orders", SCHEMAS).plan)
    assert PAD_MAX <= len(plan) < 2 * PAD_MAX

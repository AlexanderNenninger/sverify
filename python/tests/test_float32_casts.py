"""A cast of a FLOAT to DOUBLE stays in the written plan, whatever computes the FLOAT (#5572).

The checker doesn't track the width of every value. Where it doesn't, it once took a FLOAT for
a DOUBLE and left the cast out, and DuckDB computed in single precision. The first test asks
every function the checker lists, so a new one is asked too.
"""

import itertools
import json

import ibis
import pytest

import sverify as sv
from sverify import _lean_tables
from sverify._checker import run_checker
from sverify._plan_read import objects
from sverify.engine import written_plan

DOUBLE = {"fp64": {"nullability": "NULLABILITY_NULLABLE"}}


def _type(name):
    return {name: {"nullability": "NULLABILITY_NULLABLE"}}


COLUMNS = {"f": _type("fp32"), "g": _type("fp32"), "i": _type("i64")}


def _field(n):
    return {"selection": {"directReference": {"structField": {"field": n}}, "rootReference": {}}}


def _cast(e, to=DOUBLE):
    return {"cast": {"type": to, "input": e, "failureBehavior": "FAILURE_BEHAVIOR_THROW_EXCEPTION"}}


def _read(columns=COLUMNS):
    types = {"types": list(columns.values()), "nullability": "NULLABILITY_REQUIRED"}
    schema = {"names": list(columns), "struct": types}
    return {"read": {"baseSchema": schema, "namedTable": {"names": ["t"]}}}


def _project(rel, width, *es):
    emit = {"emit": {"outputMapping": [width + n for n in range(len(es))]}}
    return {"project": {"common": emit, "input": rel, "expressions": list(es)}}


def _plan(rel, names, function="add"):
    ext = {"extensionFunction": {"functionAnchor": 1, "name": function}}
    root = {"root": {"input": rel, "names": names}}
    return json.dumps({"extensions": [ext], "relations": [root]})


def _call(args, **more):
    return {"functionReference": 1, "arguments": [{"value": a} for a in args], **more}


def _scalar(args):
    yield _project(_read(), 3, _cast({"scalarFunction": _call(args)}))


def _predicate(name, args):
    """Whether the call is a condition, whose cast is written as a `CASE`."""
    call = {"scalarFunction": _call(args)}
    keep = {"filter": {"input": _read(), "condition": call}}
    return _written(_plan(keep, [*COLUMNS], name)) is not None


def _measure(args):
    by = [{"expr": _field(2), "direction": "SORT_DIRECTION_ASC_NULLS_LAST"}]
    # `mode` takes its own argument's order alone.
    own = [{"expr": args[0], "direction": "SORT_DIRECTION_ASC_NULLS_LAST"}] if args else []
    for sorts in ([], by, own):
        measure = _call(args, sorts=sorts, invocation="AGGREGATION_INVOCATION_ALL")
        agg = {"input": _read(), "groupings": [], "measures": [{"measure": measure}]}
        yield _project({"aggregate": agg}, 1, _cast(_field(0)))


def _window(args):
    by = [{"expr": _field(2), "direction": "SORT_DIRECTION_ASC_NULLS_LAST"}]
    for bounds in (
        {},
        {"lowerBound": {"unbounded": {}}, "upperBound": {"currentRow": {}}},
        {"lowerBound": {"unbounded": {}}, "upperBound": {"unbounded": {}}},
    ):
        call = _call(args, sorts=by, partitions=[], boundsType="BOUNDS_TYPE_ROWS", **bounds)
        inner = _project(_read(), 3, {"windowFunction": call})
        yield _project(inner, 1, _cast(_field(0)))


ARGUMENTS = [_field(0), _field(1), _field(2), {"literal": {"i64": "1"}}, {"literal": {"fp64": 0.5}}]
FLOATS = ARGUMENTS[:2]
SHAPES = {"aggregates": (_measure, _window), "windows": (_window,)}


def _written(plan):
    code, out, _ = run_checker(("--write",), plan)
    return json.loads(out) if code == 0 else None


def _casts(plan):
    return sum("cast" in o and "fp64" in o["cast"].get("type", {}) for o in objects(plan))


#: The functions that take no FLOAT, by what they take. Any other function has to keep the
#: cast of its result or refuse a FLOAT by name, so a new one joins a line here or the test.
NO_FLOAT = {
    "text": "ascii btrim character_length ends_with ilike levenshtein like lower ltrim md5 "
    "regexp_extract regexp_match regexp_replace repeat replace reverse rtrim sha256 starts_with "
    "str_concat strpos substring upper",
    "dates and timestamps": "date_bin date_diff date_part date_trunc strftime",
    "integers": "bitwise_and bitwise_or bitwise_shift_left bitwise_shift_right bitwise_xor",
    "booleans": "and not or",
    "lists": "all_match any_match array_length cardinality filter flatten transform",
    "a list and a value of its element type, never two numbers": "list_contains list_position "
    "list_prepend",
    "no argument, or a constant": "cume_dist dense_rank ntile percent_rank rank row_number",
    "nothing in a front end's plan: the checker's own": "greatest least nanvl "
    "sverify_decimal_avg sverify_decimal_div sverify_pair sverify_raise sverify_split_first",
    "a FLOAT, for a list, which has no cast to DOUBLE": "array_agg",
    "a value that may hold a double, until #348": "list_contains list_position",
}


def _plans(area, name):
    """Plans of a function with a FLOAT argument under a cast to DOUBLE."""
    for n in range(1, 4):
        for args in itertools.product(ARGUMENTS, repeat=n):
            if any(a in FLOATS for a in args):
                for shape in SHAPES.get(area, (_scalar,)):
                    for rel in shape(args):
                        yield args, shape, _plan(rel, ["v"], name)


def test_every_function_keeps_the_cast_of_its_result():
    names = {(r["area"], r["name"]) for r in _lean_tables.export("functions")}
    # Names that the parser takes and the table has under another.
    names |= {("core", n) for n in ("coalesce", "nullif", "greatest_skip_null", "least_skip_null")}
    settled, lost = set(), set()
    for area, name in sorted(names):
        for args, shape, plan in _plans(area, name):
            code, out, err = run_checker(("--write",), plan)
            if code == 0 or "FLOAT (fp32) values" in err:
                settled.add(name)
            kept = code != 0 or _casts(json.loads(out))
            if not kept and not (shape is _scalar and _predicate(name, args)):
                lost.add(name)
    assert not lost
    no_float = {n for line in NO_FLOAT.values() for n in line.split()}
    assert {n for _, n in names} - settled == no_float


#: The plan names FLOAT here alone.
ONLY_HERE = {
    "a column": ({"f": "float32"}, lambda t: ibis.greatest(t.f, t.f)),
    "a list's element": ({"l": "array<float32>"}, lambda t: t.l[0]),
    "a struct's field": ({"s": "struct<a: float32>"}, lambda t: t.s.a),
    "an unnested list": ({"l": "array<float32>"}, None),
}


@pytest.mark.parametrize("name", ONLY_HERE)
def test_a_float_is_seen_wherever_its_type_stands(name):
    columns, value = ONLY_HERE[name]
    tables = None
    if value is None:
        query = "SELECT greatest(x, x)::DOUBLE AS v FROM (SELECT unnest(l) AS x FROM t) u"
        tables = {"t": columns}
    else:
        t = ibis.table(columns, name="t")
        query = t.select(v=value(t).cast("float64"))
    report = sv.verify(query, tables=tables, on_inferred="ignore")
    assert report.internal_plan is not None
    assert _casts(json.loads(written_plan(report.internal_plan))) == 1


def test_a_plan_without_a_float_leaves_the_cast_out():
    """Its text, and so its digest, is as before."""
    double = {"d": _type("fp64")}
    both = {"scalarFunction": _call([_field(0), _field(0)])}
    texts = [
        _written(_plan(_project(_read(double), 1, e), ["v"], "greatest_skip_null"))
        for e in (both, _cast(both))
    ]
    assert texts[0] is not None and texts[0] == texts[1]

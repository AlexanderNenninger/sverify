"""`greatest` and `least` by their NULL rule (#5905, ruling 568).

Substrait's `greatest` is NULL where any argument is, and its `greatest_skip_null` only where
all are. SQL's and Ibis's skip NULLs, so sverify writes the second name in a plan it exports and
in one a front end gives the checker. The plain name without a signature says neither, and the
checker takes it only in a plan that it wrote."""

from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path
from typing import Any, cast

import ibis
import ibis.expr.types as ir
import pyarrow as pa
import pytest
import substrait_extensions
import yaml

import sverify as sv
from sverify._plan_read import function_names, objects
from sverify.engine import checker_path, written_plan
from sverify.incremental import plan_digest
from sverify.substrait_export import read

T = pa.schema(
    [
        ("a", pa.int64()),
        ("b", pa.int64()),
        ("s", pa.int16()),
        ("x", pa.float64()),
        ("y", pa.float64()),
        ("d", pa.date32()),
        ("m", pa.decimal128(10, 2)),
        ("w", pa.string()),
    ]
)
t = ibis.table(ibis.Schema.from_pyarrow(T), name="t")
IBIS = {
    "greatest": t.select(q=ibis.greatest(t.a, t.b)),
    "least-doubles": t.select(q=cast(ir.FloatingValue, ibis.least(t.x, t.y)) + 1),
    "three": t.select(q=ibis.greatest(t.a, t.b, 0)),
    "clip": t.select(q=t.a.clip(0, 10)),
    "add-months": t.select(q=t.d + ibis.interval(months=1)),
    "make-date": t.select(q=ibis.date(t.a, t.b, 1)),
}
SQL = {
    "greatest": "greatest(a, b)",
    "least-doubles": "least(x, y) + 1",
    "decimals": "greatest(m, 1.50)",
    "strings": "least(w, 'x')",
    "dates": "greatest(d, DATE '2024-01-01')",
    "mixed-widths": "greatest(a, s)",
    "add-months": "d + INTERVAL 1 MONTH",
}
QUERIES: dict[str, Any] = {
    **{f"ibis-{k}": q for k, q in IBIS.items()},
    **{f"sql-{k}": f"SELECT {q} AS q FROM t" for k, q in SQL.items()},
}


def verified(name: str) -> sv.Report:
    q = QUERIES[name]
    tables = {"t": T} if isinstance(q, str) else None
    return sv.verify(q, tables=tables, on_inferred="ignore", counterexamples=0)


def internal(name: str) -> str:
    plan = verified(name).internal_plan
    assert plan is not None
    return plan


def plain(plan: Any) -> set[str]:
    """The names of the plan's functions that are a plain `greatest` or `least`."""
    return {n for n in function_names(plan).values() if n.split(":")[0] in ("greatest", "least")}


@pytest.mark.parametrize("name", QUERIES)
def test_no_producer_writes_the_plain_name(name: str) -> None:
    assert not plain(json.loads(internal(name)))


#: `plan_digest` of the written plans, as sverify 0.12.1 computed them.
OLD_DIGESTS: dict[str, str] = {
    "ibis-greatest": "67f0c6ccd8583f794ff60c121fc808b1c2cd450fef719917088ae4c02636d10f",
    "ibis-least-doubles": "ffc24dc13c7320805093c29fe917a2a4e65d755b0795d545bb1c2d73b9e2ede5",
    "ibis-three": "9055d7d36fc95cabb5e512db0ab5165b9984999bf8a17756b4412f32b436ee13",
    "ibis-clip": "3b3621b311aab1c15031aa798f896a6ec8ea27d9ffadd98e7f8e0e5f0fbc2dde",
    "ibis-add-months": "3153523357757eedde4edf6cf1f33580e2b93423d8f68a981dfa8cdb39959d8d",
    "ibis-make-date": "b1affe9db42ab29ca8ec6e6fce2f5fa5aef6e7e1f29057b472004fe72f79c77d",
    "sql-greatest": "67f0c6ccd8583f794ff60c121fc808b1c2cd450fef719917088ae4c02636d10f",
    "sql-least-doubles": "ffc24dc13c7320805093c29fe917a2a4e65d755b0795d545bb1c2d73b9e2ede5",
    "sql-decimals": "3d08d51741197897cc1a4114d2a82b62a579a917f4a19a946a44f02af8025254",
    "sql-strings": "f1b1b0a0e137c86eae254211ba947873df7e791d7bb4b349fdbbcb36a024e2c0",
    "sql-dates": "6896ca277fbda8d733aa2b31b316b6fa8228f40b3e905bceeb030a744833acc9",
    "sql-mixed-widths": "453c3058055abdc0d8ecf518ec8c0a07e1bb13d32079ec8f8c5125eb67606f10",
    "sql-add-months": "d7477d0b617248ed977ea0714a45af90d8a1db56f90729db53b3fa54a7123812",
}


@pytest.mark.parametrize("name", QUERIES)
def test_the_written_plan_is_the_one_a_table_was_stored_with(name: str) -> None:
    """The names that the front ends write changed, and the checker's own plan didn't."""
    assert plan_digest(written_plan(internal(name))) == OLD_DIGESTS[name]


# -- the export ----------------------------------------------------------------


def null_rules() -> dict[str, str]:
    """`"any"` or `"all"` per function of the comparison YAML: the arguments that have to be
    NULL for a NULL, by the description's own words."""
    [root] = substrait_extensions.__path__
    [path] = Path(root).rglob("functions_comparison.yaml")
    out = {}
    for f in yaml.safe_load(path.read_text(encoding="utf-8"))["scalar_functions"]:
        text = " ".join(f.get("description", "").split())
        if "return null if any argument evaluates to null" in text:
            out[f["name"]] = "any"
        elif "return null only if all arguments evaluate to null" in text:
            out[f["name"]] = "all"
    return out


def by_the_yaml(e: Any, row: list[Any], names: dict[int, str], rules: dict[str, str]) -> Any:
    """An exported expression's value on `row`, `greatest` and `least` by the YAML's text."""
    if "literal" in e:
        [value] = [v for k, v in e["literal"].items() if k in ("i16", "i64")]
        return int(value)
    if "selection" in e:
        return row[e["selection"]["directReference"]["structField"].get("field", 0)]
    if "cast" in e:
        return by_the_yaml(e["cast"]["input"], row, names, rules)
    f = e["scalarFunction"]
    name = names[f["functionReference"]].split(":")[0]
    args = [by_the_yaml(a["value"], row, names, rules) for a in f["arguments"]]
    some = [a for a in args if a is not None]
    if not some or (rules[name] == "any" and len(some) < len(args)):
        return None
    return (max if name.startswith("greatest") else min)(some)


@pytest.mark.parametrize(
    "sql",
    [
        "greatest(a, b)",
        "least(a, b)",
        "least(a, b, 3)",
        "greatest(a, s)",
        "greatest(least(a, b), 0)",
    ],
)
def test_an_export_gives_a_consumer_of_the_yamls_the_same_rows(sql: str) -> None:
    schema = pa.schema([T.field("a"), T.field("b"), T.field("s")])
    rows = [[1, 2, 3], [None, 2, 3], [1, None, None], [None, None, 4], [None, None, None]]
    report = sv.verify(f"SELECT {sql} AS q FROM t", tables={"t": schema}, on_inferred="ignore")
    con = sv.connect()
    con.put("t", pa.Table.from_pylist([dict(zip("abs", r, strict=True)) for r in rows], schema))
    plan = read(report.to_substrait()).plan
    project = plan["relations"][0]["root"]["input"]["project"]
    columns = project["input"]["read"]["baseSchema"]["names"]
    [e] = project["expressions"]
    names, rules = function_names(plan), null_rules()
    assert {rules[n.split(":")[0]] for n in names.values()} == {"all"}
    got = [by_the_yaml(e, [dict(zip("abs", r, strict=True))[c] for c in columns], names, rules)
           for r in rows]  # fmt: skip
    assert sorted(got, key=repr) == sorted(report.run(con).column("q").to_pylist(), key=repr)


def test_an_export_reads_back_with_its_proof() -> None:
    report = sv.verify("SELECT greatest(a, 0) AS q FROM t", tables={"t": T}, ensures=["q >= 0"])
    assert report.verdict is sv.Verdict.PROVED
    back = sv.Report.from_substrait(report.to_substrait())
    assert back.verdict is sv.Verdict.PROVED


def test_an_older_export_with_the_other_meaning_is_refused() -> None:
    """0.12 exported `greatest(a, 0)` as `greatest:any`, which is NULL where `a` is: a proof
    of `q >= 0` that isn't of the query. Another producer's plan is read as Substrait says."""
    report = sv.verify("SELECT greatest(a, 0) AS q FROM t", tables={"t": T}, ensures=["q >= 0"])
    old = report.to_substrait().replace("greatest_skip_null:any", "greatest:any")
    with pytest.raises(ValueError, match="skips NULLs: verify the query and export it again"):
        read(old)
    other = json.loads(old)
    [manifest] = [o["manifest"] for o in objects(other) if "manifest" in o]
    del manifest["sverify"]
    assert plain(read(other).plan) == {"greatest:any"}


# -- the checker's commands ----------------------------------------------------

#: The anchors at which the checker declares them (`Functions.lean`).
OWN = {"greatest": 124, "least": 125}


def plan_calling(name: str, anchor: int) -> dict[str, Any]:
    """The plan `SELECT greatest(a, b) FROM t`, by the front end, with the name as given."""
    plan = json.loads(internal("ibis-greatest"))
    [f] = [e["extensionFunction"] for e in plan["extensions"]
           if "greatest" in e["extensionFunction"]["name"]]  # fmt: skip
    old = f.get("functionAnchor", 0)
    f.update(name=name, functionAnchor=anchor)
    for o in objects(plan):
        if o.get("functionReference") == old and "arguments" in o:
            o["functionReference"] = anchor
    return plan


def commands() -> dict[str, tuple[str, str]]:
    """The checker's commands that read a plan, each with its argument and the form it takes."""
    page = subprocess.run(
        [str(checker_path()), "--help"], capture_output=True, text=True, check=True
    ).stdout
    form = re.compile(
        r"^  (--[\w-]+)? *(<[\w.]+>).*\[(a front end's|a written|either form of a) plan\]$"
    )
    return {m[1] or "": (m[2], m[3]) for line in page.splitlines() if (m := form.match(line))}


def answers(flag: str, arg: str, plan: dict[str, Any], tmp: Path) -> str:
    """What the command says of a plan's `greatest`: its stderr."""
    request = {
        "--contract": {"transform": plan, "ensures": [], "requires": []},
        "--confirm": {"transform": plan, "ensures": [], "requires": [],
                      "proposal": {"kind": "rewrite", "script": []}},
        "--write-engine": {"engine": "duckdb", "plan": plan},
        "--shard": {"plan": plan, "sharded": ["t"], "keys": {}, "unique": {}},
    }.get(flag, plan)  # fmt: skip
    assert (arg == "<plan.json>") == (request is plan), f"{flag}: how is its request built?"
    path = tmp / "in.json"
    path.write_text(json.dumps(request), encoding="utf-8")
    args = [str(checker_path()), *([flag] if flag else []), str(path)]
    done = subprocess.run(args, capture_output=True, text=True, check=False, timeout=60)
    return done.stdout + done.stderr


def test_each_command_reads_the_plain_name_as_the_form_it_takes(tmp_path: Path) -> None:
    """Every command of the help page is asked, so a new one can't leave the form out: a front
    end's plan with the plain name is refused, the written form's is read, and a command that
    takes either knows the written form by the anchor."""
    found = commands()
    assert {"", "--contract", "--write", "--write-engine", "--shard", "--reads"} <= set(found)
    refusal = "without a signature doesn't say what a NULL argument gives"
    for flag, (arg, form) in found.items():
        said = {
            who: refusal in answers(flag, arg, plan_calling("greatest", anchor), tmp_path)
            for who, anchor in (("other", 1), ("checker", OWN["greatest"]))
        }
        assert (
            said
            == {
                "a front end's": {"other": True, "checker": True},
                "a written": {"other": False, "checker": False},
                "either form of a": {"other": True, "checker": False},
            }[form]
        ), flag or "the default check"
        for name in ("greatest_skip_null", "greatest:any"):
            assert refusal not in answers(flag, arg, plan_calling(name, 1), tmp_path), (flag, name)

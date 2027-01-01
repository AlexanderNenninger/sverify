"""The functions of an engine's own that its manifest states (#6904, ruling 682): a process of the
checker reads them as black boxes beside its own. What it proves of a plan that calls one holds for
every function that fits the row, and it computes none. The engines and functions are invented."""

from __future__ import annotations

import json
import subprocess
from typing import Any

import pytest

from sverify import black_box
from sverify._checker import decode_double
from sverify.engine import checker_path
from test_manifest import printed, sealed

I64 = {"i64": {"nullability": "NULLABILITY_NULLABLE"}}
STRING = {"string": {"nullability": "NULLABILITY_NULLABLE"}}
READ = {
    "read": {
        "baseSchema": {
            "names": ["id", "s"],
            "struct": {"types": [I64, STRING], "nullability": "NULLABILITY_REQUIRED"},
        },
        "namedTable": {"names": ["t"]},
    }
}

Answer = tuple[int, str, str]


def scalar(name: str, **changed: object) -> dict[str, object]:
    return {
        "name": name,
        "sql": "",
        "args": ["str"],
        "result": "str",
        "strict": True,
        "raises": "never",
        "laws": [],
        "sample": "a",
        "evidence": {"tested": {"ids": ["a-fact"], "issue": None}},
    } | changed


def aggregate(name: str, **changed: object) -> dict[str, object]:
    return {
        "name": name,
        "sql": "",
        "arg": "any",
        "result": "int",
        "raises": "never",
        "empty": 0,
        "laws": [["at_least", 0]],
        "sample": 1,
        "evidence": {"probed": {"ids": ["a-fact"], "issue": None}},
    } | changed


def manifest(
    name: str, *scalars: dict[str, object], aggregates: tuple[dict[str, object], ...] = ()
) -> str:
    """Polars's manifest as one for the engine `name`, with functions of its own."""
    m = json.loads(json.dumps(printed("polars")))
    m["header"]["engine"] = name
    if "lift" in m:
        m["lift"]["ownVerdict"] = False
    m["black_boxes"] = {"scalars": list(scalars), "aggregates": list(aggregates)}
    return sealed(m)


def serve(manifests: list[str], *requests: tuple[str, object]) -> tuple[list[Any], list[Answer]]:
    """What one process says of the manifests, and its answer to each request after them."""
    asked = [("--load-manifests", json.dumps(manifests))]
    asked += [(flag, x if isinstance(x, str) else json.dumps(x)) for flag, x in requests]
    sent = b"".join(f"{f} {len(x.encode())}\n".encode() + x.encode() for f, x in asked)
    done = subprocess.run(
        [str(checker_path()), "--serve"], input=sent, capture_output=True, timeout=60, check=True
    )
    answers, rest = [], done.stdout
    while rest:
        header, rest = rest.split(b"\n", 1)
        code, m, k = map(int, header.split())
        answers.append((code, rest[:m].decode(), rest[m : m + k].decode()))
        rest = rest[m + k :]
    assert len(answers) == len(asked)
    assert answers[0][0] == 0, answers[0][2]
    return json.loads(answers[0][1])["manifests"], answers[1:]


def field(i: int) -> dict[str, Any]:
    return {"selection": {"directReference": {"structField": {"field": i}}, "rootReference": {}}}


def plan(
    *columns: tuple[str, int], out: list[int], names: list[str], read: dict[str, Any] = READ
) -> dict[str, Any]:
    """`read`'s columns `id` and `s`, and a call of each function on a column; `out` of these."""
    functions = sorted({f for f, _ in columns})
    call = lambda f, i: {  # noqa: E731
        "scalarFunction": {
            "functionReference": functions.index(f) + 1,
            "arguments": [{"value": field(i)}],
        }
    }
    project = {
        "common": {"emit": {"outputMapping": out}},
        "input": read,
        "expressions": [call(f, i) for f, i in columns],
    }
    own = [f for f in functions if f != "is_null" and f != "is_not_null"]
    return {
        "extensionUrns": [{"extensionUrnAnchor": 1, "urn": black_box.URN}] if own else [],
        "extensions": [
            {
                "extensionFunction": {
                    "functionAnchor": n + 1,
                    "name": f,
                    **({"extensionUrnReference": 1} if f in own else {}),
                }
            }
            for n, f in enumerate(functions)
        ],
        "relations": [{"root": {"input": {"project": project}, "names": names}}],
    }


def contract(transform: dict[str, Any], **more: object) -> dict[str, object]:
    """A `--contract` request: is the output's column `b` not NULL, given `id` and `s` are not?"""
    given = plan(("is_not_null", 0), ("is_not_null", 1), out=[2, 3], names=["c", "d"])
    # A postcondition selects from the transformation: its plan, and one project above it.
    wanted = json.loads(json.dumps(transform))
    anchor = len(wanted["extensions"]) + 1
    wanted["extensions"].append(
        {"extensionFunction": {"functionAnchor": anchor, "name": "is_not_null"}}
    )
    root = wanted["relations"][0]["root"]
    not_null = {"functionReference": anchor, "arguments": [{"value": field(1)}]}
    root["input"] = {
        "project": {
            "common": {"emit": {"outputMapping": [2]}},
            "input": root["input"],
            "expressions": [{"scalarFunction": not_null}],
        }
    }
    root["names"] = ["c"]
    return {
        "requires": [given],
        "ensures": [wanted],
        "transform": transform,
        "keys": {},
        "ensures_keys": [],
        "references": {},
        "max_rows": {},
        "rows_per": {},
        "observation": {
            "coarsens": ["rows", "floats"],
            "floats_plan": True,
            "approx": [],
            "sql": False,
        },
    } | more


def calling(name: str, read: dict[str, Any] = READ) -> dict[str, Any]:
    return plan((name, 1), out=[0, 2], names=["id", "b"], read=read)


def test_a_law_of_a_loaded_function_is_proved() -> None:
    never_null = scalar("mydb_code", laws=[["non_null"]])
    loaded, [with_law, without] = serve(
        [manifest("mydb", never_null, scalar("mydb_trim"))],
        ("--contract", contract(calling("mydb_code"))),
        ("--contract", contract(calling("mydb_trim"))),
    )
    assert "seal" in loaded[0], loaded
    assert with_law[0] == 0, with_law
    assert json.loads(with_law[1])["black_boxes"] == [{"name": "mydb_code", "laws": [["non_null"]]}]
    assert without[0] == 4, without


@pytest.mark.parametrize("mode", ["-", "--rows", "--eval-choices", "--outcomes", "--raises"])
def test_no_mode_gives_a_value_of_a_loaded_function(mode: str) -> None:
    """Over a row of values, so that there is a call to compute (ruling 682 B8)."""
    row = {"fields": [{"literal": {"i64": 1}}, {"literal": {"string": "a"}}]}
    values = {"baseSchema": READ["read"]["baseSchema"], "virtualTable": {"expressions": [row]}}
    _, [own, loaded] = serve(
        [manifest("mydb", scalar("mydb_code"))],
        (mode, calling("base64", {"read": values})),
        (mode, calling("mydb_code", {"read": values})),
    )
    assert own[0] == 0, own
    assert loaded[0] != 0 and "mydb_code is a black box Lean does not evaluate" in loaded[2], loaded


def test_a_bound_on_a_double_is_the_number_it_looks_like() -> None:
    """A similarity from 0 to 1. As a double's code, 1 would be next to 0."""
    bounds = [["non_null"], ["at_least", 0], ["at_most", 1]]
    row = scalar("mydb_like", result="double", sample="1/2", laws=bounds)
    loaded, [table] = serve([manifest("mydb", row)], ("--black-boxes", ""))
    assert "seal" in loaded[0], loaded
    [laws] = [r["laws"] for r in json.loads(table[1]) if r["name"] == "mydb_like"]
    assert laws[:2] == bounds[:2] and decode_double(laws[2][1]) == 1.0, laws


@pytest.mark.parametrize(("profile", "code"), [("mydb", 0), ("duckdb", 1), ("other", 1)])
def test_no_other_engine_has_the_function(profile: str, code: int) -> None:
    row = scalar("mydb_code", laws=[["non_null"]])
    _, [answer] = serve(
        [manifest("mydb", row), manifest("other", scalar("other_f"))],
        ("--contract", contract(calling("mydb_code"), profile=profile)),
    )
    assert answer[0] == code, answer
    if code:
        assert f"mydb_code is mydb's own function, and {profile} has none" in answer[2]


def test_the_table_names_the_engine_of_each_loaded_function() -> None:
    texts = [manifest("mydb", scalar("mydb_f"), aggregates=(aggregate("mydb_hll"),))]
    _, [table] = serve(texts, ("--black-boxes", ""))
    rows = {r["name"]: r for r in json.loads(table[1])}
    assert {n: r["engine"] for n, r in rows.items() if "engine" in r} == {
        "mydb_f": "mydb",
        "mydb_hll": "mydb",
    }
    assert rows["mydb_hll"]["laws"] == [["at_least", 0]]
    assert rows.keys() > black_box.NAMES


def test_a_plan_that_calls_no_loaded_function_is_answered_as_without_one() -> None:
    """Down to the anchors of the written plan, which count the catalogue's rows (682 A5, A9)."""
    asked = [
        ("--contract", contract(calling("base64"))),
        ("--write", calling("base64")),
        ("--contract", contract(calling("base64"), profile="duckdb")),
    ]
    bare = [manifest("mydb")]
    rows = [manifest("mydb", scalar("mydb_f"), aggregates=(aggregate("mydb_hll"),))]
    _, without = serve(bare, *asked)
    _, with_rows = serve(rows, *asked)
    assert [a[0] for a in without] == [0, 0, 0], without
    assert with_rows == without


@pytest.mark.parametrize("swapped", [False, True])
def test_two_engines_that_state_one_function_are_both_refused(swapped: bool) -> None:
    """`my` and `my_db` may each name a function `my_db_f`. The order of the files doesn't count,
    and a third engine keeps its own."""
    texts = [manifest("my", scalar("my_db_f")), manifest("my_db", scalar("my_db_f"))]
    texts = [*(reversed(texts) if swapped else texts), manifest("other", scalar("other_f"))]
    loaded, [table] = serve(texts, ("--black-boxes", ""))
    assert [a.get("refused") for a in loaded] == [
        "black_boxes: my_db_f: stated by the manifests of my and my_db",
        "black_boxes: my_db_f: stated by the manifests of my and my_db",
        None,
    ]
    assert [r["name"] for r in json.loads(table[1]) if "engine" in r] == ["other_f"]


@pytest.mark.parametrize(
    ("row", "why"),
    [
        (scalar("soundex"), "soundex: name: a function of mydb's own is named mydb_"),
        (scalar("mydb_f", args=["str"] * 3), "mydb_f: args: 3 of them"),
        (scalar("mydb_f", sql="F({0}, {1})"), "mydb_f: sql: has {1}"),
        (scalar("mydb_f", result="varchar"), "mydb_f: result: varchar: a type"),
        (scalar("mydb_f", laws=[["unique"]]), 'mydb_f: laws: ["unique"]: a law'),
        (scalar("mydb_f", sample=None, laws=[["non_null"]]), "mydb_f: sample: null"),
        (scalar("mydb_f", result="double", sample=0.5), "mydb_f: sample: 0.5"),
        (scalar("mydb_f", evidence="none"), "mydb_f: evidence: names nothing"),
        (scalar("mydb_f", volatile=True), "volatile"),
    ],
)
def test_a_row_the_checker_cannot_use_is_refused_by_name(row: dict[str, object], why: str) -> None:
    """Its engine alone: another's functions stay."""
    loaded, _ = serve([manifest("mydb", row), manifest("other", scalar("other_f"))])
    assert why in loaded[0]["refused"]
    assert "seal" in loaded[1]

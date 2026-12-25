"""`Profile.substrait` (#444, step 2): its table, the published diff with the
reference, and checking under it (`verify(semantics="substrait")`)."""

from __future__ import annotations

import json
import subprocess

import ibis
import pyarrow as pa
import pytest
from ibis import _

import sverify as sv
from _repo import needs_repo
from sverify.engine import Connection, checker_path
from sverify_dev import generated, profile_diff


def _checker(*args: str, stdin: str | None = None) -> dict | list:
    out = subprocess.run(
        [str(checker_path()), *args], input=stdin, capture_output=True, text=True, check=True
    )
    return json.loads(out.stdout)


@needs_repo
def test_diff_is_published() -> None:
    """`docs/core-semantics.md` shows the diff the tables give; after a change
    to either table, `python -m sverify_dev.profile_diff --write` updates it."""
    assert not generated.ENTRIES["profile-diff"].stale()


def test_diff_names_the_differences() -> None:
    """One zero, one NaN, `nan_creation` and the open defaults differ; where
    the YAML lists values with no default, Substrait allows them all."""
    rows = {(r["group"], r["option"]): r for r in profile_diff.rows()}
    assert rows[(None, "zero_sign")]["substrait"]["default"] == ["IEEE"]
    assert rows[(None, "zero_sign")]["reference"]["default"] == ["ONE_ZERO"]
    assert rows[(None, "nan_kind")]["substrait"]["default"] == ["IEEE"]
    assert set(rows[(None, "nan_creation")]["substrait"]["default"]) == {"NAN", "ERROR"}
    assert set(rows[(None, "overflow")]["substrait"]["default"]) == {"ERROR", "SILENT", "SATURATE"}
    assert set(rows[(None, "null_order")]["substrait"]["default"]) == {
        "NULLS_FIRST",
        "NULLS_LAST",
    }
    # Where they agree there is no row.
    assert (None, "string_positions") not in rows
    assert (None, "empty_group_aggregates") not in rows


def test_tables_have_substrait() -> None:
    """`--options` has Substrait's choices at every option, as a profile with
    no engine, and its observation rows."""
    tables = _checker("--options")
    assert isinstance(tables, dict)
    options = {o["id"] for o in tables["options"]}
    assert {r["option"] for r in tables["choices"]["substrait"]} == options
    assert tables["profiles"]["substrait"] == {"engine": None, "yaml": "0.106.0"}
    obs = {r["option"]: r["row"] for r in tables["observations"]["substrait"]}
    assert obs["zero_sign"]["class"] == "refines_up_to"


@pytest.mark.parametrize(
    ("row", "ok"),
    [
        ({"group": "int.arith", "option": "overflow"}, False),
        ({"group": "fp.arith", "option": "zero_sign"}, False),
        ({"group": "str.sub", "option": "string_positions"}, True),
        ({"group": "rel.sort", "option": "null_order", "preferences": ["NULLS_FIRST"]}, True),
        ({"group": "rel.sort", "option": "null_order"}, False),
    ],
)
def test_transfer_from_reference(row: dict, ok: bool) -> None:
    """`--transfer` from the reference to Substrait: a proof carries over
    where Substrait allows nothing more."""
    out = _checker(
        "--transfer", stdin=json.dumps({"from": "reference", "to": "substrait", "depends": [row]})
    )
    assert isinstance(out, dict)
    assert out["ok"] is ok, out


@pytest.fixture(scope="module")
def con() -> Connection:
    c = sv.connect()
    c.put("t", pa.table({"k": [1, 2, 3], "s": ["a", "bb", "ccc"], "i": [4, -5, 6]}))
    return c


def test_verify_carries_over(con: Connection) -> None:
    """A string's length meets no option where Substrait allows more: proved
    under Substrait as under the reference. (A comparison meets the NaN
    options whatever its type, `Rel.reads`, so it would not carry over.)"""
    t = con.table("t")
    report = sv.verify(
        t.select("k", n=t.s.length()),
        requires={"t": [_.s.notnull()]},
        ensures=[_.n >= 0],
        semantics="substrait",
    )
    assert report.semantics == "substrait"
    assert report._transfer == []
    assert report.verdict == sv.Verdict.PROVED, report


def test_verify_fails_where_substrait_is_looser(con: Connection) -> None:
    """Integer `+` leaves `overflow` open in Substrait, where the reference
    raises: the reference's proof does not carry over, and the report says
    which option."""
    t = con.table("t")
    expr = t.select(n=t.k + t.i)
    under_ref = sv.verify(
        expr, requires={"t": [_.k.between(0, 10), _.i.between(-10, 10)]}, ensures=[_.n >= -10]
    )
    assert under_ref.verdict == sv.Verdict.PROVED
    report = sv.verify(
        expr,
        requires={"t": [_.k.between(0, 10), _.i.between(-10, 10)]},
        ensures=[_.n >= -10],
        semantics="substrait",
    )
    assert report.verdict == sv.Verdict.UNPROVED
    assert any(f["option"] == "overflow" for f in report._transfer or ())
    assert 'not proved under semantics="substrait": int.arith\'s overflow' in report.details()


def test_sql_is_refused() -> None:
    """SQL is DuckDB's, so it is not checked under Substrait."""
    with pytest.raises(ValueError, match="checks Ibis transformations"):
        sv.verify(
            "SELECT k FROM t", tables={"t": ibis.schema({"k": "int64"})}, semantics="substrait"
        )


_S = ibis.table({"s": "string"}, name="t")
_ASCII_S = ~ibis._.s.re_search(r"[^\x00-\x7f]")


@pytest.mark.parametrize("declared", [False, True])
@pytest.mark.parametrize(
    ("expr", "options"),
    [
        (_S.s.upper(), ["char_set", "case_mapping"]),
        (_S.s.lower(), ["char_set", "case_mapping"]),
        (_S.s.reverse(), ["non_ascii_text"]),
        (_S.s.ascii_str(), ["non_ascii_text"]),
        (_S.s.levenshtein("x"), ["non_ascii_text"]),
        (_S.s.ilike("a%"), ["non_ascii_text"]),
        (_S.s.re_extract("a", 0), ["non_ascii_text"]),
        (_S.s.re_replace("a", "b"), ["non_ascii_text"]),
        (_S.s.length(), []),
    ],
)
def test_the_transfer_reads_text_options_by_group(expr, options, declared):
    """D43, D51: a profile transfer reads options by group, and is static: under
    `semantics="substrait"` the functions that can report `nonAscii` are
    unproved on `non_ascii_text`, and `UPPER` and `LOWER` (`caseDiffers`) on
    `case_mapping` (`COMPUTE` is allowed), whether or not the column is declared
    ASCII; `length` carries no such option."""
    report = sv.verify(
        _S.select(x=expr),
        requires={"t": [_ASCII_S]} if declared else None,
        semantics="substrait",
        on_inferred="off",
    )
    assert [r["option"] for r in report._transfer or []] == options
    assert (report.verdict == sv.Verdict.PROVED) == (not options)


@pytest.mark.parametrize("declared", [False, True])
def test_the_transfer_reads_non_ascii_text_for_regexp_match(declared):
    """`regexp_match` has a constructor (`regexMatch`), so its group's option is
    read by a profile transfer like the other regular-expression functions'
    (D43). Ibis writes the search as a comparison with it, so the
    comparison's own options are read as well."""
    report = sv.verify(
        _S.select(x=_S.s.re_search(r"\d")),
        requires={"t": [_ASCII_S]} if declared else None,
        semantics="substrait",
        on_inferred="off",
    )
    assert "non_ascii_text" in [r["option"] for r in report._transfer or []]
    assert report.verdict == sv.Verdict.UNPROVED

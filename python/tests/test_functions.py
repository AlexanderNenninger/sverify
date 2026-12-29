"""The function table (`sverify._functions`, #544) against Lean's and itself."""

import json
import re
import subprocess
from pathlib import Path

import ibis.expr.operations as ops
import pytest
import sqlglot.expressions as sge

from _repo import needs_repo
from sverify import _functions as fns
from sverify import _lean_tables, _support
from sverify._engines import DIALECTS as SQL_DIALECTS
from sverify.engine import checker_path
from sverify.sql_lift import surface as lift_surface
from sverify_duckdb.sql import DUCKDB_SQL


def _facts():
    """`sverify_dev.facts`, which needs jsonschema: the repository's tests
    import it where they use it (the wheel's tests skip those)."""
    from sverify_dev import facts

    return facts


ROOT = Path(__file__).resolve().parents[2]


def test_the_snapshot_is_the_checkers() -> None:
    """The snapshot (`sverify._lean_tables`) holds what the checker exports. After a
    change to one of Lean's tables, rewrite it: `python -m sverify_dev.lean_tables --write`."""
    for flag in _lean_tables.EXPORTS:
        out = subprocess.run(
            [str(checker_path()), f"--{flag}"], capture_output=True, text=True, check=True
        )
        assert _lean_tables.export(flag) == json.loads(out.stdout), f"--{flag}"


def lean_rows() -> list[dict]:
    """Lean's function tables (`core/Sverify/Core/Functions.lean`), as
    `substrait-check --functions` prints them: a row per constructor."""
    return _lean_tables.export("functions")


def lean_options() -> dict:
    """Lean's options table, the groups' options and the reference's choices
    (`core/Sverify/Core/Options.lean`), as `substrait-check --options` prints them."""
    return _lean_tables.export("options")


def test_tools_and_observations() -> None:
    """The tool table (D9) has one row per option, a raise with its
    precondition; the reference refines itself exactly at every option (D15)."""
    tables = lean_options()
    options = [o["id"] for o in tables["options"]]
    tools = tables["tools"]
    assert [t["option"] for t in tools] == options
    assert all((t["tool"] == "raise") == bool(t["precondition"]) for t in tools)
    assert {t["tool"] for t in tools} == {"raise", "choose", "leave_open"}
    ref = tables["observations"]["reference"]
    assert [r["option"] for r in ref] == options
    assert all(r["row"]["class"] == "refines" and r["row"]["shim"] is None for r in ref)


@needs_repo
def test_checklist_options_are_lean() -> None:
    """The checklist's option items (`engines/areas.json`) are Lean's
    options, but `fp32` (an item before #417 gives it options) and
    `distribution` (a function's parameter every profile reads)."""
    areas = json.loads((ROOT / "engines" / "areas.json").read_text())["areas"]
    items = {i["id"] for a in areas for i in a["items"] if i["kind"] == "option"}
    lean = {o["id"] for o in lean_options()["options"]}
    assert items - {"fp32"} == lean - {"distribution"}


@needs_repo
@pytest.mark.parametrize("engine", ["duckdb", "polars", "spark"])
def test_engine_tables(engine: str) -> None:
    """An engine's table (#444 step 3a) chooses at every option, cites facts that
    exist, each checked at a version its profile was probed at (Lean's `Evidence`),
    and its shim counts are its rows with a shim."""
    tables = lean_options()
    options = {o["id"] for o in tables["options"]}
    assert {r["option"] for r in tables["choices"][engine]} == options
    versions = tables["profiles"][engine]["versions"]
    assert versions[0] == tables["versions"][engine]
    rows = tables["observations"][engine]
    for r in rows:
        for fact in (r["row"]["evidence"] or {}).get("tested", []):
            if "::" in fact:  # a test, which `test_realizability` checks
                continue
            doc = _facts().facts_dir(engine) / f"{fact}.json"
            assert doc.exists(), fact
            assert json.loads(doc.read_text())["engine_version"].removeprefix("py-") in versions
    for t in tables["tools"]:
        shims = sum(1 for r in rows if r["option"] == t["option"] and r["row"]["shim"])
        assert t["shims"][engine] == shims, t["option"]


@pytest.mark.parametrize("engine", ["duckdb", "polars", "spark"])
def test_chosen_behaviours_are_tagged(engine: str) -> None:
    """Each behaviour a tier-1 table chooses (`oneOf`, `asked`) is the YAML's, an extra
    tagged with its fact, or one the reference chooses at that option (D3, #3569). The
    `loose` rows, uncharacterized, choose nothing."""
    tables = lean_options()
    tagged = {o["id"]: {*o["yaml"], *(b for b, _ in o["extra"])} for o in tables["options"]}
    reference: dict[str, set[str]] = {}
    for r in tables["choices"]["reference"]:
        reference.setdefault(r["option"], set()).update(r["choice"].get("behaviours", []))
    untagged = sorted(
        (r["group"], r["option"], b)
        for r in tables["choices"][engine]
        if r["choice"]["kind"] in ("oneOf", "asked")
        for b in r["choice"]["behaviours"]
        if b not in tagged[r["option"]] | reference.get(r["option"], set())
    )
    assert not untagged


@needs_repo
def test_lean_facts_exist() -> None:
    """Every fact Lean's options table cites is an engine fact (`engines/<engine>/facts/`)."""
    facts = {fact for o in lean_options()["options"] for _, fact in o["extra"]}
    assert facts
    for fact in facts:
        engine = fact.split("-")[0]
        assert (_facts().facts_dir(engine) / f"{fact}.json").exists(), fact


def test_rows_complete() -> None:
    """Every string function Lean writes has a row, and so does every function
    Lean models in the table's groups alone (`power` is also `int.arith`). Each
    row's area and group are its Lean row's (`Fn.area`, `Fn.group`)."""
    groups: dict[str, set[str]] = {}
    for r in lean_rows():
        groups.setdefault(r["name"], set()).add(r["group"])
    table = {f.group for f in fns.FUNCTIONS}
    lean = {name for name, gs in groups.items() if gs <= table}
    lean |= {r["name"] for r in lean_rows() if r["area"] == "strings"}
    assert {f.name for f in fns.FUNCTIONS} == lean


def test_rows_unique() -> None:
    names = [n for f in fns.FUNCTIONS for n in (f.name, *f.aliases)]
    assert len(names) == len(set(names))


@needs_repo
def test_the_options_table_names_leans_options() -> None:
    """The Options table of `docs/portable-semantics.md` has a row for each of
    Lean's options and none other. Its cells are prose, so it is written by hand
    (#3381): an option split by scope has a row per scope."""
    doc = (ROOT / "docs" / "portable-semantics.md").read_text(encoding="utf-8")
    table = doc.split("\n## Options\n", 1)[1].split("\n## ", 1)[0]
    rows = set(re.findall(r"^\| `([a-z0-9_]+)`", table, re.M))
    assert rows == {o["id"] for o in lean_options()["options"]}


@needs_repo
def test_the_rejection_set_names_leans_issues() -> None:
    """The Kind column of `docs/rejections.md` names each of Lean's issues once,
    as a report names it (`Issue.name`, from `--issues`). Two constructors share
    the name "overflow", so it names that twice. The other columns are prose,
    written by hand (#3381)."""
    doc = (ROOT / "docs" / "rejections.md").read_text(encoding="utf-8")
    table = doc.split("\n## Where the portable semantics raises\n\n", 1)[1].split("\n\n", 1)[0]
    kinds = re.findall(r"^\| `([^`]+)` \|", table, re.M)
    assert sorted(kinds) == sorted(i["name"] for i in _lean_tables.export("issues"))


@needs_repo
def test_core_semantics_groups_are_lean() -> None:
    """`docs/core-semantics.md`'s table of function groups is `Functions.groups`,
    row for row: each group of a function area has a row, and its Options column
    names exactly the group's options (#2438: `cast.num` named `float_to_int`
    where Lean read nothing). A cell that starts with "none" names none; its
    note may mention an option out of reach. The relations' rows are
    `Rel.reads`' relational options (`relationalReads`, `--options`'
    `relations`), outside the function groups: `rel.sort` named `tie_order`, and a
    `rel.fetch` row did, where no relation reads it (ruling 289 N1). `cast.dec`
    named `decimal_rescale` where `dround` and `ftod` read nothing (rulings 273
    and 278)."""
    doc = (ROOT / "docs" / "core-semantics.md").read_text(encoding="utf-8")
    lean = lean_options()
    options = {o["id"] for o in lean["options"]}
    relations = {g: os for g, os in lean["relations"].items() if g not in lean["groups"]}
    rows = re.findall(r"^\| ([a-z]+) \| `([a-z0-9._]+)` \| .* \| (.*) \|$", doc, re.M)
    assert {g for area, g, _ in rows if area != "relations"} == set(lean["groups"])
    assert {g for area, g, _ in rows if area == "relations"} == set(relations)
    for area, group, cell in rows:
        named = [] if cell.startswith("none") else re.findall(r"`([a-z0-9_]+)`", cell)
        lean_group = relations if area == "relations" else lean["groups"]
        assert {o for o in named if o in options} == set(lean_group[group]), group


@needs_repo
@pytest.mark.parametrize(
    ("engine", "status"), [("duckdb", "native"), ("polars", "refused"), ("spark", "refused")]
)
def test_each_profile_states_its_own_double_to_decimal(engine: str, status: str) -> None:
    """A double cast to a decimal reads `decimal_rescale` (ruling 278): DuckDB's
    profile takes the reference's cast, so its generated lowering writes the
    native one; Polars's rounds the product half to even and Spark's rounds the
    double's text, so their lowerings refuse it rather than write the native cast."""
    name = {"duckdb": "DuckDB", "polars": "Polars", "spark": "Spark"}[engine]
    table = ROOT / "engines" / engine / "Sverify" / name / "LoweringOn" / "Table.lean"
    rows = re.findall(r'\("UnFn\.ftod", "([a-z]+)"', table.read_text(encoding="utf-8"))
    assert rows == [status]


def test_the_duckdb_lift_is_one_of_duckdbs_choices() -> None:
    """The DuckDB lift's behaviour at each option is one DuckDB's table allows:
    its own where the table leaves several (`log_zero`, `corr_degenerate`, both
    engine extras; `test_duckdbs_log_of_zero_is_its_fact` pins the first). The
    portable lift is the reference's choices (`sql_lift.surface.PORTABLE`). The
    DuckDB lift is a verification semantics, where D76 asks for a nonzero
    divisor, so Lean's `IEEE` row for `fp.div` is DuckDB's engine fact, not the
    lift's."""
    duckdb = DUCKDB_SQL.profiles["duckdb"]
    for field, (group, option) in lift_surface._OPTIONS.items():
        if field == "float_division_by_zero":
            continue
        c = fns.choice("duckdb", group, option)
        assert getattr(duckdb, field) in (c.behaviours or fns.options()[option].core), field


@needs_repo
def test_duckdbs_log_of_zero_is_its_fact() -> None:
    """The DuckDB lift's logarithm of 0, `MINUS_INFINITY`, is DuckDB's: the fact
    behind its `on_log_zero` row gives `-inf`."""
    fact = json.loads((_facts().facts_dir("duckdb") / "duckdb-R15-math-domain.json").read_text())
    assert {"group": "fp.log", "option": "on_log_zero", "types": ["fp64"]} in fact["rows"]
    assert "`-inf` for a logarithm of 0" in fact["verdict"]
    assert DUCKDB_SQL.profiles["duckdb"].log_zero == "MINUS_INFINITY"


def test_consumers_exist() -> None:
    """The SQLGlot nodes and Ibis operations the rows name exist, and the
    functions the SQL dialects spell or refuse are rows (#3611)."""
    from sverify.sql import dialect_of

    names = {f.name for f in fns.FUNCTIONS}
    for d in map(dialect_of, SQL_DIALECTS):
        assert set(d.spellings) <= names, d.name
        assert not [n for n in d.spellings if _support.reason(n, d.name)], d.name
    for f in fns.FUNCTIONS:
        assert not f.expr or f.sql, f.name
        assert all(isinstance(getattr(ops, n, None), type) for n in f.ibis), f.name
        assert all(isinstance(getattr(sge, n, None), type) for n in f.lift), f.name
        assert not (f.expr or f.call) or f.op, f.name
    # An aggregate has one row, and a SQLGlot node lifts to one aggregate.
    nodes = [n for a in fns.AGGREGATES for n in a.lift]
    assert len(set(nodes)) == len(nodes)
    assert len({a.name for a in fns.AGGREGATES}) == len(fns.AGGREGATES)
    assert all(isinstance(getattr(sge, n, None), type) for n in nodes)

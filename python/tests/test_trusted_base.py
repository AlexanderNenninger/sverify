"""`docs/trusted-base.md` lists every construct the Lean kernel does not check
(#1088): each `axiom`, `opaque`, `implemented_by`, `extern`, `unsafe def`,
`sorry` and `native_decide` in the Lean sources has a row, each row's names
exist, and each kernel-checked theorem is one `SubstraitLean/Examples.lean`
prints the axioms of. The same holds of `docs/review-guide.md`'s statements
(#1090), each in the module its row names. CI's `lean` job checks both
axioms columns themselves, and that every theorem `Examples.lean` prints
rests on trusted axioms only (`sverify_dev.trusted_base --check`, #3551)."""

from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path
from typing import Any

import pytest

from _repo import needs_repo
from sverify_dev import trusted_base

ROOT = Path(__file__).resolve().parents[2]
PAGE = ROOT / "docs" / "trusted-base.md"

pytestmark = needs_repo

#: The Lean sources of the checker and the core (`float-bounds/` is a project
#: of its own, with Mathlib, and proves what it trusts in `NativeLink`).
SOURCES = [
    "SubstraitLean.lean",
    "SubstraitCheck.lean",
    "SubstraitModel.lean",
    "Main.lean",
    "SubstraitLean",
    "core",
    "analysis",
    "frontend",
    "engines",
]
#: A declaration the kernel takes on trust, and its name.
DECLARED = re.compile(
    r"^\s*(?:@\[[^\]]*\]\s*)?(?:private |protected )?(?:noncomputable )?"
    r"(axiom|opaque|unsafe def)\s+([^\s({:]+)",
    re.M,
)
#: The constructs that need a row wherever they appear in code: `sorry` as a
#: term or a tactic (not in a message that names it).
INLINE = re.compile(
    r"@\[extern|\bnative_decide\b|(?:\bby|:=|\bexact|^|·)[ \t]*sorry\b|implemented_by", re.M
)
STANDARD = {"propext", "Classical.choice", "Quot.sound"}


def _lean_files() -> list[Path]:
    out: list[Path] = []
    for s in SOURCES:
        p = ROOT / s
        out += sorted(p.rglob("*.lean")) if p.is_dir() else [p]
    return [p for p in out if ".lake" not in p.parts]


def _code(text: str) -> str:
    """`text` without comments and docstrings."""
    text = re.sub(r"/-.*?-/", lambda m: "\n" * m[0].count("\n"), text, flags=re.S)
    return re.sub(r"--[^\n]*", "", text)


def _table(heading: str) -> list[list[str]]:
    """The rows of the first table under `heading`, as cells."""
    text = PAGE.read_text()
    section = text.split(f"\n## {heading}\n", 1)[1].split("\n## ", 1)[0]
    rows = [line for line in section.splitlines() if line.startswith("| ")]
    return [[c.strip() for c in r.strip("|").split(" | ")] for r in rows[1:]]


def _names(cell: str) -> set[str]:
    return set(re.findall(r"`([^`]+)`", cell))


def _trusted() -> list[tuple[str, set[str], str]]:
    """The trusted table: each row's construct, names and file cell."""
    return [(r[0], _names(r[1]), r[2]) for r in _table("Trusted")]


def _found() -> list[tuple[str, str, str]]:
    """Each construct in the Lean sources: its file, kind and name; none
    outside the repository, where `needs_repo` skips the tests."""
    if not (ROOT / "lakefile.lean").is_file():
        return []
    out = []
    for f in _lean_files():
        code = _code(f.read_text())
        rel = f.relative_to(ROOT).as_posix()
        out += [(rel, kind, name) for kind, name in DECLARED.findall(code)]
        for m in INLINE.finditer(code):
            if m[0] == "implemented_by":
                continue  # its opaque constant is declared, and listed by name
            out.append((rel, m[0].lstrip("@[").split()[-1], ""))
    return out


@pytest.mark.parametrize(("file", "kind", "name"), _found(), ids=lambda x: str(x))
def test_every_construct_has_a_row(file: str, kind: str, name: str) -> None:
    rows = [(c, ns) for c, ns, f in _trusted() if f"`{file}`" in f]
    assert rows, f"{file} has a {kind} {name} and no row in docs/trusted-base.md's trusted table"
    if name:
        assert any(name in ns for _, ns in rows), (
            f"{kind} {name} ({file}) is not in docs/trusted-base.md's trusted table"
        )
    else:
        assert any(kind in c for c, _ in rows), (
            f"{kind} in {file} has no row in docs/trusted-base.md's trusted table"
        )


def test_every_row_names_what_exists() -> None:
    """A row of a Lean construct names declarations its file has."""
    found = {(f, n) for f, _, n in _found() if n}
    for construct, names, files in _trusted():
        if not re.match(r"(axiom|opaque)", construct):
            continue
        (file,) = _names(files)
        for n in names:
            assert (file, n) in found, f"docs/trusted-base.md lists {n} in {file}, which has none"


def test_every_file_a_row_names_exists() -> None:
    for _, _, files in _trusted():
        for f in _names(files):
            if "/" in f or f.endswith(".lean") or f == "lean-toolchain":
                assert (ROOT / f.rstrip("/").split("<")[0]).exists(), f


def _printed(name: str) -> bool:
    """`Examples.lean` prints the axioms of `Substrait.<name>`: by name, or as
    a theorem of a module it prints whole (`#print_axioms_of_module`)."""
    examples = (ROOT / "SubstraitLean" / "Examples.lean").read_text()
    if f"#print axioms Substrait.{name}\n" in examples:
        return True
    short = name.rsplit(".", 1)[-1]
    declared = re.compile(rf"^theorem (?:Substrait\.)?(?:[\w.]*\.)?{re.escape(short)}\b", re.M)
    return any(
        declared.search((ROOT / f"{module.replace('.', '/')}.lean").read_text())
        for module in re.findall(r"^#print_axioms_of_module (\S+)$", examples, re.M)
    )


def test_a_module_printed_whole_covers_its_theorems() -> None:
    assert _printed("ContractCheck.verified_holds")
    assert _printed("ContractCheck.checked_keys")
    assert not _printed("ContractCheck.no_such_theorem")


def test_every_kernel_checked_theorem_has_its_axioms_printed() -> None:
    """Each theorem of the kernel-checked table is one `Examples.lean` prints
    the axioms of, and each axiom beyond Lean's three is a trusted row."""
    trusted = {n for _, ns, _ in _trusted() for n in ns}
    rows = _table("Kernel-checked")
    assert rows
    for theorem, _, _, axioms in rows:
        name = theorem.strip("`")
        assert _printed(name), name
        for a in axioms.split(", "):
            assert a in STANDARD or a.removeprefix("Substrait.") in trusted, (name, a)


GUIDE = ROOT / "docs" / "review-guide.md"


def test_every_reviewed_statement_is_printed_and_declared_where_named() -> None:
    """Each row of the review guide's statements is a theorem `Examples.lean`
    prints the axioms of, declared in the module its row names."""
    table = GUIDE.read_text().split("<!-- axioms:start -->", 1)[1].split("<!-- axioms:end -->")[0]
    rows = [[c.strip() for c in r.strip("|").split(" | ")] for r in table.splitlines()[3:]]
    assert rows
    for theorem, _, module, _ in rows:
        name = theorem.strip("`")
        assert _printed(name), name
        source = (ROOT / module.strip("`")).read_text()
        short = name.rsplit(".", 1)[-1]
        declared = rf"^theorem (?:Substrait\.)?(?:[\w.]*\.)?{re.escape(short)}\b"
        assert re.search(declared, source, re.M), (name, module)


def test_the_trusted_axioms_are_leans_and_the_pages() -> None:
    assert trusted_base.trusted_axioms() == {
        *trusted_base.STANDARD,
        "Substrait.FloatCode.exp_fin",
    }


def test_the_build_trusts_the_axioms_the_page_trusts() -> None:
    """`#check_engine_profiles` fails an engine whose soundness theorem rests on
    an axiom outside `trustedAxioms` (ruling 494, R5 and Amendment C3): the
    list is the page's."""
    lean = (ROOT / "SubstraitLean/Obligations.lean").read_text()
    listed = re.search(r"def trustedAxioms : List Lean.Name :=\n\s*\[([^\]]*)\]", lean)
    assert listed is not None
    names = {n.strip().lstrip("`") for n in listed[1].split(",")}
    assert names == trusted_base.trusted_axioms()


def test_check_names_each_theorem_on_an_untrusted_axiom() -> None:
    """`--check` fails on a `sorryAx` (or any axiom the page doesn't trust)
    under any theorem Lean prints, not only the tables' (#3551), and on a
    theorem `Examples.lean` prints that Lean's output lacks."""
    examples = (ROOT / trusted_base.EXAMPLES).read_text()
    names = trusted_base.PRINT.findall(examples)
    lines = [f"'{n}' depends on axioms: [propext, Quot.sound]" for n in names]
    lines[0] = f"'{names[0]}' does not depend on any axioms"
    lines[1] = f"'{names[1]}' depends on axioms: [propext,\n sorryAx]"
    lines.append("'Substrait.ContractCheck.verified_holds' depends on axioms: [Substrait.x]")
    axioms = trusted_base.printed("\n".join(lines[:-2] + lines[-1:]))
    assert set(trusted_base.untrusted(axioms)) == {
        f"{names[-1]}: not in Lean's output",
        f"{names[1]}: sorryAx",
        "Substrait.ContractCheck.verified_holds: Substrait.x",
    }


#: The modules that may read a postcondition's `portable` flag, which decides
#: "proved": the `Report` that combines it with the other fields (`_proved`,
#: `_verified`, `_unproved_reasons`), and sverify-dbt's status of one dbt test,
#: which is proved when its own condition is (each a row of the page).
READS_PORTABLE = {
    "python/src/sverify/report.py",
    "dbt/src/sverify_dbt/check.py",
}


def test_only_the_report_decides_proved() -> None:
    """No other module combines `portable` with the report's other fields: a
    site that decides "proved" for itself would miss the next field `Report`
    adds (#1088)."""
    found = {
        str(p.relative_to(ROOT))
        for top in ("python/src", "dbt/src")
        for p in (ROOT / top).rglob("*.py")
        if re.search(r"\.portable\b", p.read_text())
    }
    assert found <= READS_PORTABLE, sorted(found - READS_PORTABLE)
    page = PAGE.read_text()
    for name in ("Report.verdict", "Report._verified", "cli/_discover.py", "sverify_dbt"):
        assert name in page, name


def test_the_renderings_are_the_lowering_tables() -> None:
    """The renderings table lists the entries the lowering coverage labels
    `rendered` (`Lowering.duckdbRenderings`, `Lowering.polarsRenderings`,
    `Lowering.sparkRenderings`, printed into `tests/lowering/`), with the hook
    and fact each names (ruling 314)."""
    section = re.split(r"\n##+ ", PAGE.read_text().split("\n### Renderings\n", 1)[1])[0]
    rows = [line for line in section.splitlines() if line.startswith("| ")][1:]
    listed = set()
    for row in rows:
        engine, fn, hook, fact, _ = (c.strip() for c in row.strip("|").split(" | "))
        listed.add(
            (engine.lower(), fn.strip("`"), hook, ", ".join(re.findall(r"\[([^\]]+)\]", fact)))
        )
    labelled = set()
    for engine in ("duckdb", "polars", "spark"):
        golden = (ROOT / "tests" / "lowering" / f"{engine}.expected").read_text()
        for m in re.finditer(r"([A-Za-z.]+)\trendered: (.+) \((.+)\)$", golden, re.M):
            labelled.add((engine, m[1], ", ".join(f"`{h}`" for h in m[2].split(", ")), m[3]))
    assert listed == labelled


def _checker_json(flag: str) -> Any:
    from sverify.engine import checker_path

    out = subprocess.run([str(checker_path()), flag], capture_output=True, text=True, check=True)
    return json.loads(out.stdout)


def test_a_rendered_polars_function_is_not_missing() -> None:
    """Polars's `missing` (`Profile.polars.table`, the functions it has no
    expression for) names no construct its lowering coverage labels rendered:
    those run as a composition of its expressions (ruling 314, #2824). `like` and
    `ilike` run of a literal pattern alone, so they are in both."""
    golden = (ROOT / "tests" / "lowering" / "polars.expected").read_text()
    rendered = set(re.findall(r"^([A-Za-z.]+)\trendered: ", golden, re.M))
    by_ctor = {r["ctor"]: r["name"] for r in _checker_json("--functions") if r.get("ctor")}
    missing = {m["function"] for m in _checker_json("--options")["profiles"]["polars"]["missing"]}
    assert rendered and {by_ctor[c] for c in rendered if c in by_ctor} & missing <= {
        "like",
        "ilike",
    }


def test_every_named_exception_has_its_row() -> None:
    """A function the writer translates outside every proof (ruling 369, R2) is an
    `exception` of its engine's renderings, listed in the coverage and named by a
    `Python glue` row of the page, with each fact it cites."""
    export = _checker_json("--lowering-table")
    glue = [line for line in PAGE.read_text().splitlines() if line.startswith("| Python glue | ")]
    for engine in ("duckdb", "polars", "spark"):
        golden = (ROOT / "tests" / "lowering" / f"{engine}.expected").read_text()
        named = {r["construct"]: r for r in export[f"{engine}_renderings"] if r["exception"]}
        labelled = set(re.findall(r"^(\w+)\texception: ", golden, re.M))
        assert labelled == set(named), engine
        for construct, r in named.items():
            rows = [
                g for g in glue if f"`{construct}` in" in g and f"Lowering.{engine}Renderings" in g
            ]
            assert rows, (engine, construct)
            assert all(f"{fact}.json" in rows[0] for fact in r["facts"]), (engine, construct)

"""`docs/proofs.md`, the map of the proofs (#733), matches the Lean project.

Every Lean module has its line, every theorem the guarantees table names
exists, and every generated module says so in its header and says how to
regenerate it.
"""

import re
from pathlib import Path

import pytest

from _repo import needs_repo

# The Wheels workflow runs a copy of `tests` without the docs or the Lean sources.
pytestmark = needs_repo

ROOT = Path(__file__).resolve().parents[2]
MAP_PATH = ROOT / "docs" / "proofs.md"
MAP = MAP_PATH.read_text() if MAP_PATH.is_file() else ""

CORE = ROOT / "core" / "Sverify" / "Core"
ENGINES = ROOT / "engines" / "Sverify" / "Engines"
ANALYSIS = ROOT / "analysis" / "Sverify" / "Analysis"
FRONTEND = ROOT / "frontend" / "Sverify" / "Frontend"
#: Each tree of Lean modules, and the directory its rows in the map are
#: relative to: the engines' packages write `DuckDB/<module>.lean`,
#: `Polars/<module>.lean` and `Spark/<module>.lean`, apart from engines-common's.
TREES = [
    (CORE, CORE),
    (ENGINES, ENGINES),
    (ANALYSIS, ANALYSIS),
    (FRONTEND, FRONTEND),
    *(
        (ROOT / "engines" / pkg / "Sverify" / name, ROOT / "engines" / pkg / "Sverify")
        for pkg, name in [
            ("polars", "Polars"),
            ("spark", "Spark"),
            ("substrait", "Substrait"),
            ("duckdb", "DuckDB"),
        ]
    ),
    (ROOT / "SubstraitLean", ROOT / "SubstraitLean"),
    (ROOT / "float-bounds" / "FloatBounds", ROOT / "float-bounds" / "FloatBounds"),
    (ROOT / "float-bounds" / "FloatBridge", ROOT / "float-bounds"),
]
LEAN = sorted(p for tree, _ in TREES for p in tree.rglob("*.lean"))
#: The generated modules: those of the directories whose modules declare
#: their entries with `generated_entries`, each directory's `Guards.lean`
#: and tables among them.
GENERATED_DIRS = sorted({p.parent for p in LEAN if "\ngenerated_entries" in p.read_text()})
GENERATED = [p for p in LEAN if p.parent in GENERATED_DIRS]
CACHES = [
    ROOT / "engines" / "duckdb" / "Sverify" / "DuckDB" / "LoweringCache.lean",
    ROOT / "engines" / "duckdb" / "Sverify" / "DuckDB" / "LiftCache.lean",
]


def _base(module: Path) -> Path:
    """The directory `module`'s row in the map is relative to."""
    return next(base for tree, base in TREES if tree in module.parents)


def _modules() -> list[Path]:
    """The hand-written modules."""
    return [p for p in LEAN if p.parent not in GENERATED_DIRS]


def _section(title: str) -> str:
    start = MAP.index(f"## {title}")
    end = MAP.find("\n## ", start + 1)
    return MAP[start : end if end != -1 else None]


@pytest.mark.parametrize("module", _modules(), ids=lambda p: str(p.relative_to(ROOT)))
def test_every_module_has_a_line(module):
    rel = module.relative_to(_base(module))
    assert f"`{rel.as_posix()}`" in _section("The modules"), f"{rel} is missing from docs/proofs.md"


def test_generated_globs_have_lines():
    assert len(GENERATED_DIRS) >= 7
    modules = _section("The modules")
    for d in GENERATED_DIRS:
        glob = (d / "*.lean").relative_to(_base(d / "x.lean")).as_posix()
        assert f"`{glob}`" in modules, f"docs/proofs.md has no line for {glob}"


def _theorems() -> set[str]:
    """Every theorem's name as declared, and with the namespaces it is declared
    in (`Knowledge.contract_sound`), the project's root `Substrait` left out."""
    names = set()
    for p in _modules():
        spaces: list[str] = []
        for line in p.read_text().splitlines():
            if m := re.match(r"^namespace (\S+)", line):
                spaces.append(m.group(1))
            elif (m := re.match(r"^end (\S+)", line)) and spaces and spaces[-1] == m.group(1):
                spaces.pop()
            elif m := re.match(r"^(?:private )?(?:theorem|lemma) ([^\s({:]+)", line):
                names.add(m.group(1))
                prefix = ".".join(n for n in spaces if n != "Substrait")
                if prefix:
                    names.add(f"{prefix}.{m.group(1)}")
    return names


def _rows(section: str) -> list[list[str]]:
    """The body rows of the tables in `section`, split as the tables are written."""
    return [
        row.split(" | ")
        for row in _section(section).splitlines()
        if row.startswith("| ") and not row.startswith(("| Guarantee", "| Module"))
    ]


def test_every_guarantee_has_four_cells():
    """A row with more or fewer cells joins two guarantees or loses one, and
    `test_named_theorems_exist` would skip its theorems (ruling 151)."""
    bad = [" | ".join(r)[:80] for r in _rows("The guarantees and their theorems") if len(r) != 4]
    assert not bad, bad


def test_every_module_row_has_a_job():
    rows = _rows("The modules")
    bad = [r[0] for r in rows if r[0].startswith("| `") and (len(r) < 2 or not r[1].strip(" |"))]
    assert not bad, bad


def test_named_theorems_exist():
    table = _section("The guarantees and their theorems")
    known = _theorems()
    named = set()
    for row in table.splitlines():
        cells = row.split(" | ")  # guarantee, layer, theorems, module
        if row.startswith("| ") and len(cells) == 4 and not row.startswith("| Guarantee"):
            named.update(re.findall(r"`([^`]+)`", cells[2]))
    assert len(named) > 40
    missing = sorted(n for n in named if "<" not in n and n not in known)
    assert not missing, f"docs/proofs.md names theorems the Lean project lacks: {missing}"


@pytest.mark.parametrize("module", GENERATED + CACHES, ids=lambda p: str(p.relative_to(ROOT)))
def test_generated_modules_say_so(module):
    head = module.read_text()[:1200]
    assert "Generated by" in head
    assert "To regenerate" in head
    assert "do not" in head or "seeded" in head

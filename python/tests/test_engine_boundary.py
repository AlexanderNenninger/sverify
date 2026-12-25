"""The core and the engines meet only at the plugin API (#3396, ruling 403).

The core (`sverify`) imports no engine package (`sverify_*`): it stands on
its own, with every engine behind its plugin (`sverify.engines`). An engine
package imports from the core only the public names: those in the `__all__`
of the nine public modules (`docs/stability.md`), of the extension point,
`sverify.engines`, and of the toolkits an engine outside the tree uses too:
the front-end's (`sverify.sql_lift`), the writer's (`sverify.sql.core`), the
plan layer (`sverify.engines.plan`) and the parts store
(`sverify.engines.parts`).
An engine in the tree uses no more of sverify than one outside it can
(ruling 403, amendment G). `PRIVATE` lists the core's other names the
engines import today, each as (module, name): a ratchet. A name two engine
packages import is published in a toolkit; a name one engine imports may
stay here, as the engines in the tree pin sverify's version (amendment J).
The ratchet shrinks for every engine already in the tree; a package entering
the tree states its private reach once, in the PR that brings it in (ruling
431), and no later PR adds an entry for an engine already in the tree.
`TOOLKIT_USE` counts the distinct toolkit names the engines import: a
measure a PR states before and after. Imports under `if TYPE_CHECKING:` are for
annotations only and are not counted.
"""

from __future__ import annotations

import ast
import importlib
import subprocess
import sys
from pathlib import Path

import pytest

from _repo import needs_repo

ROOT = Path(__file__).resolve().parents[2]
CORE = ROOT / "python" / "src" / "sverify"
ENGINES = sorted((ROOT / "engines").glob("*/src/sverify_*"))

pytestmark = needs_repo

#: The modules whose `__all__` an engine package may import from.
PUBLIC = (
    "sverify",
    "sverify.io",
    "sverify.engines",
    "sverify.types",
    "sverify.testing",
    "sverify.errors",
    "sverify.cli",
    "sverify.odcs",
    "sverify.openlineage",
    *(
        TOOLKITS := (
            "sverify.sql_lift",
            "sverify.sql.core",
            "sverify.engines.plan",
            "sverify.engines.parts",
        )
    ),
)

#: The distinct names the engine packages import from each toolkit (G-4):
#: its `__all__` is the ceiling, this is the use.
TOOLKIT_USE = {
    # `OVER` since #4637: the suffix of an aggregate over a window that
    # `Surface.values` reads (ruling 481 N2).
    # `parse_schemas` since #4667: the input schemas a dialect's rewrite reads.
    # `input_names` since #4879: the source column names a dialect's GROUP BY ALL check reads.
    # `ignore_argument` since #5376: an argument the dialect's engine ignores, `rank(a)`.
    "sverify.sql_lift": 19,
    # `kinds` since #4359: Snowflake types its results from the plan's kinds.
    "sverify.sql.core": 14,
    # One of them since #3824: `asof_joins`, a public name an engine that
    # translates a plan itself needs to run an as-of join as its own, as an
    # outside engine of that kind would (ruling 403 G-2(3); ruling 424).
    # Three since #5004: `RANGE_GUARD`, `MIN_MOD_GUARD` and `DECIMAL_MOD_38`,
    # which `sverify.profiles` held.
    "sverify.engines.plan": 13,
    # One of them since #4448: `part_glob`, a published name the stores need
    # to match parts' files as the core does (ruling 403 G-2(3)). Five since
    # #5004: `WEIGHT`, `MERGE_A`, `MERGE_B`, `fresh` and `probed_footer_type`,
    # which `sverify.profiles` held.
    "sverify.engines.parts": 12,
}

#: The core's other names the engine packages import today, each used by one
#: engine or where no public name hands it over: (module, name),
#: `"*"` for a module imported whole.
PRIVATE = frozenset(
    {
        ("sverify", "_case_tables"),
        ("sverify", "_decimals"),
        ("sverify", "_duckdb"),  # slice 5 moves it to sverify_duckdb (ruling 403, H-D)
        ("sverify", "_plan_read"),
        ("sverify", "_support"),
        ("sverify", "black_box"),
        ("sverify._checker", "decode_double"),
        ("sverify._lean_tables", "export"),
        ("sverify._lean_tables", "issue_name"),
        ("sverify._plan_read", "REPEAT_MAX"),
        ("sverify._plan_read", "US_PER_DAY"),
        ("sverify._plan_read", "capture_groups"),
        ("sverify._plan_read", "unicode_classes"),
        ("sverify._scan", "Resident"),  # slice 5 moves it to sverify_duckdb (ruling 403, H-D)
        ("sverify._unsupported", "unstated_sort"),
        ("sverify.black_box", "BlackBox"),
        ("sverify.plan_json", "Unsupported"),
        ("sverify.plan_json", "decimal_dtype"),
        ("sverify.routes", "_options_json"),
        ("sverify.sql", "lowering"),
        ("sverify.sql.core", "_timestamp_text"),
        ("sverify.sql.lowering", "round_digits"),
        ("sverify.sql.lowering", "rendered"),
        ("sverify.sql_lift", "_number"),
        ("sverify.sql_lift", "_option"),
        ("sverify.sql_lift", "_overflow"),
        ("sverify.sql_lift", "generated_elementary"),
        ("sverify.sql_lift", "modulus"),
        ("sverify.sql_lift.surface", "CONTEXT_WORDS"),
        ("sverify.sql_lift.surface", "_KNOWN"),
        ("sverify.sql_lift.surface", "context_column"),
        ("sverify.sql_lift.surface", "full_name"),
    }
)


def _imports(path: Path) -> list[tuple[int, str, str]]:
    """The imports of `path` outside `if TYPE_CHECKING:`: (line, module, name),
    with name `"*"` for `import module`."""
    out: list[tuple[int, str, str]] = []

    def walk(node: ast.AST) -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.If) and "TYPE_CHECKING" in ast.unparse(child.test):
                for c in child.orelse:
                    walk(c)
                continue
            if isinstance(child, ast.Import):
                out.extend((child.lineno, a.name, "*") for a in child.names)
            elif isinstance(child, ast.ImportFrom) and child.module and not child.level:
                out.extend((child.lineno, child.module, a.name) for a in child.names)
            walk(child)

    walk(ast.parse(path.read_text(encoding="utf-8")))
    return out


def _where(path: Path, line: int) -> str:
    return f"{path.relative_to(ROOT)}:{line}"


def test_the_core_imports_no_engine_package():
    found = [
        f"{_where(p, line)}: {module}"
        for p in sorted(CORE.rglob("*.py"))
        for line, module, _ in _imports(p)
        if module.split(".")[0].startswith("sverify_")
    ]
    assert not found, "the core imports an engine package:\n" + "\n".join(found)


#: The names of engines sverify knows, installed or not.
NAMES = ("duckdb", "polars", "spark", "snowflake", "fabric")

#: Where the core names an engine in a string of its code (#2354): (module, name),
#: with what the name stands for. None is a branch on the engine a plan runs on:
#: what an engine needs, its record or the checker states. A ratchet, as `PRIVATE` is.
NAMED = {
    ("_plugins.py", "duckdb"): "`SQL_DIALECT`, the dialect of a SQL string",
    ("io/_source.py", "polars"): "the library that made a data frame",
    ("openlineage.py", "snowflake"): "a warehouse of OpenLineage's naming conventions",
    ("partition.py", "polars"): "the engine `run_sharded` runs the shards on",
    ("routes.py", "polars"): "the theorems of its exact run, until the checker prints them",
    ("sql_lift/_base.py", "duckdb"): "the semantics a direct call of `lift` reads",
    ("sql_lift/surface.py", "duckdb"): "DuckDB's semantics, which the toolkit hands to surfaces",
    ("testing.py", "duckdb"): "the oracle the tests compare with",
}


def _named(path: Path) -> list[tuple[int, str]]:
    """The strings of `path` that are an engine's name and nothing else, with
    their lines. A docstring and a message hold more."""
    return [
        (n.lineno, n.value)
        for n in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
        if isinstance(n, ast.Constant) and isinstance(n.value, str) and n.value in NAMES
    ]


def test_the_core_names_no_engine_it_decides_by():
    found: dict[tuple[str, str], list[str]] = {}
    for p in sorted(CORE.rglob("*.py")):
        for line, name in _named(p):
            module = p.relative_to(CORE).as_posix()
            found.setdefault((module, name), []).append(_where(p, line))
    new = sorted(
        f"{n} ({', '.join(where)})" for (m, n), where in found.items() if (m, n) not in NAMED
    )
    assert not new, (
        "the core names an engine; let its record (`sverify.engines`) or the checker state "
        "what the code needs, and use `SQL_DIALECT` for the dialect of a SQL string:\n"
        + "\n".join(new)
    )
    gone = sorted(f"{m}: {n}" for m, n in NAMED.keys() - found.keys())
    assert not gone, "the core names these no more; drop them from NAMED:\n" + "\n".join(gone)


def _public(module: str, name: str) -> bool:
    if f"{module}.{name}" in PUBLIC:  # a public module, imported by name
        return True
    if module not in PUBLIC or name.startswith("_"):
        return False
    return name in getattr(importlib.import_module(module), "__all__", ())


def _engine_imports() -> dict[tuple[str, str], list[str]]:
    """The core's names the engine packages import outside the public API."""
    found: dict[tuple[str, str], list[str]] = {}
    for package in ENGINES:
        for p in sorted(package.rglob("*.py")):
            for line, module, name in _imports(p):
                if module.split(".")[0] != "sverify" or _public(module, name):
                    continue
                found.setdefault((module, name), []).append(_where(p, line))
    return found


def test_the_engines_import_only_the_public_api():
    found = _engine_imports()
    new = sorted(
        f"{m}.{n} ({', '.join(where)})" for (m, n), where in found.items() if (m, n) not in PRIVATE
    )
    assert not new, (
        "an engine package imports a private name of the core; use the plugin API "
        "(`sverify.engines`), or move the name to the engine:\n" + "\n".join(new)
    )
    gone = sorted(f"{m}.{n}" for m, n in PRIVATE - set(found))
    assert not gone, "no engine imports these any more; drop them from PRIVATE:\n" + "\n".join(gone)


def test_the_engines_use_no_more_of_the_toolkits():
    used: dict[str, set[str]] = {t: set() for t in TOOLKITS}
    for package in ENGINES:
        for p in sorted(package.rglob("*.py")):
            for _, module, name in _imports(p):
                if module in used and _public(module, name):
                    used[module].add(name)
    assert {t: len(n) for t, n in used.items()} == TOOLKIT_USE, (
        "update TOOLKIT_USE, a measure the PR body states before and after (it may "
        "rise where an engine imports a published name, ruling 403 G-2(3)): "
        + "; ".join(f"{t}: {sorted(n)}" for t, n in used.items())
    )


#: The messages an engine keeps a copy of rather than import from the core's
#: private modules (Amendment J): each copy, by module, and the core's original.
_COPIES = {
    "DUCKDB_ONLY": (("sverify_polars.expr", "sverify_spark.dialect"), "sverify._unsupported"),
    "ISSUE_2849": (("sverify_polars", "sverify_spark"), None),
    "ISSUE_3833": (("sverify_polars.engine",), "sverify._unsupported"),
}


@pytest.mark.parametrize("name", sorted(_COPIES))
def test_an_engines_copy_of_a_message_is_the_cores(name: str) -> None:
    """A message an engine copies says what the core's says, and copies of one
    message in two engines agree, so a refusal reads alike on every engine."""
    copies, origin = _COPIES[name]
    values = {m: getattr(pytest.importorskip(m), name) for m in copies}
    want = getattr(importlib.import_module(origin), name) if origin else values[copies[0]]
    assert values == dict.fromkeys(copies, want)


@pytest.mark.parametrize(
    ("module", "unloaded"),
    [
        # 4b-2: `engines.plan` reads plans lazily (PEP 562), so an engine that
        # imports it for the digits of a decimal loads no Ibis (789 → 147 ms).
        ("sverify.engines.plan", ("sverify.engine", "sverify.incremental", "ibis")),
        # `WEIGHT` lives in `_meta`, so the plugin types load no pyarrow.
        ("sverify._plugins", ("pyarrow", "ibis", "sverify.engine")),
        ("sverify.engines", ("ibis", "sverify.engine")),
    ],
)
def test_the_published_modules_import_light(module: str, unloaded: tuple[str, ...]) -> None:
    """Importing a module engines use leaves the heavy ones unloaded, in a fresh
    process (#3396 4b-2)."""
    code = f"import sys, {module}; print(sorted(m for m in {unloaded!r} if m in sys.modules))"
    out = subprocess.run(
        [sys.executable, "-W", "ignore", "-c", code], capture_output=True, text=True, check=True
    )
    assert out.stdout.strip() == "[]", out.stdout + out.stderr

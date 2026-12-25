"""The Lean packages' layers (#1189): the core, the analysis, engines-common,
the engines' own packages (DuckDB's, Polars's, Spark's) and Substrait's profile.

Each layer is a Lake package of its own, rooted at a prefix of its own under
the `Sverify` umbrella, and imports only the layers below it. The standalone
`lake build --wfail` of each package (CI's `lean` job) is the guard; this test
reads the same constraint from the sources, in a second, without Lean.
"""

import importlib.util
import re
import tomllib
from pathlib import Path

import pytest

from _repo import needs_repo

pytestmark = needs_repo

ROOT = Path(__file__).resolve().parents[2]
LEAN = ("Init", "Std", "Lean")

# What an engine package may import (Fable, #1189).
ENGINE = ["core", "analysis", "frontend", "engines"]

# Each layer: its directory, package, library root and the layers it may import
# (an engine package also the frontend, which it requires only where it reads plans;
# engines-common the frontend too, for the lift search, ruling 288 Q2).
LAYERS = {
    "core": ("sverify-core", "Sverify.Core", []),
    "analysis": ("sverify-analysis", "Sverify.Analysis", ["core"]),
    "frontend": ("sverify-frontend", "Sverify.Frontend", ["core", "analysis"]),
    "engines": ("sverify-engines", "Sverify.Engines", ["core", "analysis", "frontend"]),
    "engines/polars": ("sverify-polars", "Sverify.Polars", ENGINE),
    "engines/spark": ("sverify-spark", "Sverify.Spark", ENGINE),
    "engines/duckdb": ("sverify-duckdb", "Sverify.DuckDB", ENGINE),
    # Substrait's profile: the YAMLs' looseness, on the core alone.
    "engines/substrait": ("sverify-substrait", "Sverify.Substrait", ["core"]),
}


def _modules(layer: str) -> dict[str, Path]:
    _, root, _ = LAYERS[layer]
    base = ROOT / layer
    return {
        ".".join(p.with_suffix("").relative_to(base).parts): p
        for p in (base / Path(*root.split("."))).rglob("*.lean")
    } | {root: base / f"{Path(*root.split('.'))}.lean"}


def _imports(path: Path) -> list[str]:
    return re.findall(r"^import (\S+)", path.read_text(encoding="utf-8"), re.M)


def _lakefile(layer: str) -> tuple[str, list[list[str]], dict[str, str]]:
    """A layer's package name, its libraries' roots and its requires, from its
    `lakefile.toml`, or from its `lakefile.lean` (an engine's with generated
    modules, which reads `check_generated` for them)."""
    toml = ROOT / layer / "lakefile.toml"
    if toml.is_file():
        conf = tomllib.loads(toml.read_text())
        roots = [lib["roots"] for lib in conf["lean_lib"]]
        return conf["name"], roots, {r["name"]: r["path"] for r in conf.get("require", [])}
    text = (ROOT / layer / "lakefile.lean").read_text()
    [name] = re.findall(r"^package «([^»]+)»", text, re.M)
    roots = [re.findall(r"`([\w.]+)", r) for r in re.findall(r"roots := #\[([^\]]*)\]", text)]
    requires = dict(re.findall(r'^require «([^»]+)» from "([^"]+)"', text, re.M))
    return name, roots, requires


def test_every_package_is_a_layer():
    """The packages the root lakefile requires, which CI builds one by one
    (`python/scripts/lean/packages.py`), are the layers here."""
    spec = importlib.util.spec_from_file_location(
        "lean_packages", ROOT / "python" / "scripts" / "lean" / "packages.py"
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert sorted(module.packages()) == sorted(LAYERS)


def test_layers_have_no_cycle():
    """No layer reaches itself through the layers it may import: the frontend,
    below engines-common since ruling 288 Q2, imports nothing above it."""

    def reach(layer: str, seen: tuple[str, ...]) -> None:
        for b in LAYERS[layer][2]:
            assert b not in seen, f"{' -> '.join((*seen, b))}"
            reach(b, (*seen, b))

    for layer in LAYERS:
        reach(layer, (layer,))


@pytest.mark.parametrize("layer", LAYERS)
def test_lakefile(layer):
    package, root, below = LAYERS[layer]
    name, roots, requires = _lakefile(layer)
    assert name == package
    # One library with the layer's root; a library of generated modules has no root.
    assert [r for r in roots if r] == [[root]]
    # Never a library rooted at the umbrella alone: it would claim every layer's modules.
    assert all("Sverify" not in r for r in roots)
    up = "../" * len(Path(layer).parts)
    allowed = {LAYERS[b][0]: f"{up}{b}" for b in below}
    # The layers directly below, required; the frontend, where the package reads plans.
    assert {k: v for k, v in allowed.items() if k != "sverify-frontend"}.items() <= requires.items()
    assert requires.items() <= allowed.items()


@pytest.mark.parametrize("layer", LAYERS)
def test_imports_stay_in_their_layers(layer):
    _, root, below = LAYERS[layer]
    allowed = (root, *(LAYERS[b][1] for b in below))
    bad = [
        f"{name} imports {imp}"
        for name, path in _modules(layer).items()
        for imp in _imports(path)
        if imp.split(".")[0] not in LEAN
        and not any(imp == a or imp.startswith(a + ".") for a in allowed)
    ]
    assert not bad, bad


@pytest.mark.parametrize("layer", LAYERS)
def test_root_imports_every_module(layer):
    _, root, _ = LAYERS[layer]
    modules = _modules(layer)
    assert set(_imports(modules[root])) == set(modules) - {root}


def test_main_package_requires_every_layer():
    lakefile = (ROOT / "lakefile.lean").read_text()
    for layer, (package, _, _) in LAYERS.items():
        assert f'require «{package}» from "{layer}"' in lakefile


def _closure(start: str) -> set[str]:
    """The modules `start` imports, directly or not, of this repository's
    packages (the layers and the root package)."""
    files = {name: path for layer in LAYERS for name, path in _modules(layer).items()}
    files |= {
        ".".join(p.with_suffix("").relative_to(ROOT).parts): p
        for p in (ROOT / "SubstraitLean").rglob("*.lean")
    }
    seen: set[str] = set()
    todo = [start]
    while todo:
        name = todo.pop()
        if name in seen or name not in files:
            continue
        seen.add(name)
        todo += _imports(files[name])
    return seen


def test_the_verdict_imports_no_engine():
    """The checker's verdict (`ContractCheck`, `check_proved_sound`) and the
    theorems about it (`IssuesAll`, ruling 148) depend on no engine package's
    module (#1484, S1): they are about the reference alone."""
    engines = tuple(LAYERS[layer][1] for layer in LAYERS if layer.startswith("engines/"))
    closure = _closure("SubstraitLean.ContractCheck") | _closure("SubstraitLean.IssuesAll")
    assert "SubstraitLean.IssuesAll" in closure
    assert "Sverify.Core.Rel" in closure  # the walk found the layers' files
    bad = sorted(m for m in closure if m.split(".")[:2] in [e.split(".") for e in engines])
    assert not bad, bad


@pytest.mark.parametrize("layer", ["engines/duckdb", "engines/spark"])
def test_generated_entries_import_no_analysis_and_no_parser(layer):
    """DuckDB's and Spark's generated entries (`LoweringOn/*` and `Lift/*`,
    the slowest proofs to check) are about expressions and profiles, so they
    import the core, the tables' own modules of engines-common and their
    engine's profile and lemmas: no analysis and no frontend module. An edit
    to an analysis or to the parser then leaves them built (#3392). The lift's
    `Guards` modules are the exception by design: they check that the parser
    reads each entry's JSON as its template, so they import it."""
    root = LAYERS[layer][1]
    generated = [
        m for m in _modules(layer) if m.startswith((f"{root}.LoweringOn.", f"{root}.Lift."))
    ]
    guards = [m for m in generated if ".Lift." in m and m.endswith(".Guards")]
    entries = [m for m in generated if m not in guards]
    assert guards and any(".Lift." in m for m in entries)
    closure = set().union(*map(_closure, entries))
    assert "Sverify.Engines.Lowering" in closure  # the walk left the engine's package
    bad = sorted(m for m in closure if m.startswith(("Sverify.Analysis", "Sverify.Frontend")))
    assert not bad, bad
    for g in guards:
        assert "Sverify.Frontend.Parse" in _closure(g), g


# The root package `SubstraitLean` (#1444, ruling 148): the checker and the
# theorems that need it or more than one engine. Every other module is in the
# lowest layer its imports allow. A new root module fails
# `test_root_holds_only_the_listed_modules` until it is listed here with the
# reason it needs the root.
ROOT_CHECKER = {
    "ContractCheck",
    "ShardCheck",
    "Epsilon",
    "EngineRobust",
    "OwnRaises",
    "Realize",
    "EngineTables",
    "Engine",
    "Manifests",
    "ManifestLoad",
    "Version",
    "Obligations",
    "Examples",
}
ROOT_THEOREMS = {
    "ProvedOn": "imports ContractCheck and the three engines' Engine modules",
    "Statements": "imports ProvedOn",
    "IssuesAll": "a theorem about the checker's verdict: imports ContractCheck",
    "RunPlan": "the plan an engine runs (#1787): imports ContractCheck and DuckDB's Engine module",
    "EngineBranch": "each plan's D77 branch (#2987): imports ContractCheck and the Runs modules",
    "Confirm": "the checker's confirm mode (#2245): imports RunPlan for the request",
    "Compose": "links two checked requests (#4641): imports Statements",
    "InputChecks": "preconditions from the check plans (#4641, T8): imports ContractCheck",
    "Assumed": "assumed issues from the check of the issues (#4641, T7): imports Statements",
}


def test_root_holds_only_the_listed_modules():
    files = {
        ".".join(p.with_suffix("").relative_to(ROOT / "SubstraitLean").parts)
        for p in (ROOT / "SubstraitLean").rglob("*.lean")
    }
    sets = [ROOT_CHECKER, set(ROOT_THEOREMS)]
    listed = set().union(*sets)
    assert sum(map(len, sets)) == len(listed), "a module is in two sets"
    assert files == listed

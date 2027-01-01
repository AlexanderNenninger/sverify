"""Sverify's modules import each other in one order (#730).

`LAYERS` lists them from the bottom up; `docs/layers.md` says what each layer
is for. A module imports from its own layer or the ones below it, at the top
of the file or inside a function, and the imports inside a layer form no
cycle. Imports under `if TYPE_CHECKING:` are for annotations only and may go
anywhere.
"""

import ast
import re
from pathlib import Path

import sverify
from _repo import ROOT, needs_repo

SRC = Path(sverify.__file__).resolve().parent

#: The layers, bottom first. A name is a module or a package of `sverify`.
LAYERS: list[tuple[str, list[str]]] = [
    (
        "base",
        [
            "_meta",
            "_duration",
            "_stages",
            "_cursor",
            "_unsupported",
            "_fired",
            "_plan_read",
            "_stops",
            "_user_text",
            "_vacuity",
            "_lean_tables",
            "_functions",
            "_case_tables",
            "_dialect",
            "_decorrelation",
            "black_box",
            "_engines",
            "_support",
            "plan_json",
            "_enums",
            "_to_schema",
            "_scan",
            "_run_schema",
            "_decimals",
            "_proof_cache",
            "_proof_env",
            "_manifests",
            "_checker",
            "_reply",
            "_lean_eval",
            "_keys",
            "_hashes",
            "_weighted",
            "_store",
            "_parts",
            "_hooks",
            "_threads",
            "_pipe",
            "_plugins",
        ],
    ),
    ("frontends", ["ibis_substrait", "sql_lift"]),
    (
        "writers and engines",
        ["sql"],
    ),
    ("checker", ["_context", "engine", "_engine_settings", "_builtin"]),
    (
        "conditions",
        ["observation", "counterexample", "conditions", "_quarantine", "_text_conditions"],
    ),
    (
        "report",
        [
            "routes",
            "_margin_input",
            "_proposal",
            "report",
            "_verdict",
            "report_json",
            "substrait_export",
            "_substrait_shims",
            "_substrait_ranges",
        ],
    ),
    ("transform", ["proposers", "contracts"]),
    (
        "incremental",
        [
            "_state",
            "_retention",
            "_exact_sum",
            "_linear",
            "_semi",
            "_touched",
            "_joins",
            "_needs",
            "_lineage",
            "incremental",
            "_store_checks",
            "_refresh_checks",
        ],
    ),
    ("io", ["io"]),
    ("nodes", ["steps", "nodes", "sql_model", "partition", "asof"]),
    ("integrations", ["odcs", "openlineage"]),
    (
        "public",
        ["cli", "testing", "pytest_plugin", "display", "engines", "errors", "types", "sverify"],
    ),
]


def _layer_of() -> dict[str, int]:
    return {name: i for i, (_, names) in enumerate(LAYERS) for name in names}


def _modules() -> dict[str, Path]:
    mods = {}
    for p in SRC.rglob("*.py"):
        parts = list(p.relative_to(SRC.parent).with_suffix("").parts)
        if parts[-1] == "__init__":
            parts.pop()
        mods[".".join(parts)] = p
    return mods


MODULES = _modules()


def _unit(module: str) -> str:
    """The `LAYERS` name a module belongs to."""
    if module == "sverify":
        return "sverify"
    return module.split(".")[1]


def _targets(module: str, node: ast.Import | ast.ImportFrom) -> list[str]:
    if isinstance(node, ast.Import):
        names = [a.name for a in node.names]
    else:
        base = module.split(".")
        if node.level:
            is_pkg = MODULES[module].name == "__init__.py"
            base = base[: len(base) - node.level + (1 if is_pkg else 0)]
            target = ".".join(base + ([node.module] if node.module else []))
        else:
            target = node.module or ""
        names = [f"{target}.{a.name}" for a in node.names]
    out = []
    for name in names:
        if not (name == "sverify" or name.startswith("sverify.")):
            continue
        while name not in MODULES and "." in name:
            name = name.rsplit(".", 1)[0]
        out.append(name)
    return out


def _imports() -> list[tuple[str, str, int, bool]]:
    """Every import of a sverify module by another: (from, to, line, inside a function)."""
    edges = []

    def walk(module: str, node: ast.AST, in_function: bool) -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.If) and "TYPE_CHECKING" in ast.unparse(child.test):
                for c in child.orelse:
                    walk(module, c, in_function)
                continue
            if isinstance(child, ast.Import | ast.ImportFrom):
                for target in _targets(module, child):
                    if target != module:
                        edges.append((module, target, child.lineno, in_function))
            walk(
                module,
                child,
                in_function or isinstance(child, ast.FunctionDef | ast.AsyncFunctionDef),
            )

    for module, path in MODULES.items():
        walk(module, ast.parse(path.read_text(encoding="utf-8")), False)
    return edges


IMPORTS = _imports()


def _where(module: str, line: int) -> str:
    return f"{MODULES[module].relative_to(SRC.parent)}:{line}"


def test_every_module_has_a_layer():
    layer = _layer_of()
    assert len(layer) == sum(len(names) for _, names in LAYERS), "a name is listed twice"
    unplaced = sorted({_unit(m) for m in MODULES} - set(layer))
    assert not unplaced, f"add these to a layer in LAYERS: {unplaced}"
    gone = sorted(set(layer) - {_unit(m) for m in MODULES})
    assert not gone, f"LAYERS names modules that do not exist: {gone}"


def test_imports_go_down():
    layer = _layer_of()
    up = [
        f"{_where(a, line)}: {a} ({LAYERS[layer[_unit(a)]][0]}) imports {b} "
        f"({LAYERS[layer[_unit(b)]][0]})"
        for a, b, line, _ in IMPORTS
        if layer[_unit(b)] > layer[_unit(a)]
    ]
    assert not up, "imports against the order of LAYERS:\n" + "\n".join(up)


def test_no_cycles():
    graph: dict[str, set[str]] = {}
    for a, b, _, _ in IMPORTS:
        if a.startswith(b + "."):
            continue  # a package's module reads its own `__init__`
        graph.setdefault(a, set()).add(b)
    cycles = []
    state: dict[str, int] = {}
    stack: list[str] = []

    def visit(m: str) -> None:
        state[m] = 1
        stack.append(m)
        for n in sorted(graph.get(m, ())):
            if state.get(n) == 1:
                cycles.append(" -> ".join([*stack[stack.index(n) :], n]))
            elif n not in state:
                visit(n)
        stack.pop()
        state[m] = 2

    for m in sorted(graph):
        if m not in state:
            visit(m)
    assert not cycles, "import cycles:\n" + "\n".join(cycles)


@needs_repo
def test_the_page_lists_the_layers():
    """docs/layers.md's table names the modules of `LAYERS`, in its order (#3546)."""
    page = (ROOT / "docs" / "layers.md").read_text(encoding="utf-8")
    lines = page.splitlines()
    start = lines.index("| Layer | Modules | Job |") + 2
    rows = []
    for line in lines[start:]:
        if not line.startswith("|"):
            break
        rows.append(line.split("|"))
    table = [(cells[1].strip(), re.findall(r"`([^`]+)`", cells[2])) for cells in rows]
    assert table == LAYERS

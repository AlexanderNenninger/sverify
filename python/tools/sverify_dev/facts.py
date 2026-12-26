"""Engine facts (`engines/<engine>/facts/*.json`): what each engine
does, one finding per document, with the checks that support it.

Maintainer tooling (`sverify_dev`): not in the wheel, and not part of sverify's
API.

Each document follows `engines/fact.schema.json`: the engine and its
exact version, what the engine does, what the reference semantics does, a
status, and its provenance (when it was checked, how, by what, and the
evidence: links at a tag or commit, ledgers, probes, SQL repros).

A fact's `options` names the items of the characterization checklist
(`engines/areas.json`) it settles, and its `rows` the rows of the
engine choice tables it settles: a function group of `core/Sverify/Core/Functions.lean`
(`groups`), one of the group's options and the types it was checked at. Its
`evidence` is the strongest kind of check in its provenance: `docs` <
`source` < `engine_test` < `probe` < `fuzz` < `proof`. The documents are the record; there
is no generated overview. The command

    uv run python -m sverify_dev.facts

checks them (`tests/test_facts.py` runs the same check), and

    uv run python -m sverify_dev.facts --coverage polars

lists, per row (group × option × type), the engine's facts that settle it
with their evidence, or `missing`, then per area and item of the checklist
as a rollup. `--strict` checks every engine in one run and exits non-zero,
listing what is missing, when one has a missing row or an uncovered item
(gate #746; the `ledger` job of CI runs it). `UNGATED` names the engines left
out, each with its ruling: the Fabric Warehouse records facts before it has a
profile (F370).
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[3]
ROOT = REPO / "engines"
SCHEMA = ROOT / "fact.schema.json"
AREAS = ROOT / "areas.json"
FUNCTIONS = REPO / "core" / "Sverify" / "Core" / "Functions.lean"
TRANSFER = ROOT / "Sverify" / "Engines" / "Transfer.lean"

#: The kinds of evidence, weakest first.
EVIDENCE = ("docs", "source", "engine_test", "probe", "fuzz", "proof")
#: The evidence each provenance method gives. An engine's own test with an
#: expected result (DuckDB's sqllogictests, Polars's unit tests), read or
#: replayed (`sverify_dev.slt`), pins the intended behaviour on its input; a
#: hand-written repro runs the engine on chosen inputs, as a probe does.
METHOD_EVIDENCE = {
    "docs": "docs",
    "source-reading": "source",
    "engine-test": "engine_test",
    "replay": "engine_test",
    "probe": "probe",
    "manual-repro": "probe",
    "fuzz": "fuzz",
    "proof": "proof",
}

_INTS = ("i8", "i16", "i32", "i64")
_FLOATS = ("fp32", "fp64")
#: The types a group's functions take, by group or by the group's family
#: (`int.` for every `int.*` group). A group not listed takes `any`.
GROUP_TYPES: dict[str, tuple[str, ...]] = {
    "int.": _INTS,
    "dec.": ("decimal",),
    "fp.": _FLOATS,
    "cmp": _FLOATS,
    "str.": ("string",),
    "time.": ("date", "time", "timestamp", "timestamp_tz"),
    "list.": ("list",),
    "agg.isum": _INTS,
    "agg.fsum": _FLOATS,
    "agg.var": ("i64", "fp64", "decimal"),
    "agg.stat": ("i64", "fp64", "decimal"),
    "agg.order": (*_FLOATS, "list"),
    "rel.sort": (*_FLOATS, "list"),
    "agg.quant": ("i64", "fp64", "decimal"),
    # A decimal to a smaller scale, and a double to a decimal (ruling 278).
    "cast.dec": ("decimal", "fp64"),
}
#: Options that only bear on some types: a row takes the group's types that
#: the option's list also has.
OPTION_TYPES: dict[str, tuple[str, ...]] = {
    **dict.fromkeys(
        ("nan_equality", "nan_order", "nan_kind", "nan_creation", "zero_sign", "float_overflow"),
        _FLOATS,
    ),
    "fp32": ("fp32",),
    "list_null_order": ("list",),
    "decimal_rescale": ("decimal", "fp64"),
    "date_range": ("date", "timestamp", "timestamp_tz"),
    "time_interval_months": ("time",),
}
#: The group of a row at an option no function group takes (`null_order`),
#: and of `RELATION_OPTIONS`.
NO_GROUP = "-"
#: Options of relations or casts as well as of function groups: `tie_order`
#: is also the order of a sort's ties, `float_to_int` a cast's conversion
#: (and `floor`, `ceil` and `round` where they return a `BIGINT`, D40).
RELATION_OPTIONS = ("tie_order", "float_to_int")

Fact = dict[str, Any]


def _facts_dirs(root: Path = ROOT) -> dict[str, Path]:
    """Each engine's `facts/` folder, by engine (`engines/<engine>/facts/`)."""
    return {p.parent.name: p for p in sorted(root.glob("*/facts")) if p.is_dir()}


def facts_dir(engine: str, root: Path = ROOT) -> Path:
    """Where `engine`'s facts are: its engine package's `facts/` folder."""
    return root / engine / "facts"


def engines(root: Path = ROOT) -> list[str]:
    """The engines with a `facts/` folder."""
    return list(_facts_dirs(root))


#: The engines gate #746 leaves out, each with the ruling that lets it: an
#: engine without a Lean profile yet, whose facts have no choice table to
#: settle. Every other engine is gated; the entry goes once its profile lands.
UNGATED = {"fabric": "F370"}


def gated(root: Path = ROOT) -> list[str]:
    """The engines gate #746 covers: every engine but `UNGATED`."""
    return [e for e in engines(root) if e not in UNGATED]


def load(root: Path = ROOT) -> dict[Path, Fact]:
    """Every fact document, by path."""
    paths = sorted(p for d in _facts_dirs(root).values() for p in d.glob("*.json"))
    return {p: json.loads(p.read_text()) for p in paths}


def checklist(root: Path = ROOT) -> dict[str, list[str]]:
    """The checklist's item ids, by area, in order."""
    areas = json.loads((root / AREAS.name).read_text())["areas"]
    return {a["id"]: [i["id"] for i in a["items"]] for a in areas}


def groups(functions: Path = FUNCTIONS) -> dict[str, list[str]]:
    """Each function group's options: `Functions.groups` of `Functions.lean`
    (`substrait-check --options` prints the same), read from the source so no
    Lean build is needed."""
    text = functions.read_text(encoding="utf-8")
    block = text[text.index("def groups") :]
    block = block[: block.index("\n\n")]
    found = {
        g: re.findall(r'"([a-z0-9_]+)"', opts)
        for g, opts in re.findall(r'\("([a-z0-9.]+)", \[([^\]]*)\]\)', block)
    }
    if not found:
        raise ValueError(f"no groups in {functions}")
    return found


def types_of(group: str, option: str) -> tuple[str, ...]:
    """The types of the row (`group`, `option`)."""
    family = next(
        (t for g, t in GROUP_TYPES.items() if g == group or (g[-1] == "." and group.startswith(g))),
        None,
    )
    narrow = OPTION_TYPES.get(option)
    if family is None:
        return narrow or ("any",)
    if narrow is None:
        return family
    return tuple(t for t in family if t in narrow) or family


def sort_options(transfer: Path = TRANSFER) -> dict[str, list[str]]:
    """The options of a sort key's order, by group: `sortKeyOptions` of `Transfer.lean`,
    read from the source as `groups` is."""
    text = transfer.read_text(encoding="utf-8")
    block = text[text.index("def sortKeyOptions") :]
    found: dict[str, list[str]] = {}
    for g, o in re.findall(
        r'\("([a-z0-9.]+)", "([a-z0-9_]+)", \[\]\)', block[: block.index("\n\n")]
    ):
        found.setdefault(g, []).append(o)
    if not found:
        raise ValueError(f"no sort key options in {transfer}")
    return found


Row = tuple[str, str, str]


def rows(root: Path = ROOT, functions: Path = FUNCTIONS) -> list[Row]:
    """The rows of the engine choice tables, (group, option, type): every
    group's options at its types, a sort key's (`sort_options`), then the
    checklist's options no group takes and `RELATION_OPTIONS`, under `NO_GROUP`."""
    by_group = groups(functions) | sort_options()
    found = [(g, o, t) for g, opts in by_group.items() for o in opts for t in types_of(g, o)]
    grouped = {o for opts in by_group.values() for o in opts}
    areas = json.loads((root / AREAS.name).read_text())["areas"]
    for area in areas:
        for item in area["items"]:
            if item["kind"] == "option" and (
                item["id"] not in grouped or item["id"] in RELATION_OPTIONS
            ):
                found += [(NO_GROUP, item["id"], t) for t in types_of(NO_GROUP, item["id"])]
    return found


def evidence_of(fact: Fact) -> str:
    """The strongest evidence of `fact`'s provenance."""
    levels = [METHOD_EVIDENCE[c["method"]] for c in fact["provenance"]]
    return max(levels, key=EVIDENCE.index)


def validate(docs: dict[Path, Fact], root: Path = ROOT, functions: Path = FUNCTIONS) -> list[str]:
    """What is wrong with the documents: the schema, the file names, ids that
    repeat, checklist items and rows that do not exist, an `evidence` level
    other than the provenance's strongest, and references to files, probes or
    facts that do not exist."""
    # Imported here, and without `rfc3987_syntax`: `jsonschema` imports that optional
    # package for its `format` checks, compiling its grammars (0.4 s), and the schema
    # has no `format` and the validator no format checker.
    if "jsonschema" not in sys.modules and "rfc3987_syntax" not in sys.modules:
        sys.modules["rfc3987_syntax"] = None  # type: ignore[assignment]
        try:
            import jsonschema
        finally:
            del sys.modules["rfc3987_syntax"]
    import jsonschema

    validator = jsonschema.Draft202012Validator(json.loads((root / SCHEMA.name).read_text()))
    repo = root.parent
    problems: list[str] = []
    items = [i for area in checklist(root).values() for i in area]
    item_set = set(items)
    table_rows = set(rows(root, functions))
    table = {(g, o) for g, o, _ in table_rows}
    problems += [
        f"{AREAS.name}: item {i} repeats" for i in sorted(set(items)) if items.count(i) > 1
    ]
    ids = {str(f.get("id")) for f in docs.values()}
    # A fact named in prose (`duckdb-R2`) or a group of them (`duckdb-R15`
    # for `duckdb-R15-…`): every id and each of its dash-separated prefixes.
    named_ids = {i[:k] for i in ids for k in range(len(i) + 1) if k == len(i) or i[k] == "-"}
    fact_name = re.compile(rf"\b(?:{'|'.join(engines(root))})-[A-Z][A-Za-z0-9-]*[A-Za-z0-9]")
    # Each probe file's constructs, read once: many facts cite the same file.
    probes: dict[Path, set[str]] = {}
    seen: set[str] = set()
    for path, f in docs.items():
        where = path.relative_to(repo).as_posix()
        errors = sorted(validator.iter_errors(f), key=lambda e: list(e.path))
        problems += [f"{where}: {'/'.join(map(str, e.path))}: {e.message}" for e in errors]
        if errors:
            continue
        if f["id"] in seen:
            problems.append(f"{where}: id {f['id']} repeats")
        seen.add(f["id"])
        if path.name != f"{f['id']}.json":
            problems.append(f"{where}: the file is not named after its id {f['id']}")
        for item in f.get("options", []):
            if item not in item_set:
                problems.append(f"{where}: {item!r} is not an item of {AREAS.name}")
        if f["evidence"] != evidence_of(f):
            problems.append(
                f"{where}: evidence is {f['evidence']!r}; its provenance's strongest is "
                f"{evidence_of(f)!r}"
            )
        named = [
            (r.get("group", NO_GROUP), r["option"], t)
            for r in f.get("rows", [])
            for t in r["types"]
        ]
        problems += [
            f"{where}: rows name {g} × {o} × {t} twice"
            for g, o, t in sorted(set(named))
            if named.count((g, o, t)) > 1
        ]
        for row in f.get("rows", []):
            group = row.get("group", NO_GROUP)
            name = f"{group} × {row['option']}"
            if (group, row["option"]) not in table:
                problems.append(f"{where}: {name} is not a row of the choice tables")
                continue
            for t in row["types"]:
                if (group, row["option"], t) not in table_rows:
                    problems.append(
                        f"{where}: {name} has no type {t!r}; its types are "
                        f"{', '.join(types_of(group, row['option']))}"
                    )
            level = row.get("evidence", f["evidence"])
            if EVIDENCE.index(level) > EVIDENCE.index(f["evidence"]):
                problems.append(f"{where}: {name}'s evidence {level!r} is stronger than the fact's")
            if row["option"] in item_set and row["option"] not in f.get("options", []):
                problems.append(f"{where}: rows name {row['option']!r}, which options lack")
        engine = path.parent.parent.name
        if f["engine"] != engine or not f["id"].startswith(f"{engine}-"):
            problems.append(f"{where}: engine and id must start with the folder's {engine!r}")
        linked = [*f.get("supersedes", [])]
        if "superseded_by" in f:
            linked.append(f["superseded_by"])
        for other in linked:
            if other not in ids:
                problems.append(f"{where}: no fact {other}")
        for check in f["provenance"]:
            for e in check.get("evidence", []):
                if "file" not in e:
                    continue
                target = repo / e["file"]
                if not target.is_file():
                    problems.append(f"{where}: no file {e['file']}")
                elif "probe" in e:
                    if target not in probes:
                        probes[target] = {
                            p["construct"] for p in json.loads(target.read_text())["probes"]
                        }
                    if e["probe"] not in probes[target]:
                        problems.append(f"{where}: {e['file']} has no probe {e['probe']!r}")
        # Prose that names another fact (`duckdb-R2`) names one that exists,
        # or a group of them (`duckdb-R15` for `duckdb-R15-…`).
        text = json.dumps([f.get("description"), f.get("reference"), f["provenance"]])
        for name in fact_name.findall(text):
            if name not in named_ids:
                problems.append(f"{where}: names {name}, which is not a fact")
    return problems


#: Each issue a row of an engine's profile names as tracking its proof, with its state on
#: GitHub. The `Generated files` workflow rewrites it on main after every merge
#: (`--tracking`, the one step that calls GitHub); the tests read it offline.
TRACKING = ROOT / "tracking-issues.json"


def cited_issues() -> set[int]:
    """The issues the profiles' rows name as tracking the proof of their evidence
    (`issue`) or of their reruns (`rerun_issue`), from the snapshot of Lean's tables."""
    from sverify import _lean_tables

    def walk(x: Any) -> set[int]:
        if isinstance(x, dict):
            own = {v for k, v in x.items() if k in ("issue", "rerun_issue") and isinstance(v, int)}
            return own.union(*map(walk, x.values()))
        if isinstance(x, list):
            return set().union(*map(walk, x))
        return set()

    return walk(_lean_tables.export("options"))


def tracking(issues: set[int]) -> dict[str, dict[str, str]]:
    """Each issue's state (`open`, `closed`) and title, from GitHub through `gh`."""
    out = {}
    for n in sorted(issues):
        view = subprocess.run(
            ["gh", "issue", "view", str(n), "--json", "state,title"],
            capture_output=True,
            text=True,
            check=True,
            timeout=60,
        )
        d = json.loads(view.stdout)
        out[str(n)] = {"state": d["state"].lower(), "title": d["title"]}
    return out


Key = tuple[str | None, str]
# The statuses that ask nothing of a row: the engine gives the reference, or did not.
SETTLED = ("no-finding", "fixed")

# A rerun table's entry (`Profile.<engine>.reruns`): its group, its option and its facts,
# written `rerunExactOn (some "g") "o" [ids]` or `(some "g", "o", stmt, .proved "T" [ids])`.
_RERUN = re.compile(
    r'(?:\(?none\)?|\(?some "(?P<group>[^"]+)"\)?),?\s*"(?P<option>[a-z0-9_]+)"[^\[]*'
    r"\[(?P<ids>[^\]]*)\]"
)


def citations(engine: str, root: Path = ROOT) -> tuple[dict[Key, set[str]], dict[Key, set[str]]]:
    """The facts each row of `engine`'s profile cites: its observation rows', with their
    reruns' (the snapshot of Lean's tables, `sverify._lean_tables`), and its rerun table's
    (`Profile.<engine>.reruns` in its `Tables.lean`, which no export carries). Empty for an
    engine without a profile."""
    from sverify import _lean_tables

    def ids(row: dict[str, Any]) -> set[str]:
        ev = row.get("evidence") or {}
        return {*row.get("rerun_facts", []), *ev.get("facts", []), *ev.get("tested", []),
                *ev.get("probed", [])}  # fmt: skip

    obs = {
        (r["group"], r["option"]): ids(r["row"])
        for r in _lean_tables.export("options")["observations"].get(engine, [])
    }
    reruns: dict[Key, set[str]] = {}
    for tables in (root / engine / "Sverify").glob("*/Tables.lean"):
        text = tables.read_text()
        start = text.find(f"def Profile.{engine}.reruns")
        block = text[start : text.find("\n\n", start)] if start >= 0 else ""
        for m in _RERUN.finditer(block):
            reruns.setdefault((m["group"], m["option"]), set()).update(
                re.findall(r'"([^"]+)"', m["ids"])
            )
    return obs, reruns


def row_of(table: dict[Key, set[str]], group: str | None, option: str) -> Key | None:
    """The row that holds at `group` and `option`: the group's own, else the option's."""
    return next((k for k in ((group, option), (None, option)) if k in table), None)


def probed_versions(engine: str) -> list[str]:
    """The versions an engine's profile was probed at, the table's first (#3619); empty for
    an engine without a profile. A fact is checked at one of them."""
    from sverify import _lean_tables

    return _lean_tables.export("options")["profiles"].get(engine, {}).get("versions") or []


def profile_problems(docs: dict[Path, Fact], root: Path = ROOT) -> list[str]:
    """Where a fact's `rows` and its profile's rows disagree. The profile's rows are the
    record (#3608): a fact at the table's version that names a row the observation table
    holds is one that row cites. Each fact was checked at a version its profile was
    probed at (#3619). Of the facts that name rows, one is `open` exactly when none of
    them cites it (#3609, #3610): `no-finding` and `fixed` claim nothing a row must act
    on, and are either."""
    repo = root.parent
    problems: list[str] = []
    tables = {}
    for path, f in sorted(docs.items()):
        engine = path.parent.parent.name
        versions = probed_versions(engine)
        if "superseded_by" in f:
            continue
        if versions and f["engine_version"] not in versions:
            problems.append(
                f"{path.relative_to(repo).as_posix()}: engine_version {f['engine_version']!r}; "
                f"the profile was probed at {', '.join(versions)}"
            )
        if not f.get("rows"):
            continue
        if engine not in tables:
            tables[engine] = citations(engine, root)
        obs, reruns = tables[engine]
        if not obs:
            continue
        where = path.relative_to(repo).as_posix()
        cited = False
        for row in f["rows"]:
            group, option = row.get("group"), row["option"]
            o, r = row_of(obs, group, option), row_of(reruns, group, option)
            # A tested row cites facts at its table's version only (`tests/test_functions.py`):
            # a fact of a later release it was also probed at need not be cited.
            if o is not None and f["id"] not in obs[o] and f["engine_version"] == versions[0]:
                problems.append(
                    f"{where}: names {group or NO_GROUP} × {option}, whose row cites it not"
                )
            cited = (
                cited
                or (o is not None and f["id"] in obs[o])
                or (r is not None and f["id"] in reruns[r])
            )
        if cited and f["status"] == "open":
            problems.append(f"{where}: open, but a row of its profile cites it")
        if not cited and f["status"] not in ("open", *SETTLED):
            problems.append(f"{where}: {f['status']}, and none of its rows cites it")
    return problems


def superseded_citations(docs: dict[Path, Fact], root: Path = ROOT) -> list[str]:
    """Where a Lean source cites a fact that a later one supersedes (#3601): a choice
    row, an observation row, a rerun, a rendering or a lowering entry. A row resting on
    such a fact says nothing of the version its successor found different, so it cites
    the successor, or a fact that still holds, instead. Citing it stays right only for a
    profile not probed at the successor's version: the table rests on the old one."""
    repo = root.parent
    byid = {f["id"]: f for f in docs.values()}
    stale = {
        i: f["superseded_by"]
        for i, f in byid.items()
        if "superseded_by" in f
        and byid.get(f["superseded_by"], {}).get("engine_version") in probed_versions(f["engine"])
    }
    if not stale:
        return []
    quoted = [a for i in sorted(stale) for a in ("-e", f'"{i}"')]
    found = subprocess.run(
        ["git", "grep", "-n", "-o", "-F", *quoted, "--", "*.lean"],
        cwd=repo, capture_output=True, text=True, check=False,
    ).stdout.splitlines()  # fmt: skip
    return [
        f"{name}:{n}: cites {i}, superseded by {stale[i]}"
        for name, n, i in (hit.replace('"', "").split(":", 2) for hit in found)
    ]


#: The statuses that claim the profile, a writer or a setting acts on the fact.
DECISIONS = ("decided", "shimmed", "workaround", "deviation")

#: Where a fact counts as acted on: a Lean or Python source, the snapshot of Lean's
#: tables (which carries the rows' citations), or an upstream bug that reports it. Not
#: the facts, their replays or the docs.
USES = ("*.lean", "*.py", "python/src/sverify/_lean_tables/*.json", "docs/upstream/bugs/*.json")
#: A fact's id as it appears in a source (POSIX ERE, for `git grep`).
_ID = "[a-z]+-[A-Za-z0-9_.-]*[A-Za-z0-9]"


def uncited_decisions(docs: dict[Path, Fact], root: Path = ROOT) -> list[str]:
    """The facts whose status claims a decision but that nothing acts on (#3610): no
    row, writer, setting, test or upstream report names them, only the facts and the
    docs. Such a fact is either stale, or the code that acts on it doesn't say so."""
    repo = root.parent
    claims = {
        f["id"]: path
        for path, f in docs.items()
        if f["status"] in DECISIONS and "superseded_by" not in f
    }
    if not claims:
        return []
    # Every id-shaped word of the sources, in one `git grep`: a quarter of the time
    # reading them in Python takes.
    cited = set(
        subprocess.run(
            ["git", "grep", "-h", "-o", "-I", "-E", _ID, "--", *USES, ":!*/replay/*"],
            cwd=repo, capture_output=True, text=True, check=False,
        ).stdout.split()
    )  # fmt: skip
    return [
        f"{path.relative_to(repo).as_posix()}: {i} is {docs[path]['status']}, "
        "but no row or source cites it"
        for i, path in sorted(claims.items())
        if i not in cited
    ]


Coverage = dict[str, dict[str, list[str]]]


def coverage(docs: dict[Path, Fact], engine: str, root: Path = ROOT) -> Coverage:
    """Per area and item of the checklist, the ids of `engine`'s current facts
    (not superseded) that settle it; an empty list is a missing item."""
    found = {area: {i: [] for i in items} for area, items in checklist(root).items()}
    where = {i: area for area, items in found.items() for i in items}
    for f in docs.values():
        if f.get("engine") != engine or "superseded_by" in f:
            continue
        for item in f.get("options", []):
            if item in where:
                found[where[item]][item].append(f["id"])
    return found


RowCoverage = dict[Row, list[tuple[str, str]]]


def row_coverage(
    docs: dict[Path, Fact], engine: str, root: Path = ROOT, functions: Path = FUNCTIONS
) -> RowCoverage:
    """Per row (group, option, type), `engine`'s current facts that settle it,
    as (id, evidence): the row entry's own `evidence`, else the fact's. An
    empty list is a missing row."""
    found: RowCoverage = {r: [] for r in rows(root, functions)}
    for f in docs.values():
        if f.get("engine") != engine or "superseded_by" in f:
            continue
        for row in f.get("rows", []):
            for t in row["types"]:
                key = (row.get("group", NO_GROUP), row["option"], t)
                if key in found:
                    found[key].append((f["id"], row.get("evidence", f.get("evidence", "?"))))
    return found


def strongest(facts_: list[tuple[str, str]]) -> str:
    """The strongest evidence among a row's facts, `missing` for none."""
    levels = [e for _, e in facts_ if e in EVIDENCE]
    return max(levels, key=EVIDENCE.index) if levels else "missing"


def row_report(found: RowCoverage, root: Path = ROOT) -> str:
    """`row_coverage`'s result as text: per group and option, each type's
    facts with their evidence, then counts per area and per evidence."""
    lines = []
    by_pair: dict[tuple[str, str], list[str]] = {}
    for (g, o, t), fs in found.items():
        settled = ", ".join(f"{i} ({e})" for i, e in fs) or "missing"
        by_pair.setdefault((g, o), []).append(f"{t}: {settled}")
    for (g, o), cells in by_pair.items():
        lines.append(f"{g} × {o}")
        lines += [f"  {c}" for c in cells]
    area_of = {i: a for a, items in checklist(root).items() for i in items}
    per_area: dict[str, list[int]] = {}
    for (_, o, _), fs in found.items():
        counts = per_area.setdefault(area_of.get(o, "(not on the checklist)"), [0, 0])
        counts[0] += bool(fs)
        counts[1] += 1
    lines.append("rows by area: " + ", ".join(f"{a} {c}/{n}" for a, (c, n) in per_area.items()))
    levels = [strongest(fs) for fs in found.values()]
    lines.append(
        "rows by strongest evidence: "
        + ", ".join(f"{e} {levels.count(e)}" for e in (*EVIDENCE, "missing"))
    )
    covered = sum(1 for fs in found.values() if fs)
    lines.append(f"{covered}/{len(found)} rows settled")
    return "\n".join(lines)


def report(found: Coverage) -> str:
    """`coverage`'s result as text: one line per item, then the counts."""
    lines = []
    for area, items in found.items():
        covered = sum(1 for ids in items.values() if ids)
        lines.append(f"{area} ({covered}/{len(items)})")
        lines += [f"  {i}: {', '.join(ids) or 'missing'}" for i, ids in items.items()]
    total = sum(len(items) for items in found.values())
    covered = sum(1 for items in found.values() for ids in items.values() if ids)
    gaps = [a for a, items in found.items() if not all(items.values())]
    lines.append(f"{covered}/{total} items covered; gaps in: {', '.join(gaps) or 'none'}")
    return "\n".join(lines)


def gaps(docs: dict[Path, Fact], engine: str, root: Path = ROOT) -> list[str]:
    """What `engine` lacks of gate #746: its missing rows, then its uncovered
    checklist items, one line each; empty when the engine is complete."""
    missing = [
        f"{engine}: row {g} × {o} at {t} has no fact"
        for (g, o, t), fs in row_coverage(docs, engine, root).items()
        if not fs
    ]
    return missing + [
        f"{engine}: item {i} ({area}) has no fact"
        for area, items in coverage(docs, engine, root).items()
        for i, ids in items.items()
        if not ids
    ]


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--coverage", metavar="ENGINE", help="list the checklist's coverage")
    parser.add_argument(
        "--strict",
        action="store_true",
        help="exit non-zero when an engine has a missing row or an uncovered item",
    )
    parser.add_argument(
        "--tracking", action="store_true", help=f"rewrite {TRACKING.name} from GitHub"
    )
    args = parser.parse_args(argv)
    if args.tracking:
        text = json.dumps(tracking(cited_issues()), indent=1, sort_keys=True, ensure_ascii=False)
        TRACKING.write_text(text + "\n", encoding="utf-8")
        print(f"wrote {TRACKING}")
        return
    docs = load()
    problems = (
        validate(docs)
        + profile_problems(docs)
        + superseded_citations(docs)
        + uncited_decisions(docs)
    )
    if problems:
        sys.exit("\n".join(problems))
    if args.strict:
        found = [g for e in gated() for g in gaps(docs, e)]
        if found:
            sys.exit("\n".join(found))
        print(f"{len(docs)} facts, well-formed; every gated engine settles every row and item")
        return
    if args.coverage:
        if args.coverage not in engines():
            sys.exit(f"no engine {args.coverage!r}; the engines are {', '.join(engines())}")
        print(row_report(row_coverage(docs, args.coverage)))
        print()
        print(report(coverage(docs, args.coverage)))
        return
    print(f"{len(docs)} facts, well-formed")


if __name__ == "__main__":
    main()

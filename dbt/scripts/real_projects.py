"""Check real public dbt projects with sverify-dbt on DuckDB (#177): what
they need that sverify-dbt cannot read yet.

Maintainers' tooling, like `measure.py` (not in the wheel). Each project is
fetched at a pinned commit into a directory of its own (never vendored) and
prepared to run on dbt-duckdb, without a fork:

* its SQL, where it is another warehouse's, is rewritten to DuckDB's with
  SQLGlot (`rewrite`): each model file whose Jinja is expressions only, the
  Jinja kept as it is;
* the models that need the warehouse itself (Snowflake streams, dynamic
  tables, account usage) are dropped, as `Project.drop` lists;
* its sources get data: the project's seeds, TPC-H from DuckDB's `tpch`
  extension, or small synthetic tables made from the source definitions and
  the columns the models read (`synthesize`), which the summary says.

Then `dbt seed` (for a project on its seeds), `dbt build` (failures
recorded, not fatal), `dbt compile` and
`dbt docs generate`, and `sverify-dbt check --format json --fail-on never`.
`summary` writes the counts and the refusal reasons grouped by feature as
markdown. The `dbt-real` workflow runs it on GitHub, started by hand.

`--as-written` checks the project in the dialect it is written in instead
(`as_written`): sverify-dbt reads the SQL that dbt's own adapter compiles, without an
account. The build on DuckDB still runs first, for the types of the columns.

    uv run python scripts/real_projects.py run cagov --out out/
    uv run python scripts/real_projects.py run cagov --as-written --out out/
    uv run python scripts/real_projects.py summary out/cagov.json
    uv run python scripts/real_projects.py rates out/*.json
    uv run python scripts/real_projects.py --list
"""

from __future__ import annotations

import argparse
import collections
import json
import re
import shutil
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass, field
from importlib.metadata import version
from pathlib import Path
from typing import Any

import duckdb
import yaml

from sverify_dbt.replay import Source, _dbt, extract, normalize


@dataclass(frozen=True)
class Project:
    source: Source
    dialect: str | None
    """SQLGlot's name for the dialect its models are written in; None for DuckDB's."""
    data: str
    drop: tuple[str, ...] = ()
    """Model paths (globs under the project) that need the warehouse itself."""
    vars: dict[str, Any] = field(default_factory=dict)
    note: str = ""
    patch: tuple[tuple[str, str, str], ...] = ()
    """Edits to the project's configuration, as (file, old text, new text)."""
    stub: tuple[str, ...] = ()
    """Packages whose dispatched macros have no DuckDB or default version
    (Snowflake's constraint DDL, say): each gets an empty DuckDB version of
    our own, in the project's macros."""


PROJECTS: dict[str, Project] = {
    "cagov": Project(
        Source(
            "cagov",
            "https://github.com/cagov/data-infrastructure",
            "",
            "ad9afab055a2804d8f1dc1d7a8a62b07606189cf",
            "transform",
            "MIT",
        ),
        "snowflake",
        "synthetic",
        # Snowflake's account usage views, and geospatial joins DuckDB's
        # spatial extension would need.
        drop=("models/**/snowflake_cost_tracking", "models/**/geo_reference"),
        note="California's Office of Data and Innovation, on Snowflake",
    ),
    "snowflake-demo": Project(
        Source(
            "snowflake-demo",
            "https://github.com/sfc-gh-dflippo/snowflake-dbt-demo",
            "",
            "bf740e344236f6accfebcce9a923741afa9db22e",
            ".",
            "Apache-2.0",
        ),
        "snowflake",
        "tpch",
        # Query history, dynamic warehouses and Snowflake's own benchmarks.
        # Its singular test pins Snowflake's DDL from a macro at parse time.
        drop=("models/other", "tests/singular/test_ghost_key_and_integration_key_macros.sql"),
        stub=("dbt_constraints",),
        # DuckDB has no warehouses, masking policies or dynamic tables.
        patch=(
            ("dbt_project.yml", "{{ target.warehouse }}", "none"),
            ("dbt_project.yml", "{{ create_masking_policies() }}", ""),
            ("dbt_project.yml", "{{ create_staging_sources() }}", ""),
            ("dbt_project.yml", "{{ dynamic_table_refresh_hook() }}", ""),
            (
                "models/silver/run/order_facts_dynamic.sql",
                "materialized='dynamic_table',\n    snowflake_warehouse=target.warehouse,",
                "materialized='table',",
            ),
        ),
        note="Snowflake's dbt feature demo over TPC-H",
    ),
    "tuva": Project(
        Source(
            "tuva",
            "https://github.com/tuva-health/tuva-core",
            "",
            "599e953e10fba61352bfb6e7d64c2a9b58335fb1",
            "integration_tests",
            "Apache-2.0",
        ),
        None,
        "seeds",
        note="The Tuva Project, healthcare claims, on its synthetic seeds",
    ),
    # The classic project: its successor, dbt-labs/jaffle-shop, needs dbt 2.
    "jaffle_shop": Project(
        Source(
            "jaffle_shop",
            "https://github.com/dbt-labs/jaffle_shop",
            "",
            "fd7bfacae4f497ff044a6a0275268676bf1b64c3",
            ".",
            "Apache-2.0",
        ),
        None,
        "seeds",
        note="dbt Labs' classic example project, on its seeds",
    ),
    "hubspot": Project(
        Source(
            "hubspot",
            "https://github.com/fivetran/dbt_hubspot",
            "",
            "f8448af0eb72709e2cfb1c30445253ba77bbf987",
            "integration_tests",
            "Apache-2.0",
        ),
        None,
        "seeds",
        # The seeds load into the profile's schema, where the sources read.
        vars={"hubspot_schema": "main"},
        note="Fivetran's HubSpot models, on their integration seeds",
    ),
    "stripe": Project(
        Source(
            "stripe",
            "https://github.com/fivetran/dbt_stripe",
            "",
            "348c8954b5517995e3e0a90e21b7ab2fc59d3bf2",
            "integration_tests",
            "Apache-2.0",
        ),
        None,
        "seeds",
        vars={"stripe_schema": "main"},
        note="Fivetran's Stripe models, on their integration seeds",
    ),
    "mitodl": Project(
        Source(
            "mitodl",
            "https://github.com/mitodl/ol-data-platform",
            "",
            "267d46f654ffb554cfa0349685b706d2335d603f",
            "src/ol_dbt",
            "BSD-3-Clause",
        ),
        "trino",
        "synthetic",
        # BSD-3-Clause. Its ref() and source() overrides send every read on
        # DuckDB to `glue__…` views a local tool registers, names no manifest
        # has, which sverify-dbt refuses by design (#3170); without them the
        # models read their refs and sources, and show their own gaps.
        drop=("macros/override_source.sql", "macros/override_ref.sql"),
        note="MIT Open Learning's warehouse, on Trino",
    ),
    "nba": Project(
        Source(
            "nba",
            "https://github.com/matsonj/nba-monte-carlo",
            "",
            "7a69e1596652b3a7424fe615448a88ac418e27a8",
            "transform",
            "MIT",
        ),
        None,
        "synthetic",
        note="NBA season Monte Carlo simulation, on DuckDB",
    ),
    # AGPL-3.0: cloned at run time only; nothing of it is copied or patched here
    # beyond the DuckDB profile and the rewrite in the run's own directory.
    "calitp": Project(
        Source(
            "calitp",
            "https://github.com/cal-itp/data-infra",
            "",
            "546e3548a1b594b7f52728ce46311f2d45a0dc82",
            "warehouse",
            "AGPL-3.0",
        ),
        "bigquery",
        "synthetic",
        note="California's transit data warehouse (Cal-ITP), on BigQuery",
    ),
}


# -- the rewrite -------------------------------------------------------------------

_JINJA = re.compile(r"\{\{.*?\}\}|\{%.*?%\}|\{#.*?#\}", re.S)


def rewrite_sql(text: str, dialect: str) -> str | None:
    """A model file's SQL in DuckDB's dialect, or None where SQLGlot cannot
    rewrite it. Each Jinja expression stands in for an identifier while
    SQLGlot reads the SQL; a file with Jinja statements in its body (`if`,
    `for`) is left as it is."""
    import sqlglot

    head = ""
    # Leading statements and expressions (`config`, `set`) stay as they are.
    while m := re.match(r"\s*(\{\{.*?\}\}|\{%.*?%\}|\{#.*?#\})", text, re.S):
        head += m.group(0)
        text = text[m.end() :]
    if "{%" in text:
        return None
    spans: list[str] = []

    def hold(m: re.Match[str]) -> str:
        spans.append(m.group(0))
        return f"__sv_j{len(spans) - 1}__"

    sql = _JINJA.sub(hold, text)
    try:
        out = ";\n".join(sqlglot.transpile(sql, read=dialect, write="duckdb", pretty=True))
    except sqlglot.errors.SqlglotError:
        return None
    for i, span in enumerate(spans):
        if out.count(f"__sv_j{i}__") != 1:
            return None
        out = out.replace(f"__sv_j{i}__", span)
    return f"{head}\n{out}\n"


def rewrite(project: Path, dialect: str) -> dict[str, int]:
    """Rewrite the project's model files to DuckDB's SQL in place."""
    counts = collections.Counter()
    for path in sorted((project / "models").rglob("*.sql")):
        new = rewrite_sql(path.read_text(encoding="utf-8"), dialect)
        if new is None:
            counts["kept"] += 1
        else:
            path.write_text(new, encoding="utf-8")
            counts["rewritten"] += 1
    return dict(counts)


def drop(project: Path, globs: tuple[str, ...]) -> int:
    """Delete the files and directories the globs match; the files deleted."""
    n = 0
    for pattern in globs:
        for path in sorted(project.glob(pattern)):
            if path.is_dir():
                n += sum(1 for f in path.rglob("*") if f.is_file())
                shutil.rmtree(path)
            elif path.is_file():
                path.unlink()
                n += 1
    return n


# -- the data ----------------------------------------------------------------------


def _type(name: str, declared: str | None, dialect: str | None = None) -> str:
    """A synthetic column's DuckDB type: the declared one where SQLGlot reads
    it, else one its name suggests."""
    import sqlglot

    if declared:
        try:
            return sqlglot.exp.DataType.build(declared, dialect=dialect or "duckdb").sql("duckdb")
        except (sqlglot.errors.SqlglotError, ValueError):
            pass
    n = name.lower()
    if re.search(r"(^|_)(is|has)_|_flag$", n):
        return "BOOLEAN"
    if re.search(r"(_at|_time|timestamp)$", n):
        return "TIMESTAMP"
    if re.search(r"(date|_day|_month)$", n):
        return "DATE"
    if re.search(r"(amount|price|cost|credits|bytes|size|rate|total|value|count|num)", n):
        return "DOUBLE"
    return "VARCHAR"


def _value(ty: str) -> str:
    """A synthetic column's value in row `i`; NULL for nested types."""
    t = ty.upper()
    if t.endswith("]") or t.startswith(("STRUCT", "MAP", "UNION", "JSON")):
        return "NULL"
    if t.startswith(("BIGINT", "INT", "SMALLINT", "TINYINT", "HUGEINT", "UBIGINT")):
        return "i"
    if t.startswith(("DOUBLE", "FLOAT", "DECIMAL", "REAL", "NUMERIC")):
        return "i * 1.5"
    if t == "BOOLEAN":
        return "i % 2 = 1"
    if t.startswith("TIMESTAMP"):
        return "TIMESTAMP '2024-01-01' + to_hours(i)"
    if t == "DATE":
        return "DATE '2024-01-01' + i::INTEGER"
    if t.startswith(("VARCHAR", "TEXT", "STRING")):
        return "CAST(i AS VARCHAR)"
    return f"TRY_CAST(i AS {ty})"


def _columns_read(manifest: dict[str, Any]) -> dict[str, set[str]]:
    """The columns the models read of each source, by its unique id: those a
    query names through the source's alias, or unqualified where the source
    is the only table it reads."""
    import sqlglot

    by_relation: dict[str, str] = {}
    for uid, s in manifest["sources"].items():
        by_relation[s["identifier"].lower()] = uid
        if location := (s.get("meta") or {}).get("external_location"):
            path = location.format(identifier=s["identifier"], name=s["name"])
            by_relation[path.lower()] = uid
    out: dict[str, set[str]] = collections.defaultdict(set)
    for node in manifest["nodes"].values():
        sql = node.get("compiled_code")
        if node.get("resource_type") != "model" or not sql:
            continue
        try:
            trees = sqlglot.parse(sql, read="duckdb")
        except sqlglot.errors.SqlglotError:
            continue
        for tree in trees:
            if tree is None:
                continue
            # A CTE that is `select * from <source>` stands for the source.
            passes = dict(by_relation)
            for cte in tree.find_all(sqlglot.exp.CTE):
                body = cte.this
                if (
                    isinstance(body, sqlglot.exp.Select)
                    and body.is_star
                    and isinstance(
                        source := body.args.get("from_", body.args.get("from")), sqlglot.exp.From
                    )
                    and isinstance(source.this, sqlglot.exp.Table)
                    and (uid := by_relation.get(source.this.name.lower()))
                ):
                    passes[cte.alias.lower()] = uid
            for select in tree.find_all(sqlglot.exp.Select):
                tables = [t for t in select.find_all(sqlglot.exp.Table) if t.name]
                alias = {t.alias_or_name.lower(): passes.get(t.name.lower()) for t in tables}
                only = [u for u in alias.values() if u]
                for c in select.find_all(sqlglot.exp.Column):
                    if isinstance(c.this, sqlglot.exp.Star):
                        # `t.*` reads every column, and names none (#3181).
                        continue
                    uid = (
                        alias.get(c.table.lower())
                        if c.table
                        else (only[0] if len(only) == 1 and len(tables) == 1 else None)
                    )
                    if uid:
                        out[uid].add(c.name)
    return out


def synthesize(
    project: Path, dialect: str | None, rows: int = 20, *, made: dict[str, int]
) -> dict[str, Any]:
    """Small tables for the project's sources: the columns its source
    definitions declare and those its models read, typed by declaration or
    by name. Each source's database is a DuckDB file of its own, attached in
    the profile; a source dbt-duckdb reads from files (`external_location`)
    gets a file where none matches.

    `made` maps the sources this run already gave a table to its column
    count: such a table is made again when the models now read more of its
    columns (a model that looks its source up at compile time reads none
    before the table exists, #3192). The others are left as they are."""
    manifest = json.loads((project / "target" / "manifest.json").read_text(encoding="utf-8"))
    read = _columns_read(manifest)
    tables = 0
    columns = 0
    widened = 0
    failed: list[str] = []
    for uid, s in manifest["sources"].items():
        # One column per name, whatever its case.
        cols: dict[str, str | None] = {}
        seen: set[str] = set()
        declared = [(c, v.get("data_type") or None) for c, v in s.get("columns", {}).items()]
        for c, d in declared + [(c, None) for c in sorted(read.get(uid, ()))]:
            if c.lower() not in seen:
                seen.add(c.lower())
                cols[c] = d
        types = {c: _type(c, d, dialect) for c, d in (cols or {"id": "BIGINT"}).items()}
        defs = ", ".join(f'"{c}" {t}' for c, t in types.items())
        rows_sql = (
            f"SELECT {', '.join(_value(t) for t in types.values())}"
            f" FROM range(1, {rows + 1}) AS r(i)"
        )
        if uid in made and len(types) <= made[uid]:
            continue
        location = (s.get("meta") or {}).get("external_location")
        if location:
            path = project / location.format(identifier=s["identifier"], name=s["name"])
            if uid not in made and list(path.parent.glob(path.name)):
                continue
            target, con = path.with_name(path.name.replace("*", "synthetic")), duckdb.connect()
            target.parent.mkdir(parents=True, exist_ok=True)
            make = [
                f"CREATE TABLE t ({defs})",
                f"INSERT INTO t {rows_sql}",
                f"COPY t TO '{target}'",
            ]
        else:
            con = duckdb.connect(str(_database(project, s["database"])))
            schema = s["schema"]
            have = con.execute(
                "SELECT count(*) FROM information_schema.tables"
                " WHERE lower(table_schema) = lower(?) AND lower(table_name) = lower(?)",
                [schema, s["identifier"]],
            ).fetchone()
            if have and have[0] and uid not in made:
                con.close()
                continue
            table = f'"{schema}"."{s["identifier"]}"'
            make = [
                f'CREATE SCHEMA IF NOT EXISTS "{schema}"',
                f"CREATE OR REPLACE TABLE {table} ({defs})",
                f"INSERT INTO {table} {rows_sql}",
            ]
        try:
            for statement in make:
                con.execute(statement)
        except duckdb.Error as e:
            failed.append(f"{uid}: {str(e).splitlines()[0]}")
            continue
        finally:
            con.close()
        if uid in made:
            widened += 1
        else:
            tables += 1
        columns += len(types) - made.get(uid, 0)
        made[uid] = len(types)
    out: dict[str, Any] = {"tables": tables, "columns": columns, "rows_each": rows}
    if widened:
        out["widened"] = widened
    return {**out, "failed": failed}


def tpch(project: Path, database: str = "snowflake_sample_data", schema: str = "tpch_sf1") -> None:
    """TPC-H at scale factor 0.01 where the project reads Snowflake's sample
    database."""
    con = duckdb.connect(str(_database(project, database)))
    con.execute("INSTALL tpch; LOAD tpch")
    con.execute(f"CREATE SCHEMA IF NOT EXISTS {schema}")
    con.execute(f"CALL dbgen(sf = 0.01, schema = '{schema}')")
    con.close()


def _database(project: Path, name: str | None) -> Path:
    """The DuckDB file that plays database `name`: the profile's own for the
    target's, else one attached under that name."""
    main = project / "replay.duckdb"
    if not name or name.lower() in ("replay", "main"):
        return main
    path = project / f"{name.lower()}.duckdb"
    profile = project / "profiles.yml"
    config = yaml.safe_load(profile.read_text(encoding="utf-8"))
    output = next(iter(config.values()))["outputs"]["duckdb"]
    attach = output.setdefault("attach", [])
    # dbt-duckdb writes the alias into ATTACH as it is.
    alias = name.lower() if re.fullmatch(r"\w+", name) else f'"{name.lower()}"'
    if not any(a["alias"] == alias for a in attach):
        attach.append({"path": str(path), "alias": alias})
        profile.write_text(yaml.safe_dump(config), encoding="utf-8")
    return path


def _model_databases(project: Path) -> None:
    """Attach the databases the models name (`+database`), so dbt-duckdb can
    create them."""
    manifest = json.loads((project / "target" / "manifest.json").read_text(encoding="utf-8"))
    for node in manifest["nodes"].values():
        if node.get("database"):
            path = _database(project, node["database"])
            if path != project / "replay.duckdb" and not path.exists():
                duckdb.connect(str(path)).close()


def stub(project: Path, packages: tuple[str, ...]) -> list[str]:
    """Empty DuckDB versions, in the project's own macros, of the macros these
    packages dispatch with neither a DuckDB nor a default version."""
    names: set[str] = set()
    for package in packages:
        text = "\n".join(
            p.read_text(encoding="utf-8")
            for p in (project / "dbt_packages" / package).rglob("*.sql")
        )
        defined = set(re.findall(r"macro\s+(\w+)\s*\(", text))
        for name in re.findall(r"adapter\.dispatch\(\s*['\"](\w+)['\"]", text):
            if f"default__{name}" not in defined and f"duckdb__{name}" not in defined:
                names.add(name)
    if names:
        (project / "macros").mkdir(exist_ok=True)
        (project / "macros" / "sverify_real_stubs.sql").write_text(
            "".join(
                f"{{% macro duckdb__{n}() %}}{{% set _ = (varargs, kwargs) %}}{{% endmacro %}}\n"
                for n in sorted(names)
            ),
            encoding="utf-8",
        )
    return sorted(names)


def _step(name: str, started: list[float]) -> None:
    """A progress line for CI's log."""
    now = time.monotonic()
    print(f"[{now - started[0]:7.1f}s] {name}", flush=True)


# -- the run -----------------------------------------------------------------------


def prepare(p: Project, workdir: Path) -> Path:
    """The project at its pinned commit in `workdir`, with its patches applied."""
    if workdir.exists():
        shutil.rmtree(workdir)
    project = extract(p.source, workdir)
    # dbt writes its artifacts to target/, where sverify-dbt reads them.
    config = project / "dbt_project.yml"
    config.write_text(
        re.sub(r"(?m)^target-path:.*$", "", config.read_text(encoding="utf-8")),
        encoding="utf-8",
    )
    for file, old, new in p.patch:
        path = project / file
        text = path.read_text(encoding="utf-8")
        assert old in text, f"{p.source.name}: {old!r} is not in {file}"
        path.write_text(text.replace(old, new), encoding="utf-8")
    return project


def run(name: str, out: Path, workdir: Path, own: bool = False) -> dict[str, Any]:
    """Prepare, build and check one project; write `<name>.json` (sverify-dbt's
    JSON with a `real_project` record beside it) and `<name>.md` to `out`.
    `own`: check it as it is written (`as_written`), into `<name>-as-written`."""
    if not Path("/proc").is_dir():
        # The watchdog reads memory from /proc: without it (macOS) nothing
        # bounds a long checker run, which belongs on a Linux runner or
        # homelab, never on a laptop (CLAUDE.md, #1074).
        raise SystemExit("real_projects.py run needs Linux (/proc) for its memory watchdog")
    p = PROJECTS[name]
    if own and p.dialect not in PROFILES:
        raise SystemExit(f"{name}: --as-written reads projects for {', '.join(PROFILES)}")
    started = [time.monotonic()]
    _step("clone", started)
    project = prepare(p, workdir)
    record: dict[str, Any] = {
        "project": name,
        "repo": p.source.repo,
        "commit": p.source.commit,
        "license": p.source.license,
        "dialect": p.dialect or "duckdb",
        "data": p.data,
        "note": p.note,
        "dropped": drop(project, p.drop),
    }
    if p.dialect:
        record["rewrite"] = rewrite(project, p.dialect)
    vars_ = ["--vars", json.dumps(p.vars)] if p.vars else []
    out.mkdir(parents=True, exist_ok=True)
    _step("dbt deps", started)
    _dbt(project, "deps")
    lock = project / "package-lock.yml"
    if lock.exists():
        record["packages"] = {
            q.get("package") or q.get("git") or q.get("local", "?"): q.get("version")
            or q.get("revision")
            for q in (yaml.safe_load(lock.read_text(encoding="utf-8")) or {}).get("packages", [])
        }
    if p.stub:
        record["stubbed"] = stub(project, p.stub)
    _step("dbt parse", started)
    parsed = _dbt(project, "parse", *vars_)
    if not (project / "target" / "manifest.json").exists():
        result = {"items": [], "error": "dbt parse failed:\n" + parsed[-1500:]}
        return _write(out, name, result, record)
    build(project, p, vars_, record, started)
    if own:
        project = as_written(p, project, workdir, vars_, record, started)
        name = record["project"] = f"{name}-as-written"
        if not (project / "target" / "manifest.json").exists():
            result = {"items": [], "error": "dbt compile failed:\n" + record["compile"]}
            return _write(out, name, result, record)
    # The SQL the check reads, beside the result: a verdict that looks wrong
    # is checked against it.
    nodes = json.loads((project / "target" / "manifest.json").read_text(encoding="utf-8"))["nodes"]
    compiled = {
        u: n.get("compiled_code") for u, n in nodes.items() if n["resource_type"] == "model"
    }
    (out / f"{name}.sql.json").write_text(json.dumps(compiled, indent=1), encoding="utf-8")
    _step("sverify-dbt check", started)
    result = check(project, started)
    _step("done", started)
    return _write(out, name, result, record)


# -- the project as it is written --------------------------------------------------

#: A profile for each dialect whose projects `as_written` compiles. dbt opens no
#: connection, so the account need not exist.
PROFILES: dict[str, dict[str, Any]] = {
    "snowflake": {
        "type": "snowflake",
        "account": "none.invalid",
        "user": "nobody",
        "password": "unused",
        "database": "replay",
        "schema": "main",
        "warehouse": "none",
        "threads": 4,
    }
}


def own_types(
    built: dict[str, Any], manifest: dict[str, Any], dialect: str
) -> dict[str, dict[str, Any]]:
    """A catalog.json for the project in `dialect`: each relation's columns as the build on
    DuckDB made them (its catalog, `built`), with the type the project declares where it
    declares one. dbt writes a catalog only with a connection."""
    import sqlglot

    # Snowflake's catalog lists the names of unquoted columns in upper case.
    case = str.upper if dialect == "snowflake" else str
    out: dict[str, dict[str, Any]] = {"nodes": {}, "sources": {}}
    for part, relations in out.items():
        for uid, entry in built.get(part, {}).items():
            stated = manifest.get(part, {}).get(uid, {}).get("columns", {}).values()
            declared = {c["name"].lower(): c["data_type"] for c in stated if c.get("data_type")}
            columns: dict[str, Any] = {}
            for c in entry["columns"].values():
                ty = declared.get(c["name"].lower())
                if ty is None:
                    of = sqlglot.exp.DataType.build(c["type"], dialect="duckdb")
                    # A sum of integers: 128 bits on DuckDB.
                    wide = of.this in (sqlglot.exp.DType.INT128, sqlglot.exp.DType.UINT128)
                    ty = "DECIMAL(38, 0)" if wide else of.sql(dialect)
                name = case(c["name"])
                columns[name] = {**c, "name": name, "type": ty}
            relations[uid] = {**entry, "columns": columns}
    return out


#: A node that dbt couldn't compile, and why, as dbt prints it.
_NOT_COMPILED = re.compile(r"Error in \w+ (\S+) \([^)\n]*\)(?:\n[\d:]*[ \t]*([^\n]+))?")


def compile_alone(dbt: list[str], project: Path, vars_: list[str], record: dict[str, Any]) -> None:
    """Compile `project` without a connection. dbt stops at the first node that asks for one
    (a Python model, a look at a table that exists), so each node it names is left out and
    the rest compiled again. `record`: those nodes with dbt's reason (`left_out`), and the
    error that is left, empty where the rest compiled (`compile`)."""

    def call(*args: str) -> tuple[bool, str]:
        done = subprocess.run(
            [*dbt, "--no-use-colors", *args, "--profiles-dir", str(project)],
            cwd=project,
            check=False,
            capture_output=True,
            text=True,
        )
        return done.returncode == 0, done.stdout + done.stderr

    left_out: dict[str, str] = {}
    record["left_out"] = left_out
    ok, output = call("deps")
    while ok:
        exclude = ["--exclude", *left_out] if left_out else []
        ok, output = call("compile", "--no-introspect", "--no-populate-cache", *vars_, *exclude)
        named = {n: why.strip() for n, why in _NOT_COMPILED.findall(output) if n not in left_out}
        if ok or not named:
            break
        left_out |= named
        ok = True
    record["compile"] = "" if ok else output[-1500:] or "dbt failed without a message"


def as_written(
    p: Project,
    built: Path,
    workdir: Path,
    vars_: list[str],
    record: dict[str, Any],
    started: list[float],
) -> Path:
    """The project once more, in a directory of its own, with its SQL in its own dialect
    (only `Project.patch` applied) and compiled by its own adapter. `built` is the project
    as DuckDB built it."""
    assert p.dialect
    _step(f"dbt compile, {p.dialect}", started)
    project = prepare(p, workdir.with_name(f"{workdir.name}-as-written"))
    drop(project, p.drop)
    profile = project / "profiles.yml"
    [name] = yaml.safe_load(profile.read_text(encoding="utf-8"))
    output = {"target": "own", "outputs": {"own": PROFILES[p.dialect]}}
    profile.write_text(yaml.safe_dump({name: output}), encoding="utf-8")
    # The adapter in an environment of uv's own, beside the dbt this one has.
    dbt = ["uvx", "--from", f"dbt-core=={version('dbt-core')}", "--with", f"dbt-{p.dialect}", "dbt"]
    compile_alone(dbt, project, vars_, record)
    target = project / "target"
    catalog = built / "target" / "catalog.json"
    if (target / "manifest.json").exists() and catalog.exists():
        manifest = (target / "manifest.json").read_bytes()
        record["compiled"] = _compiled(manifest)
        types = own_types(
            json.loads(catalog.read_text(encoding="utf-8")), json.loads(manifest), p.dialect
        )
        (target / "catalog.json").write_text(json.dumps(types), encoding="utf-8")
    return project


def build(
    project: Path, p: Project, vars_: list[str], record: dict[str, Any], started: list[float]
) -> None:
    """Give the project's sources their data, `dbt build` it, and leave in
    `target/` the manifest with the most compiled SQL; the counts go to
    `record`."""
    _model_databases(project)
    if p.data == "tpch":
        _step("TPC-H", started)
        tpch(project)
    if p.data in ("tpch", "synthetic"):
        # Compile once to learn the columns the models read; the sources TPC-H
        # leaves out get synthetic tables.
        _step("dbt compile, synthetic sources", started)
        _dbt(project, "compile", *vars_, quiet=True)
        made: dict[str, int] = {}
        record["synthetic"] = synthesize(project, p.dialect, made=made)
        # Compiled again over the new tables, a model that looked its source
        # up and found none reads its columns now.
        _dbt(project, "compile", *vars_, quiet=True)
        again = synthesize(project, p.dialect, made=made)
        record["synthetic"]["widened"] = again.get("widened", 0)
        record["synthetic"]["failed"] += again["failed"]
    exclude: list[str] = []
    if p.data == "seeds":
        # A source has no DAG edge to the seed that fills it, so `dbt build`
        # may run a model over a source before its seed loads: a macro that
        # looks the table up (Fivetran's `union_connections`) then writes an
        # empty model with NULL columns (#3192). Load the seeds first.
        _step("dbt seed", started)
        record["seed"] = _build_counts(project, _dbt(project, "seed", *vars_, quiet=True))
        exclude = ["--exclude", "resource_type:seed"]
    _step("dbt build", started)
    output = _dbt(project, "build", *exclude, *vars_, quiet=True)
    record["build"] = _build_counts(project, output)
    _step("dbt compile, docs generate", started)
    # A compile that stops at one model's error leaves every model without
    # its SQL; the build's manifest then has more.
    manifest = project / "target" / "manifest.json"
    built = manifest.read_bytes() if manifest.exists() else b""
    _dbt(project, "compile", *vars_, quiet=True)
    _dbt(project, "docs", "generate", "--no-compile", *vars_, quiet=True)
    if built and _compiled(built) > _compiled(manifest.read_bytes()):
        manifest.write_bytes(built)
        record["manifest"] = "dbt build's (dbt compile stopped at an error)"


#: Models per `sverify-dbt check` call, and each call's bounds: its process
#: tree's memory (where /proc tells) and its time. A call over them is killed
#: and its models are recorded as such, so one heavy part of a large project
#: costs that part only.
CHUNK = 150
CHUNK_MEMORY = 10 << 30
CHUNK_SECONDS = 20 * 60


def _tree_rss(pid: int) -> int:
    """The resident memory of `pid` and its descendants, in bytes; 0 where
    /proc is missing."""
    children: dict[int, list[int]] = collections.defaultdict(list)
    rss: dict[int, int] = {}
    for stat in Path("/proc").glob("[0-9]*/stat"):
        try:
            fields = stat.read_text().rsplit(")", 1)[1].split()
        except OSError:
            continue
        child = int(stat.parent.name)
        children[int(fields[1])].append(child)
        rss[child] = int(fields[21]) * 4096
    total, todo = 0, [pid]
    while todo:
        p = todo.pop()
        total += rss.get(p, 0)
        todo += children.get(p, [])
    return total


def _check_chunk(
    project: Path, models: list[str], cost: dict[str, float]
) -> tuple[dict[str, Any] | None, str]:
    """`sverify-dbt check` of some models under the bounds; its JSON, or None
    and why it has none. Its time is added to `cost["seconds"]`, and
    `cost["peak_bytes"]` rises to its peak memory, sampled every 2 seconds."""
    cmd = [
        str(Path(sys.executable).with_name("sverify-dbt")),
        "check",
        str(project),
        "--format",
        "json",
    ]
    cmd += ["--fail-on", "never", "--counterexamples", "0", "--select", *models]
    with (
        tempfile.TemporaryFile("w+", encoding="utf-8") as stdout,
        tempfile.TemporaryFile("w+", encoding="utf-8") as stderr,
    ):
        proc = subprocess.Popen(cmd, stdout=stdout, stderr=stderr, text=True)
        begun, peak, why = time.monotonic(), 0, ""
        while proc.poll() is None:
            time.sleep(2)
            peak = max(peak, _tree_rss(proc.pid))
            if peak > CHUNK_MEMORY:
                why = f"killed above {CHUNK_MEMORY >> 30} GB of memory"
            elif time.monotonic() - begun > CHUNK_SECONDS:
                why = f"killed after {CHUNK_SECONDS // 60} minutes"
            if why:
                proc.kill()
                proc.wait()
                break
        cost["seconds"] += time.monotonic() - begun
        cost["peak_bytes"] = max(cost["peak_bytes"], peak)
        if why:
            return None, why
        stdout.seek(0)
        stderr.seek(0)
        out, err = stdout.read(), stderr.read()
    try:
        return json.loads(out), ""
    except json.JSONDecodeError:
        return None, (err or out)[-2000:]


def check(project: Path, started: list[float]) -> dict[str, Any]:
    """`sverify-dbt check` of the project's models, CHUNK at a time; the
    results merged, with the models of a chunk that failed recorded as
    `killed`."""
    manifest = json.loads((project / "target" / "manifest.json").read_text(encoding="utf-8"))
    names = [
        name
        for _, name in sorted(
            (n["original_file_path"], n["name"])
            for n in manifest["nodes"].values()
            if n["resource_type"] == "model"
        )
    ]
    # A killed model's tests, from the manifest: they count as not checked.
    tests: dict[str, list[dict[str, Any]]] = collections.defaultdict(list)
    for n in manifest["nodes"].values():
        if n["resource_type"] != "test":
            continue
        depends = (n.get("depends_on") or {}).get("nodes") or []
        on = n.get("attached_node") or (depends[0] if len(depends) == 1 else None)
        if on in manifest["nodes"]:
            tests[manifest["nodes"][on]["name"]].append({"name": n["name"], "label": n["name"]})
    merged: dict[str, Any] = {"items": []}
    seen: set[str] = set()
    errors: list[str] = []
    cost = {"seconds": 0.0, "peak_bytes": 0}
    for k in range(0, len(names), CHUNK):
        part = names[k : k + CHUNK]
        _step(f"  models {k + 1}-{k + len(part)} of {len(names)}", started)
        result, why = _check_chunk(project, part, cost)
        # A failed check still prints its envelope, with no items: a failed chunk (Q63).
        if result is not None and result.get("error"):
            error = result["error"]
            result, why = None, f"{error.get('code')}: {error.get('message')}"[-2000:]
        if result is None:
            errors.append(f"models {k + 1}-{k + len(part)}: {why}")
            for m in part:
                merged["items"].append(
                    {
                        "name": m,
                        "status": "killed",
                        "refused": why,
                        "tests": [t | {"status": "not_checked", "why": why} for t in tests[m]],
                    }
                )
            continue
        for key, value in result.items():
            if key == "items":
                continue
            if isinstance(value, list):
                # The findings and the tests of no model of every chunk, once each (Q64).
                have = merged.setdefault(key, [])
                have += [v for v in value if v not in have]
            else:
                merged.setdefault(key, value)
        for item in result.get("items", []):
            uid = item.get("unique_id") or item["name"]
            if uid not in seen and item["name"] in part:
                seen.add(uid)
                merged["items"].append(item)
    if errors:
        merged["error"] = "\n".join(errors)
    merged["check_cost"] = {"seconds": round(cost["seconds"], 1), "peak_bytes": cost["peak_bytes"]}
    return merged


def _write(out: Path, name: str, result: dict[str, Any], record: dict[str, Any]) -> dict[str, Any]:
    result["real_project"] = record
    (out / f"{name}.json").write_text(json.dumps(result, indent=1), encoding="utf-8")
    (out / f"{name}.md").write_text(summary(result), encoding="utf-8")
    return result


def _compiled(manifest: bytes) -> int:
    """The models a manifest has compiled SQL for."""
    nodes = json.loads(manifest)["nodes"].values()
    return sum(1 for n in nodes if n["resource_type"] == "model" and n.get("compiled_code"))


def _build_counts(project: Path, output: str) -> dict[str, int]:
    path = project / "target" / "run_results.json"
    if not path.exists():
        return {"error": 1, "log_tail": output[-1500:]}  # type: ignore[dict-item]
    results = json.loads(path.read_text(encoding="utf-8"))["results"]
    return dict(collections.Counter(r["status"] for r in results))


# -- the summary -------------------------------------------------------------------

_CASCADE = re.compile(r"^ref\(.*?\) could not be read \(")


def feature(reason: str) -> str:
    """A refusal reason as the feature it lacks: the root cause, without the
    models that read a refused one and without the project's own names."""
    depth = 0
    while _CASCADE.match(reason):
        reason = _CASCADE.sub("", reason, count=1)
        depth += 1
    if depth:
        reason = reason.removesuffix(")" * depth)
    # The tables a model reads without ref() or source() are its own.
    reason = re.sub(r"^it reads .*?, which is no ref", "it reads a table, which is no ref", reason)
    return normalize(reason, 120)


def refusals(result: dict[str, Any]) -> collections.Counter[str]:
    """Models refused, by feature."""
    return collections.Counter(
        feature(i.get("refused") or "")
        for i in result.get("items", [])
        if i["status"] in ("refused", "killed")
    )


def counts(result: dict[str, Any]) -> dict[str, int]:
    """A result's models, tests and contracts by outcome. A test not checked
    on a model sverify-dbt reads is left to dbt (`tests_dbt_only`); one on a
    refused model counts as refused (`tests_on_refused`)."""
    items = result.get("items", [])
    status = collections.Counter(i["status"] for i in items)
    tests = collections.Counter(t["status"] for i in items for t in i.get("tests", []))
    on_refused = sum(len(i.get("tests", [])) for i in items if i["status"] in ("refused", "killed"))
    enforced = [i for i in items if i.get("enforced")]
    return {
        "models": len(items),
        "models_read": len(items) - status["refused"] - status["killed"],
        "models_proved": status["proved"],
        "models_not_proved": status["not_proved"],
        "models_refused": status["refused"],
        "models_killed": status["killed"],
        "tests": sum(tests.values()),
        "tests_proved": tests["proved"],
        "tests_not_proved": tests["not_proved"],
        "tests_dbt_only": tests["not_checked"] - on_refused,
        "tests_on_refused": on_refused,
        "contracts": len(enforced),
        "contracts_match": sum(i.get("contract") == [] for i in enforced),
        "constraints": sum(len(i.get("constraints", [])) for i in items),
        "constraints_proved": sum(
            c["status"] == "proved" for i in items for c in i.get("constraints", [])
        ),
    }


def _last_error(output: str) -> str:
    """The last error in dbt's output, on one line."""
    return " ".join(output[max(output.rfind("Error"), 0) :].split())[:300]


def summary(result: dict[str, Any]) -> str:
    rec = result.get("real_project", {})
    n = counts(result)
    lines = [
        f"## {rec.get('project')}: {rec.get('note', '')}",
        "",
        f"{rec.get('repo')} at `{rec.get('commit')}` ({rec.get('license')}), "
        f"written for {rec.get('dialect')}, data: {rec.get('data')}"
        + (
            " (synthetic tables from the source definitions)"
            if rec.get("data") == "synthetic"
            else ""
        )
        + ".",
        "",
        f"- dbt seed: {rec.get('seed', 'none')}; dbt build: {rec.get('build')}",
        *(
            [f"- checked as written: {rec['compiled']} models compiled by dbt-{rec['dialect']}"]
            if "compiled" in rec
            else []
        ),
        *(
            [f"- not compiled without a connection: {', '.join(rec['left_out'])}"]
            if rec.get("left_out")
            else []
        ),
        *([f"- dbt compile failed: {_last_error(rec['compile'])}"] if rec.get("compile") else []),
        f"- rewrite: {rec.get('rewrite', 'none')}; files dropped: {rec.get('dropped', 0)}",
        f"- synthetic sources: {rec.get('synthetic', 'none')}",
        f"- stubbed macros: {', '.join(rec.get('stubbed', [])) or 'none'}",
        f"- packages: {rec.get('packages') or 'none'}",
        f"- models: {n['models']}; proved {n['models_proved']}, "
        f"unproved {n['models_not_proved']}, refused {n['models_refused']}, "
        f"killed {n['models_killed']}",
        f"- tests: proved {n['tests_proved']}, unproved {n['tests_not_proved']}, "
        f"left to dbt {n['tests_dbt_only']}, on refused models {n['tests_on_refused']}",
        f"- enforced contracts: {n['contracts']}, matching {n['contracts_match']}; "
        f"constraints proved {n['constraints_proved']} of {n['constraints']}",
    ]
    if cost := result.get("check_cost"):
        lines.append(
            f"- sverify-dbt check: {cost['seconds']} s, peak {cost['peak_bytes'] >> 20} MiB"
        )
    if result.get("error"):
        lines += ["", "sverify-dbt failed:", "```", str(result["error"])[-1500:], "```"]
    by = refusals(result)
    if by:
        lines += ["", "| models refused | feature |", "|---:|---|"]
        lines += [f"| {n} | {f.replace('|', r'\|')} |" for f, n in by.most_common()]
    return "\n".join(lines) + "\n"


def rank(paths: list[Path]) -> str:
    """The features refused across several projects' results, by how many
    projects and models each blocks."""
    projects: dict[str, set[str]] = collections.defaultdict(set)
    models: collections.Counter[str] = collections.Counter()
    for path in paths:
        result = json.loads(path.read_text(encoding="utf-8"))
        for f, n in refusals(result).items():
            projects[f].add(result.get("real_project", {}).get("project", path.stem))
            models[f] += n
    order = sorted(projects, key=lambda f: (-len(projects[f]), -models[f], f))
    lines = ["| projects | models | feature |", "|---:|---:|---|"]
    lines += [f"| {len(projects[f])} | {models[f]} | {f.replace('|', r'\|')} |" for f in order]
    return "\n".join(lines) + "\n"


def rates(paths: list[Path]) -> str:
    """One row per result: its models, tests and contracts by outcome, and
    the check's time and peak memory. The compiled SQL beside each result
    (`<name>.sql.json`) is left out."""
    paths = [p for p in paths if not p.name.endswith(".sql.json")]
    lines = [
        "| Project | Dialect | Models | Read | Tests | Proved | Not proved | Left to dbt "
        "| On refused models | Contracts (match) | Check s | Peak MiB |",
        "|---|---|--:|--:|--:|--:|--:|--:|--:|--:|--:|--:|",
    ]
    for path in paths:
        result = json.loads(path.read_text(encoding="utf-8"))
        rec, n = result.get("real_project", {}), counts(result)
        cost = result.get("check_cost") or {}
        lines.append(
            f"| {rec.get('project', path.stem)} | {rec.get('dialect')} | {n['models']} "
            f"| {n['models_read']} | {n['tests']} | {n['tests_proved']} "
            f"| {n['tests_not_proved']} | {n['tests_dbt_only']} | {n['tests_on_refused']} "
            f"| {n['contracts']} ({n['contracts_match']}) | {cost.get('seconds', '')} "
            f"| {cost.get('peak_bytes', 0) >> 20 or ''} |"
        )
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--list", action="store_true", help="the projects and their pins")
    sub = parser.add_subparsers(dest="command")
    r = sub.add_parser("run", help="prepare, build and check one project")
    r.add_argument("project", choices=sorted(PROJECTS))
    r.add_argument("--out", type=Path, default=Path("real-out"))
    r.add_argument("--workdir", type=Path, default=None)
    r.add_argument("--as-written", action="store_true", help="check it in its own dialect")
    s = sub.add_parser("summary", help="a result's markdown summary")
    s.add_argument("result", type=Path)
    k = sub.add_parser("rank", help="the refused features across results")
    k.add_argument("results", type=Path, nargs="+")
    t = sub.add_parser("rates", help="the results' counts, one row each")
    t.add_argument("results", type=Path, nargs="+")
    args = parser.parse_args(argv)
    if args.list or args.command is None:
        for name, p in PROJECTS.items():
            print(f"{name}  {p.source.repo}@{p.source.commit[:12]}  {p.data}  {p.note}")
        return 0
    if args.command == "run":
        run(
            args.project,
            args.out,
            args.workdir or Path("real-work") / args.project,
            args.as_written,
        )
    elif args.command == "summary":
        print(summary(json.loads(args.result.read_text(encoding="utf-8"))), end="")
    elif args.command == "rates":
        print(rates(args.results), end="")
    else:
        print(rank(args.results), end="")
    return 0


if __name__ == "__main__":
    sys.exit(main())

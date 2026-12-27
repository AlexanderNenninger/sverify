"""The engine behind a dbt adapter: the SQL a project's models are written
in, the types of their columns, and the semantics they are verified under.

sverify-dbt names no engine of its own. A manifest's adapter
(`metadata.adapter_type`) is the dialect of an installed SQL front-end
(`sverify.engines.EnginePlugin.sql`): DuckDB's and Spark's ship with
sverify, and an engine plugin from outside adds its own the same way. The
plugin gives the dialect the compiled SQL is parsed in, the type names of
the YAML and the catalog, and the semantics a model is verified under, its
engine's own (`semantics="duckdb"`, `"spark"`).

DuckDB runs in process, so a DuckDB project's models are typed by DuckDB
itself, in a scratch database: the contract compares with what DuckDB gives,
and a source dbt-duckdb reads from files takes the files' types. Every other
engine's models are typed by its front-end's lift, whose schema is what the
engine gives for the SQL as the front-end reads it.
"""

from __future__ import annotations

import os
from typing import TYPE_CHECKING, Any

import duckdb
import ibis
import sverify as sv
from sverify.engines import EnginePlugin, dialect_tables, plugins

from sverify_dbt.manifest import ProjectError

if TYPE_CHECKING:
    from pathlib import Path

    from sverify_dbt.manifest import Relation

#: The dialect of the SQL conditions `sv.verify` reads (`requires`,
#: `ensures`): DuckDB's, whatever the transformation's.
CONDITIONS = "duckdb"

#: The adapters sverify-dbt doesn't check yet although a plugin reads their SQL. Snowflake's
#: catalog, column names and session parameters need rules of their own first (#3262).
NOT_YET = {"snowflake": 3262}


def plugin(adapter: str) -> EnginePlugin:
    """The installed engine plugin whose SQL front-end reads `adapter`'s SQL.

    Raises:
        ProjectError: No installed plugin reads it, or sverify-dbt doesn't check
            its projects yet (`NOT_YET`); the message names those it reads.
    """
    found = {
        p.sql.read: p for p in plugins().values() if p.sql is not None and p.sql.read not in NOT_YET
    }
    if adapter not in found:
        why = (
            f"which sverify-dbt does not check yet (#{NOT_YET[adapter]})"
            if adapter in NOT_YET
            else "and no installed sverify profile reads its SQL"
        )
        raise ProjectError(
            f"the project uses the {adapter} adapter, {why}; sverify-dbt reads the adapters "
            f"{', '.join(sorted(found))}, and a profile plugin adds others (#2450)"
        )
    return found[adapter]


class Unplannable(Exception):
    """The engine cannot plan a model's compiled SQL; the message says why."""


class Engine:
    """How sverify-dbt reads a project's models for one adapter: the input
    tables it knows, by name, and each model's output types."""

    def __init__(self, plugin: EnginePlugin):
        assert plugin.sql is not None
        self.title = plugin.title or plugin.engine
        self.dialect = plugin.sql.read
        self.semantics = plugin.engine
        self.types = plugin.sql.types

    def create(self, name: str, types: dict[str, Any], failure: str) -> str | None:
        """Make `name` an input table of these column types; None when
        done, else why it cannot be, after `failure`."""
        raise NotImplementedError

    def file_types(self, r: Relation, root: Path) -> tuple[dict[str, str] | None, str | None]:
        """The column types of a source read from files, or why there are none."""
        return None, None

    def plan(self, sql: str, inputs: list[str]) -> dict[str, str]:
        """The output column types of `sql` over the tables `inputs`.

        Raises:
            Unplannable: The engine cannot plan it.
            sverify.errors.UnsupportedError: sverify cannot read it.
        """
        raise NotImplementedError

    def built(self, sql: str, types: dict[str, str]) -> dict[str, Any]:
        """The column types of the table a model's `sql` builds, for the models
        that read it (`create`): `types`, the ones `plan` gave, in its order."""
        return types

    def columns(self, name: str) -> dict[str, str]:
        """The column types of the input table `name`."""
        raise NotImplementedError

    def verify(self, sql: str, tables: dict[str, dict[str, str]], **kw: Any) -> Any:
        """`sv.verify` of a model's SQL, planned before, over `tables`."""
        raise NotImplementedError

    def type_name(self, t: str) -> str:
        """The engine's own name of the type `t`, as declared."""
        raise NotImplementedError

    def proved_name(self, t: Any) -> str:
        """The engine's own name of the Ibis type `t` of a proved output."""
        raise NotImplementedError


def _limits() -> dict[str, str]:
    """DuckDB's settings for the memory budget, as sverify's own connections
    take it (`SVERIFY_MEMORY_LIMIT`, `--memory-limit`): the limit, and where
    to spill past it where `SVERIFY_TEMP_DIRECTORY` says (#4270)."""
    limit = os.environ.get("SVERIFY_MEMORY_LIMIT", "").strip()
    if not limit:
        return {}
    spill = os.environ.get("SVERIFY_TEMP_DIRECTORY")
    return {"memory_limit": limit, **({"temp_directory": spill} if spill else {})}


class DuckDBEngine(Engine):
    """DuckDB in process: a scratch database of empty tables, under the
    memory budget. Running out of memory is the budget's error, never a
    model DuckDB cannot read."""

    def __init__(self, plugin: EnginePlugin):
        super().__init__(plugin)
        self.con = duckdb.connect(config={**_limits()})
        self.described: dict[str, dict[str, str]] = {}

    def create(self, name: str, types: dict[str, Any], failure: str) -> str | None:
        cols = ", ".join(f"{_q(c)} {t}" for c, t in types.items())
        try:
            self.con.execute(f"CREATE TABLE {_q(name)} ({cols})")
        except duckdb.OutOfMemoryException:
            raise
        except duckdb.Error as e:
            return f"{failure}: {first_line(e)}"
        return None

    def file_types(self, r: Relation, root: Path) -> tuple[dict[str, str] | None, str | None]:
        """As DuckDB reads the files, paths taken from the project's
        directory as dbt runs it (#3171). A URL is never opened."""
        path = r.relation_name or ""
        if "://" in path:
            return None, (
                f"{r.ref} is read from {path}, a URL sverify-dbt does not open: give each of "
                "its columns a data_type in its YAML"
            )
        # No extension loads, so no URL scheme (httpfs, S3) can be read.
        con = duckdb.connect(
            config={
                "autoload_known_extensions": False,
                "autoinstall_known_extensions": False,
                **_limits(),
            }
        )
        try:
            con.execute("SET file_search_path = ?", [str(root)])
            rows = con.execute(f"DESCRIBE SELECT * FROM {path}").fetchall()
        except duckdb.OutOfMemoryException:
            raise
        except duckdb.Error as e:
            return None, (
                f"{r.ref} is read from {path}, whose columns DuckDB cannot read: "
                f"{first_line(e)}; give each of its columns a data_type in its YAML"
            )
        finally:
            con.close()
        return {row[0]: row[1] for row in rows}, None

    def plan(self, sql: str, inputs: list[str]) -> dict[str, str]:
        try:
            out = self.con.execute(f"DESCRIBE {sql}").fetchall()
        except duckdb.OutOfMemoryException:
            raise
        except duckdb.Error as e:
            raise Unplannable(f"DuckDB cannot plan the compiled SQL: {first_line(e)}") from e
        return {row[0]: row[1] for row in out}

    def columns(self, name: str) -> dict[str, str]:
        """As DuckDB describes the table, once: every model that reads it asks."""
        if name not in self.described:
            rows = self.con.execute(f"DESCRIBE SELECT * FROM {_q(name)}").fetchall()
            self.described[name] = {row[0]: row[1] for row in rows}
        return dict(self.described[name])

    def verify(self, sql: str, tables: dict[str, dict[str, str]], **kw: Any) -> Any:
        # sverify reads DuckDB's type names (`verify(tables=...)`).
        return sv.verify(sql, tables=tables, semantics=self.semantics, **kw)

    def type_name(self, t: str) -> str:
        """`int` is INTEGER, `text` VARCHAR."""
        try:
            row = self.con.execute(f"SELECT typeof(CAST(NULL AS {t}))").fetchone()
            return str(row[0]) if row else t.upper()
        except duckdb.OutOfMemoryException:
            raise
        except duckdb.Error:
            return t.upper()

    def proved_name(self, t: Any) -> str:
        return self.type_name(self.types.to_string(t))


class LiftedEngine(Engine):
    """An engine typed by its SQL front-end's lift: no engine runs."""

    def __init__(self, plugin: EnginePlugin):
        super().__init__(plugin)
        self.tables: dict[str, ibis.Table] = {}
        self.lifted: dict[str, Any] = {}
        """Each model's SQL, lifted, by its text."""

    def create(self, name: str, types: dict[str, Any], failure: str) -> str | None:
        if name in self.tables:  # as DuckDB refuses a second CREATE TABLE
            return f"{failure}: another input is already named {name}"
        try:
            self.tables |= dialect_tables(self.dialect, {name: types})
        except ValueError as e:
            return f"{failure}: {first_line(e)}"
        return None

    def plan(self, sql: str, inputs: list[str]) -> dict[str, str]:
        tables = {n: self.tables[n] for n in inputs}
        expr = sv.sql(sql, dialect=self.dialect, semantics=self.semantics, tables=tables)
        self.lifted[sql] = expr
        return {c: self.types.to_string(t) for c, t in expr.schema().items()}

    def built(self, sql: str, types: dict[str, str]) -> dict[str, Any]:
        """The lift's own types, not their names read back."""
        lifted = self.lifted[sql].schema()
        return {c: lifted[c].copy(nullable=True) for c in types}

    def columns(self, name: str) -> dict[str, str]:
        return {c: self.types.to_string(t) for c, t in self.tables[name].schema().items()}

    def verify(self, sql: str, tables: dict[str, dict[str, str]], **kw: Any) -> Any:
        return sv.verify(self.lifted[sql], semantics=self.semantics, **kw)

    def type_name(self, t: str) -> str:
        try:
            [dtype] = dialect_tables(self.dialect, {"t": {"c": t}})["t"].schema().values()
        except ValueError:
            return t.upper()
        return self.types.to_string(dtype)

    def proved_name(self, t: Any) -> str:
        return self.types.to_string(t)


def engine(adapter: str) -> Engine:
    """The engine for `adapter`'s projects.

    Raises:
        ProjectError: No installed engine plugin reads its SQL.
    """
    p = plugin(adapter)
    return DuckDBEngine(p) if p.sql and p.sql.read == "duckdb" else LiftedEngine(p)


def _q(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def first_line(e: BaseException) -> str:
    lines = str(e).strip().splitlines()
    return lines[0] if lines else type(e).__name__

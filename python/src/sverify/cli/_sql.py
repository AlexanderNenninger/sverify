"""A bare `.sql` file as a `check` target (#1362): one query, the schemas of
the tables it reads from a file, and the verdict `verify` gives with no
contract (it reports what the query computes and what it can raise)."""

from __future__ import annotations

import inspect
import json
import re
from pathlib import Path
from typing import TYPE_CHECKING, Any

from sverify.cli._common import UsageError
from sverify.cli._discover import Checked, Discovery

if TYPE_CHECKING:
    import ibis


def _loader(yaml: Any) -> Any:
    """PyYAML's safe loader reading booleans as YAML 1.2 does: only `true` and
    `false`. YAML 1.1 also takes `on`, `yes`, `no` and `off`, so the columns
    `on` and `yes` of a table would be one key, `True`, and read as the name
    "True" (#4502, Z58)."""

    class Loader(yaml.SafeLoader):
        pass

    bool_tag = "tag:yaml.org,2002:bool"
    Loader.yaml_implicit_resolvers = {
        first: [(tag, rx) for tag, rx in rules if tag != bool_tag]
        for first, rules in yaml.SafeLoader.yaml_implicit_resolvers.items()
    }
    Loader.add_implicit_resolver(
        bool_tag, re.compile(r"^(?:true|True|TRUE|false|False|FALSE)$"), list("tTfF")
    )
    return Loader


def read_schemas(path: Path, dialect: str) -> dict[str, ibis.Schema]:
    """`{table: {column: type}}` from a YAML or JSON file, each type a name of
    `dialect`'s (`"BIGINT"`, `"VARCHAR NOT NULL"`), read by its front-end's type
    mapper (`SQLFrontEnd.types`): `INT8` is DuckDB's BIGINT (#3128)."""
    if not path.is_file():
        raise UsageError(f"{path}: no such schema file")
    text = path.read_text(encoding="utf-8")
    try:
        if path.suffix == ".json":
            raw = json.loads(text)
        else:
            try:
                import yaml
            except ImportError:
                raise UsageError(
                    f"{path}: reading YAML needs pyyaml (pip install 'sverify[odcs]'); "
                    "a .json schema file needs nothing"
                ) from None
            try:
                raw = yaml.load(text, Loader=_loader(yaml))  # noqa: S506 (a safe loader)
            except yaml.YAMLError as e:  # not a ValueError
                raise ValueError(e) from e
    except (ValueError, OSError) as e:
        raise UsageError(f"{path}: cannot read the schemas: {e}") from e
    ok = isinstance(raw, dict) and all(
        isinstance(cols, dict) and all(isinstance(t, str) for t in cols.values())
        for cols in raw.values()
    )
    if not ok:
        raise UsageError(f"{path}: the schemas are `{{table: {{column: type}}}}`, types as strings")
    return {str(t): _schema(path, cols, dialect) for t, cols in raw.items()}


def _schema(path: Path, cols: dict[Any, str], dialect: str) -> ibis.Schema:
    """One table's columns, their types read as `dialect` names them."""
    import ibis

    from sverify.contracts import dialect_type, input_schema
    from sverify.profiles import sql_front_end

    types = sql_front_end(dialect)[1].types
    if types is None:  # a front-end that brings no mapper
        return input_schema({str(c): t for c, t in cols.items()})
    out = {}
    for c, t in cols.items():
        dtype = dialect_type(t, types)
        if dtype is None:
            raise UsageError(f"{path}: column {c!r} has type {t!r}, which {dialect} does not name")
        out[str(c)] = dtype
    return ibis.schema(out)


def _by_query_name(schemas: dict[str, ibis.Schema], tables: list[str]) -> dict[str, ibis.Schema]:
    """The schemas under the names the query reads its tables by: SQL reads
    an unquoted `Orders` as `orders`, so a schema file may write it either way
    (a name it writes twice, in two cases, is not guessed)."""
    out = dict(schemas)
    for t in tables:
        if t not in out:
            same = [s for name, s in schemas.items() if name.lower() == t]
            if len(same) == 1:
                # Renamed, not copied: two names of one table are refused.
                out[t] = out.pop(next(n for n in schemas if n.lower() == t))
    return out


def read_query(path: Path, dialect: str) -> str:
    """The one statement of the file, as written: a comment after its `;` is
    cut off (#3133)."""
    import sqlglot
    from sqlglot.dialects.dialect import Dialect

    from sverify import profiles

    try:
        profiles.find(dialect)  # an engine two records claim is refused by name
    except ValueError as e:
        raise UsageError(str(e)) from None
    from sqlglot.tokens import TokenType

    text = path.read_text(encoding="utf-8")
    try:
        d = Dialect.get_or_raise(dialect)
        tokens = d.tokenize(text)
        parsed = [s for s in d.parser().parse(tokens, text) if s is not None]
    except ValueError as e:  # an unknown dialect name
        raise UsageError(f"dialect {dialect!r}: {e}") from None
    except sqlglot.errors.SqlglotError as e:
        raise UsageError(f"{path}: cannot parse the SQL: {str(e).splitlines()[0]}") from e
    # A comment after the terminator parses as a `Semicolon` of its own.
    n = sum(not isinstance(s, sqlglot.exp.Semicolon) for s in parsed)
    if n != 1:
        raise UsageError(f"{path}: one query per file, found {n} statements")
    if len(parsed) > 1:
        # The query is the text up to its terminator, as the user wrote it;
        # the tokenizer skips a `;` inside a string.
        end = next(t.end for t in tokens if t.token_type == TokenType.SEMICOLON)
        return text[: end + 1]
    return text


def load_sql(
    path: Path,
    out: Discovery,
    schema: str | None,
    dialect: str | None,
    semantics: str | None,
) -> Discovery:
    """Prove the query of `path` over the schemas of `schema`, into `out`.
    `dialect` and `semantics` are `sverify.sql`'s, with its defaults."""
    import ibis

    import sverify as sv
    from sverify.errors import UnsupportedError
    from sverify.sql_model import NoInputTable

    # `sverify.sql`'s own defaults, and its own check of both names.
    defaults = inspect.signature(sv.sql).parameters
    dialect = defaults["dialect"].default if dialect is None else dialect
    semantics = defaults["semantics"].default if semantics is None else semantics
    if schema is None:
        raise UsageError(f"{path}: a .sql file needs --schema FILE, the types of its tables")
    query = read_query(path, dialect)
    try:
        step: Any = sv.sql(query, dialect=dialect, semantics=semantics)  # type: ignore[arg-type]
    except UnsupportedError:
        raise
    except NoInputTable as e:
        raise UsageError(f"{path}: {e}") from None
    except ValueError as e:  # an unknown dialect or semantics
        raise UsageError(str(e)) from None
    schemas = _by_query_name(read_schemas(Path(schema), dialect), step.tables)
    missing = [t for t in step.tables if t not in schemas]
    if missing:
        raise UsageError(f"{Path(schema)} has no schema for: {', '.join(missing)}")
    # `verify` reads a SQL string as the default dialect's, DuckDB's, and writes
    # its findings in SQL; another dialect's query is verified as its own
    # `sverify.sql` over the tables (#3129).
    target: Any = query
    if dialect != defaults["dialect"].default:
        tables = {t: ibis.table(schemas[t], name=t) for t in step.tables}
        target = sv.sql(query, dialect=dialect, semantics=semantics, tables=tables)  # type: ignore[arg-type]
    report = sv.verify(
        target,
        tables=schemas,
        counterexamples=0,
        semantics=semantics,  # type: ignore[arg-type]
    )
    out.checked.append(Checked(path.stem, [], report, [], {}, step))
    return out

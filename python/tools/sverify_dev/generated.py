"""The generated text of the repository: one registry, one `--write`, one `--check` (#3388).

Maintainer tooling (`sverify_dev`): not in the wheel, and not part of sverify's
API.

Each entry names a file and how its text is made: the whole file, or the block
between its `<!-- marker:start -->` and `<!-- marker:end -->` lines. `TABLES`
are the ones the `Generated files` workflow rewrites on main after every merge
(`poe regen-tables`), so feature branches leave them alone. `profile-diff` is
written by hand when `Profile.substrait` or the reference changes, and
`LEAN_TABLES` (`lean-tables`, the snapshot of the checker's exports in
`sverify/_lean_tables/`) by the branch that changes one of Lean's tables.

    python -m sverify_dev.generated --write tables    # rewrite what main regenerates
    python -m sverify_dev.generated --check coverage  # exit 1 if it is stale
    python -m sverify_dev.generated --list

The tools that own a table keep their own command lines, which write through
here. The tools that record one JSON ledger write or check it with
`write_or_check`.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from sverify import _engines
from sverify._lean_tables import EXPORTS

ROOT = Path(__file__).resolve().parents[3]
_LEAN = ROOT / "python" / "src" / "sverify" / "_lean_tables"


def _markers(marker: str) -> tuple[str, str]:
    return f"<!-- {marker}:start -->", f"<!-- {marker}:end -->"


def block(text: str, marker: str) -> str | None:
    """The text between `marker`'s lines in `text`, or None without them."""
    start, end = _markers(marker)
    i, j = text.find(start), text.rfind(end)
    if i < 0 or j < 0:
        return None
    return text[i + len(start) : j].removeprefix("\n").removesuffix("\n")


def splice(text: str, marker: str, body: str, *, create: bool = False) -> str:
    """`text` with `body` between `marker`'s lines. Without them it fails, or
    with `create` takes the block at its end."""
    start, end = _markers(marker)
    new = f"{start}\n{body}\n{end}"
    i, j = text.find(start), text.rfind(end)
    if i >= 0 and j >= 0:
        return text[:i] + new + text[j + len(end) :]
    if create:
        return text + ("\n" if text else "") + new + "\n"
    raise SystemExit(f"no {start} … {end} block")


def write_block(path: Path, marker: str, lines: Sequence[str], *, create: bool = False) -> Path:
    """Put `lines` between `path`'s `marker` lines (`splice`)."""
    text = path.read_text(encoding="utf-8") if path.exists() else ""
    path.write_text(splice(text, marker, "\n".join(lines), create=create), encoding="utf-8")
    return path


def write_or_check(path: Path, data: Any, *, check: bool = False, **dumps: Any) -> int:
    """Write `data` to `path` as JSON (indented by 2, non-ASCII kept, a final
    newline; `dumps` overrides `json.dumps`'s arguments), or with `check` only
    compare: 1, and a line saying so, if `path` holds something else."""
    options: dict[str, Any] = {"indent": 2, "ensure_ascii": False, **dumps}
    text = json.dumps(data, **options) + "\n"
    if not check:
        path.write_text(text, encoding="utf-8")
        return 0
    if path.exists() and path.read_text(encoding="utf-8") == text:
        return 0
    where = path.relative_to(ROOT) if path.is_relative_to(ROOT) else path
    print(f"{where} is stale: rewrite it with --write", file=sys.stderr)
    return 1


@dataclass(frozen=True)
class Generated:
    """A generated file (`marker` None) or block, and how its text is made."""

    name: str
    path: Path
    render: Callable[[], str]
    marker: str | None = None

    def current(self) -> str | None:
        if not self.path.exists():
            return None
        text = self.path.read_text(encoding="utf-8")
        return text if self.marker is None else block(text, self.marker)

    def write(self, fresh: str | None = None) -> None:
        fresh = self.render() if fresh is None else fresh
        if self.marker is not None:
            fresh = splice(self.path.read_text(encoding="utf-8"), self.marker, fresh)
        self.path.write_text(fresh, encoding="utf-8")

    def stale(self) -> bool:
        return self.current() != self.render()


# -- the renderers, each importing its tool when called -------------------------------


def _catalogue_index() -> str:
    from sverify_dev import catalogue as c

    return c.index(c.load_queries(), c.load_features(), c.load_status())


def _catalogue_stats() -> str:
    from sverify_dev import catalogue as c

    q, f, s, p = c.load_queries(), c.load_features(), c.load_status(), c.load_pitfalls()
    return c.stats(q, f, s, p).removesuffix("\n")


def _coverage() -> str:
    from sverify_dev import coverage

    return coverage.table(coverage.results())


def _realizability() -> str:
    from sverify_dev import realizability

    return realizability.render(realizability.table())


def _upstream_report() -> str:
    from sverify_dev import bugs

    return bugs.render(bugs.load())


def _ledger() -> str:
    from sverify_dev import decisions

    return decisions.render(decisions.public(decisions.load()))


def _duckdb_replay() -> str:
    from sverify_dev import slt

    return "\n".join(slt.summary_lines(slt.REPLAY_DIR, slt.FACTS_README))


def _polars_replay() -> str:
    from sverify_dev import polars_tests

    return "\n".join(polars_tests.summary_lines(polars_tests.stored_ledgers()))


def _spark_replay() -> str:
    from sverify_dev import spark_replay

    return "\n".join(spark_replay.summary_lines(spark_replay.stored_ledgers()))


def _spark_evidence() -> str:
    from sverify_dev import spark_evidence

    return spark_evidence.table()


def _shims(engine: str) -> Callable[[], str]:
    def render() -> str:
        from sverify_dev import realizability

        return realizability.shims_block(engine, realizability.table()[engine])

    return render


def _profile_diff() -> str:
    from sverify_dev import profile_diff

    return profile_diff.table(profile_diff.rows())


def _lean_table(flag: str) -> Callable[[], str]:
    def render() -> str:
        from sverify_dev import lean_tables

        return lean_tables.render(lean_tables.export(flag))

    return render


def _snowflake_table() -> str:
    from sverify_dev import lean_tables

    return lean_tables.render(lean_tables.engine_table("snowflake"))


def _facts(engine: str) -> Path:
    return ROOT / "engines" / engine / "facts" / "README.md"


#: What the `Generated files` workflow rewrites on main (`poe regen-tables`).
TABLES = (
    Generated("catalogue-index", ROOT / "catalogue" / "INDEX.md", _catalogue_index),
    Generated("catalogue-stats", ROOT / "catalogue" / "FINDINGS.md", _catalogue_stats, "stats"),
    Generated("coverage", ROOT / "docs" / "coverage.md", _coverage, "coverage"),
    Generated("realizability", ROOT / "docs" / "realizability.md", _realizability),
    *(
        Generated(f"{e}-shims", ROOT / "docs" / f"engine-{e}.md", _shims(e), "shims")
        for e in _engines.translations()
        if (ROOT / "docs" / f"engine-{e}.md").exists()
    ),
    Generated("upstream-report", ROOT / "docs" / "upstream" / "REPORT.md", _upstream_report),
    Generated("ledger", ROOT / "docs" / "ledger.md", _ledger),
    Generated("duckdb-replay", _facts("duckdb"), _duckdb_replay, "slt"),
    Generated("polars-replay", _facts("polars"), _polars_replay, "replay"),
    Generated("spark-replay", _facts("spark"), _spark_replay, "replay"),
    Generated("spark-evidence", _facts("spark"), _spark_evidence, "evidence"),
)
#: The snapshot of the checker's exports (`sverify._lean_tables`), one file per export.
LEAN_TABLES = tuple(
    Generated(f"lean-{flag}", _LEAN / f"{flag}.json", _lean_table(flag)) for flag in EXPORTS
)
_SNOWFLAKE = ROOT / "engines/snowflake/src/sverify_snowflake/_lean_table.json"
_PROFILE_DIFF = ROOT / "docs" / "core-semantics.md"
ENTRIES = {
    g.name: g
    for g in (
        *TABLES,
        *LEAN_TABLES,
        # Written from the manifest of Snowflake's package.
        Generated("lean-snowflake", _SNOWFLAKE, _snowflake_table),
        Generated("profile-diff", _PROFILE_DIFF, _profile_diff, "substrait-diff"),
    )
}
#: The names that stand for several entries.
GROUPS = {"tables": TABLES, "lean-tables": LEAN_TABLES, "all": tuple(ENTRIES.values())}


def chosen(names: Sequence[str]) -> list[Generated]:
    """The entries `names` names, or a group of `GROUPS` stands for."""
    out: list[Generated] = []
    for n in names:
        if n not in GROUPS and n not in ENTRIES:
            raise SystemExit(f"no generated text {n!r}: one of {', '.join([*ENTRIES, *GROUPS])}")
        out += GROUPS[n] if n in GROUPS else [ENTRIES[n]]
    return list(dict.fromkeys(out))


def main(argv: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument("--write", nargs="+", metavar="NAME", help="rewrite these")
    mode.add_argument("--check", nargs="+", metavar="NAME", help="exit 1 if one is stale")
    mode.add_argument("--list", action="store_true", help="name every entry")
    args = ap.parse_args(argv)
    if args.list:
        for g in ENTRIES.values():
            where = g.path.relative_to(ROOT)
            print(f"{g.name}: {where}" + (f" ({g.marker} block)" if g.marker else ""))
        return 0
    if args.write:
        for g in chosen(args.write):
            g.write()
        return 0
    stale = [g for g in chosen(args.check) if g.stale()]
    for g in stale:
        fix = f"python -m sverify_dev.generated --write {g.name}"
        print(f"{g.path.relative_to(ROOT)} is stale: run {fix}")
    return 1 if stale else 0


if __name__ == "__main__":
    sys.exit(main())

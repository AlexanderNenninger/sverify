"""A plugin that sverify can't use stops no other engine, and no way in uses it
(#6837, #6838, #6839, #6840, #6841)."""

from __future__ import annotations

import os
import subprocess
import sys
import warnings
from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

import pytest

import sverify as sv
from sverify import _plugins
from sverify.engines import PLUGIN_API, EnginePlugin, Profile, Runner, SQLFrontEnd
from sverify.errors import EnginePluginWarning, PluginConflictError
from sverify.sql import Dialect, dialect_of


def _acme(**fields: Any) -> EnginePlugin:
    record: dict[str, Any] = {"engine": "acme", "built_for": PLUGIN_API, **fields}
    return EnginePlugin(**record)


MISTYPED = {
    "built_for": ({"built_for": "20"}, "states built_for as str, not a whole number"),
    "built_for nan": ({"built_for": float("nan")}, "states built_for as float"),
    "built_for bool": ({"built_for": True}, "states built_for as bool"),
    "engine": ({"engine": None}, "states engine as NoneType, not str"),
    "title": ({"title": None}, "states title as NoneType, not str"),
    "profile": ({"profile": {}}, "states profile as dict, not Profile"),
    "sql": ({"sql": object()}, "states sql as object, not SQLFrontEnd"),
    "runner": ({"runner": object()}, "states runner as object, not Runner"),
    "dialect": ({"dialect": "duckdb"}, "states dialect as str"),
    "store": ({"store": object}, "states store as type"),
    "refuses": ({"refuses": ["md5"]}, "states refuses as list"),
    "a refusal's key": ({"refuses": {(): ("a reason", "")}}, "states refuses as dict"),
    "a refusal's reason": ({"refuses": {("sum", "ROWS"): "no"}}, "states refuses as dict"),
    "a function without a frame": (
        {"refuses": {"md5": ("no MD5", ""), ("sum", "ROWS"): ("no", "")}},
        "lists refuses 'md5', .* in `functions.refused` of its manifest",
    ),
    "a part's field": ({"runner": Runner(run=None)}, "states runner.run as NoneType"),  # type: ignore[arg-type]
    "a lift": ({"sql": SQLFrontEnd("acme", None)}, "states sql.lift as NoneType"),  # type: ignore[arg-type]
    "a manifest": ({"profile": Profile(manifest=1)}, r"states profile.manifest as int"),  # type: ignore[arg-type]
}


@pytest.mark.parametrize(("fields", "why"), MISTYPED.values(), ids=MISTYPED)
def test_a_field_of_another_type_skips_the_record_alone(fields: dict[str, Any], why: str) -> None:
    with (
        pytest.warns(EnginePluginWarning, match=f"{why}.*: skipped"),
        sv.engines.installed(_acme(**fields)),
    ):
        assert "acme" not in _plugins.plugins()
        assert _plugins.plugins()["duckdb"].engine == "duckdb"


def test_the_installed_records_are_what_their_annotations_say() -> None:
    wrong = {e: _plugins._mistyped(p) for e, p in _plugins.plugins().items()}
    assert {e: w for e, w in wrong.items() if w} == {}


def test_a_list_is_taken_for_a_tuple() -> None:
    record = _acme(
        refuses={("sum", "ROWS"): ["no frames", ""]},  # type: ignore[dict-item]
    )
    with sv.engines.installed(record):
        assert _plugins.plugins()["acme"] is record


@dataclass(frozen=True)
class _PooledRunner(Runner):
    pool: Pool | None = None  # type: ignore[name-defined]  # noqa: F821 # pyrefly: ignore[unknown-name]


@dataclass(frozen=True)
class _PooledPlugin(EnginePlugin):
    pool: Pool | None = None  # type: ignore[name-defined]  # noqa: F821 # pyrefly: ignore[unknown-name]


def test_a_subclass_may_annotate_its_own_field_as_it_likes() -> None:
    """A type imported only for a type checker, as `Pool` would be, stopped every engine."""

    def run(*_: Any) -> Any:
        pytest.fail("ran")

    record = _PooledPlugin(engine="acme", built_for=PLUGIN_API, runner=_PooledRunner(run=run))
    with sv.engines.installed(record):
        assert _plugins.plugins()["acme"] is record
    wrong = replace(record, runner=_PooledRunner(run=None))  # type: ignore[arg-type]
    with (
        pytest.warns(EnginePluginWarning, match="states runner.run as NoneType"),
        sv.engines.installed(wrong),
    ):
        assert "acme" not in _plugins.plugins()


class _Raises(dict[Any, tuple[str, str]]):
    def items(self) -> Any:
        raise RuntimeError("no items")


def test_a_record_whose_own_code_raises_is_skipped_alone() -> None:
    record = _acme(refuses=_Raises({("sum", "ROWS"): ("no", "")}))
    with (
        pytest.warns(EnginePluginWarning, match="can't be checked: RuntimeError.*: skipped"),
        sv.engines.installed(record),
    ):
        assert "acme" not in _plugins.plugins()
        assert _plugins.plugins()["duckdb"].engine == "duckdb"


def test_a_failed_check_is_made_again(monkeypatch: pytest.MonkeyPatch) -> None:
    """The first lookup raised, and the second handed out the record unchecked (#6839)."""

    def fails(plugin: EnginePlugin) -> str:
        raise IndexError("a check that breaks")

    with sv.engines.installed(_acme()):
        monkeypatch.setattr(_plugins, "_unknown_name", fails)
        for _ in range(2):
            with pytest.raises(IndexError):
                _plugins.plugins()["acme"]
        monkeypatch.undo()
        assert _plugins.plugins()["acme"].engine == "acme"


def test_a_block_that_is_not_entered_registers_nothing() -> None:
    """Entering raises where the warning about a record is an error (#6837)."""
    before = sv.engines.ENGINES
    with warnings.catch_warnings():
        warnings.simplefilter("error", EnginePluginWarning)
        with (
            pytest.raises(EnginePluginWarning, match="no built_for"),
            sv.engines.installed(_acme(), EnginePlugin(engine="broken")),
        ):
            pytest.fail("entered")
        assert "acme" not in _plugins.plugins()
    assert before == sv.engines.ENGINES


@pytest.fixture
def package(tmp_path: Path) -> Callable[..., str]:
    """`package(source, *names)`: what a fresh process prints of an installed package whose
    module holds `source`, with an entry point for each of `names`."""

    def run(source: str, *names: str) -> str:
        info = tmp_path / "acme-1.0.dist-info"
        info.mkdir()
        (tmp_path / "acme_engine.py").write_text(source, encoding="utf-8")
        (info / "METADATA").write_text(
            "Metadata-Version: 2.1\nName: acme\nVersion: 1.0\n", encoding="utf-8"
        )
        eps = "".join(f"{n} = acme_engine:PLUGIN\n" for n in names)
        (info / "entry_points.txt").write_text(f"[sverify.engines]\n{eps}", encoding="utf-8")
        code = (
            "from sverify import engines; found = engines.plugins(); "
            "print('acme' in found, found['duckdb'].engine)"
        )
        path = os.pathsep.join([str(tmp_path), *filter(None, sys.path)])
        done = subprocess.run(
            [sys.executable, "-W", "always", "-c", code],
            env={**os.environ, "PYTHONPATH": path},
            capture_output=True,
            text=True,
            encoding="utf-8",
        )
        assert done.returncode == 0, done.stderr
        return done.stdout + done.stderr

    return run


RECORD = (
    "from sverify.engines import EnginePlugin, PLUGIN_API\n"
    "PLUGIN = EnginePlugin(engine='acme', built_for=PLUGIN_API)\n"
)


def test_a_module_that_exits_is_a_plugin_that_did_not_load(package: Callable[..., str]) -> None:
    out = package("raise SystemExit(2)\n", "acme")
    assert out.startswith("False duckdb") and "did not load: SystemExit(2)" in out


@pytest.mark.parametrize(
    ("built", "said"),
    [
        ("profile=Profile(checker='check')", "`Profile.manifest` (`sverify manifest derive`)"),
        ("profile=Profile(versions=('1.2',))", "`header.versions` of the engine's manifest"),
        ("profile=Profile(version_range=('1', '2'))", "in `header.version_range` of the engine's"),
        ("profile=Profile(floor_division=True)", "`FLOOR` alone at `division_type`"),
        ("profile=Profile('m.json')", "`Profile` takes its optional fields by name"),
        ("sql=SQLFrontEnd('acme', print, 'v1')", "`SQLFrontEnd` takes its optional fields by name"),
        ("profile=Profile(colour=1)", "unexpected keyword argument 'colour'\n"),
    ],
)
def test_a_record_of_an_older_interface_says_what_replaces_its_field(
    package: Callable[..., str], built: str, said: str
) -> None:
    """It fails while its module loads, before sverify reads `built_for` (#6904)."""
    source = "from sverify.engines import EnginePlugin, Profile, SQLFrontEnd\n"
    out = package(f"{source}PLUGIN = EnginePlugin(engine='acme', built_for=21, {built})\n", "acme")
    assert out.startswith("False duckdb") and "did not load: " in out and said in out, out


def test_a_misnamed_entry_point_hides_no_other(package: Callable[..., str]) -> None:
    out = package(RECORD, "aaa", "acme")
    assert out.startswith("True duckdb") and "'aaa' (acme) registers the engine 'acme'" in out


def test_a_refused_records_dialect_is_refused_under_its_other_name() -> None:
    def lift(*_: Any) -> Any:
        pytest.fail("lifted")

    record = _acme(
        sql=SQLFrontEnd("sqlite", lift), refuses={("md55", "ROWS"): ("no such function", "")}
    )
    with sv.engines.installed(record):
        for ask in (
            lambda: _plugins.plugins()["acme"],
            lambda: _plugins.sql_front_end("sqlite"),
            lambda: _plugins.dialect_tables("sqlite", {"t": {"x": "int64"}}),
            lambda: _plugins.lift_sql("sqlite", "SELECT 1", {}, "portable"),
        ):
            with pytest.raises(PluginConflictError, match="lists refuses 'md55'"):
                ask()


def test_the_default_writer_is_checked_as_a_named_one(monkeypatch: pytest.MonkeyPatch) -> None:
    duck = _plugins.plugins()["duckdb"]

    def renamed() -> Dialect:
        return replace(dialect_of("duckdb"), name="acme")

    monkeypatch.setenv("SVERIFY_ENGINE", "acme")
    with sv.engines.installed(_acme(dialect=duck.dialect, runner=duck.runner)):
        for named in ("acme", None):
            with pytest.raises(PluginConflictError, match="writes SQL in a dialect named 'duckdb'"):
                dialect_of(named)
    with sv.engines.installed(_acme(dialect=renamed, runner=duck.runner)):
        assert dialect_of(None).name == "acme"
    refused = _acme(dialect=renamed, runner=duck.runner, refuses={("md55", "ROWS"): ("", "")})
    with sv.engines.installed(refused), pytest.raises(PluginConflictError, match="'md55'"):
        dialect_of(None)


def test_a_clash_with_a_record_in_code_says_what_can_be_done() -> None:
    """#6855: it said to uninstall one of them, and a record in code can't be."""
    own = replace(_plugins.plugins()["duckdb"], title="Mine")
    twice = _acme(), _acme(title="Other")
    for records, fix in (
        ((own,), "uninstall sverify-duckdb, or register"),
        (twice, "register one"),
    ):
        with (
            pytest.warns(_plugins.EnginePluginWarning, match=f"so {fix}"),
            sv.engines.installed(*records),
            pytest.raises(PluginConflictError, match=f"so {fix}"),
        ):
            _plugins.plugins()[records[0].engine]

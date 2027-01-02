"""The table of which engines run each function (`sverify._support`, #271)."""

import re
import subprocess
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from _repo import needs_repo
from sverify import _checker, _lean_tables, _support, _unsupported, black_box
from sverify.sql import Unsupported


def test_rows_are_functions_lean_writes() -> None:
    """Each function an engine refuses over a window frame (`EnginePlugin.refuses`) is
    one Lean writes (`Functions.lean`'s tables, from the snapshot), and every
    restricted one runs on DuckDB, but for a function that only the plans the checker
    rewrites for an engine hold (`ExactKind.calls`)."""
    from sverify import _plugins

    known = {r["name"] for r in _lean_tables.export("functions")} | black_box.NAMES
    listed = {n for p in _plugins.plugins().values() for n, _ in p.refuses}
    assert listed <= known, listed - known
    written = {
        row["fn"]
        for rows in _lean_tables.export("lowering-table").values()
        if isinstance(rows, list)
        for row in rows
        if row.get("written")
    }
    assert written == {"sverify_decimal_avg"}
    for name in _support.EXTRAS | black_box.NAMES:
        assert _support.supported(name, "duckdb") != (name in written), name


def _in_tree() -> dict[str, _checker.EngineEntry]:
    """What the checker states of the engines in the tree."""
    from sverify import _plugins

    found = _plugins.plugins()
    return {e: _checker.engine_entry(found[e]) for e in ("duckdb", "polars", "spark") if e in found}


def test_each_extra_is_one_an_engine_lists() -> None:
    """The extras are standard functions, and each is listed by an engine in the
    tree (ruling 409 R1), so none is refused everywhere."""
    entries = _in_tree().values()
    assert black_box.standard_names() >= _support.EXTRAS
    assert all(any(n in e.functions for e in entries) for n in _support.EXTRAS)
    assert all(any(n in e.window_functions for e in entries) for n in _support.WINDOW_EXTRAS)


def test_the_extras_give_the_lists_verdicts() -> None:
    """Parity (ruling 409 R1-3, R1-4): for every engine in the tree and
    every standard function, black box or listed name, `supported` and
    `window_supported` are what the union of the engines' lists gave before #3653."""
    entries = _in_tree()

    def old(name: str, engine: str, field: str) -> bool:
        restricted = frozenset().union(*(getattr(e, field) for e in entries.values()))
        listed = name not in restricted or name in getattr(entries[engine], field)
        return name not in entries[engine].refused and listed

    names = black_box.standard_names() | black_box.NAMES
    names |= {n for e in entries.values() for n in (*e.functions, *e.window_functions)}
    for engine in entries:
        for name in names:
            was = old(name, engine, "functions")
            assert _support.supported(name, engine) == was, (name, engine)
            win = was and old(name, engine, "window_functions")
            assert _support.window_supported(name, engine) == win, (name, engine)


@pytest.mark.parametrize("listed", ["add", "median", "variance"])
def test_a_plugins_list_changes_no_other_engine(
    monkeypatch: pytest.MonkeyPatch, state_engine: Callable[..., None], listed: str
) -> None:
    """Isolation (ruling 409, #3653): an engine that lists a function, a portable one
    or an extra, grants it to its own engine and changes nothing for the others."""
    import dataclasses

    from sverify import _plugins

    found = {e: p for e, p in _plugins.plugins().items() if e in _in_tree()}
    names = black_box.standard_names() | black_box.NAMES
    before = {(n, e): (_support.supported(n, e), _support.window_supported(n, e))
              for e in found for n in names}  # fmt: skip
    fake = dataclasses.replace(
        found["duckdb"],
        engine="fake",
        refuses={},
    )
    state_engine("fake", functions=frozenset({listed}), window_functions=frozenset({listed}))
    monkeypatch.setattr(_plugins, "plugins", lambda: {**found, "fake": fake})
    after = {(n, e): (_support.supported(n, e), _support.window_supported(n, e))
             for e in found for n in names}  # fmt: skip
    assert after == before
    assert _support.supported(listed, "fake")


def plan(name: str, key: str = "scalarFunction", anchor: int = 7) -> dict:
    """A plan that declares `add` and `name`, and calls `name`."""
    call = {"arguments": []} if anchor == 0 else {"functionReference": anchor, "arguments": []}
    return {
        "extensions": [
            {"extensionFunction": {"functionAnchor": 1, "name": "add"}},
            {"extensionFunction": {"functionAnchor": anchor, "name": f"{name}:str"}},
        ],
        "relations": [{"root": {"input": {"project": {"expressions": [{key: call}]}}}}],
    }


@pytest.mark.parametrize("dialect", ["spark", "snowflake", "Polars"])
@pytest.mark.parametrize("name", ["flatten"])
def test_duckdb_only(name: str, dialect: str) -> None:
    label = re.escape(_support._LABELS.get(name, name))
    with pytest.raises(
        Unsupported,
        match=f"^{label} runs on duckdb only: run it with engine='duckdb' "
        f"\\({dialect} does not run it yet; "
        f"{re.escape(_unsupported.not_yet(dialect))}\\)$",
    ):
        _support.check(plan(name, "measure"), dialect, Unsupported)
    _support.check(plan(name, "measure"), "duckdb", Unsupported)


def test_list_prepend_runs_on_polars_and_spark_not_snowflake() -> None:
    """A list of computed values (ruling 372): DuckDB, Polars and Spark run it; the writers
    read only the constructor's form, so the gate stays per function."""
    label = re.escape(_support._LABELS["list_prepend"])
    with pytest.raises(
        Unsupported,
        match=f"^{label} runs on duckdb, polars and spark only: run it with engine='duckdb' "
        f"\\(snowflake does not run it yet; "
        f"{re.escape(_unsupported.not_yet('snowflake'))}\\)$",
    ):
        _support.check(plan("list_prepend", "measure"), "snowflake", Unsupported)
    for engine in ("duckdb", "polars", "spark"):
        _support.check(plan("list_prepend", "measure"), engine, Unsupported)


def test_some_engines() -> None:
    """A function DuckDB, Polars and Spark run (#2540), and a digest Polars has none of."""
    with pytest.raises(
        Unsupported,
        match=r"^re_extract\(\) \(SQL regexp_extract\) runs on duckdb, polars and spark only: "
        r"run it with engine='duckdb' \(snowflake does not run it yet; ",
    ):
        _support.check(plan("regexp_extract"), "snowflake", Unsupported)
    for engine in ("polars", "spark"):
        _support.check(plan("regexp_extract"), engine, Unsupported)
        _support.check(plan("median", "measure"), engine, Unsupported)
    with pytest.raises(
        Unsupported,
        match=r"^median\(\) \(SQL median\) runs on duckdb, polars and spark only: ",
    ):
        _support.check(plan("median", "measure"), "snowflake", Unsupported)
    with pytest.raises(
        Unsupported,
        match=r"^hexdigest\('md5'\) \(SQL md5\): Polars has no md5 "
        r"\(polars-string-functions-missing\); run it with engine='duckdb' ",
    ):
        _support.check(plan("md5"), "polars", Unsupported)


def test_messages() -> None:
    bb = sorted(black_box.NAMES)[0]
    assert _support.refusal(bb, "spark") == black_box.refusal(bb, "spark")
    assert _support.supported("sverify_pair", "polars")
    assert _support.refusal("sverify_raise", "snowflake").endswith(
        ": Snowflake's SQL of the date guards grows past what it runs: a date from "
        "columns writes 208 MB of nested CASEs; run it with engine='duckdb' "
        "(see #2849, https://github.com/AlexanderNenninger/sverify/issues/2849)"
    )


def test_engine_specific_rows() -> None:
    assert _support.supported("array_agg", "Polars")
    assert _support.supported("array_agg", "spark")
    assert _support.supported("ntile", "spark")
    assert not _support.supported("sverify_raise", "snowflake")
    assert _support.supported("add:i64_i64", "snowflake")


def test_only_called_functions() -> None:
    """Lean declares every function; only the calls count."""
    declared = plan("md5")
    declared["relations"] = []
    _support.check(declared, "spark", Unsupported)


def test_anchor_zero() -> None:
    """Protobuf JSON leaves out anchor 0."""
    with pytest.raises(Unsupported, match="sha256"):
        _support.check(plan("sha256", anchor=0), "Polars", Unsupported)


def test_a_refusal_with_no_installed_engine_names_an_exit(monkeypatch):
    """#1495: no engine runs the function (none installed): no IndexError."""
    monkeypatch.setattr(_support, "_runs", lambda *_: False)
    text = _support.refusal("regexp_extract", "duckdb")
    assert "no installed engine runs it" in text
    assert "rewrite the step" in text and "pip install" not in text


def test_a_window_runs_where_its_engine_lists_it():
    """`group_concat` over a window runs where its engine lists it: DuckDB,
    Polars and Spark (#2540), not Snowflake's profile, which has no
    `group_concat` at all."""
    window = plan("string_agg", "windowFunction")
    with pytest.raises(Unsupported, match=r"runs on duckdb, polars and spark only: "):
        _support.check(window, "snowflake", Unsupported)
    for engine in ("duckdb", "polars", "spark"):
        _support.check(window, engine, Unsupported)


def two_calls(first: str, second: str) -> dict:
    """A plan that calls `first`, then `second`, in one projection."""
    return {
        "extensions": [
            {"extensionFunction": {"functionAnchor": 7, "name": f"{first}:str"}},
            {"extensionFunction": {"functionAnchor": 8, "name": f"{second}:str"}},
        ],
        "relations": [
            {
                "root": {
                    "input": {
                        "project": {
                            "expressions": [
                                {"scalarFunction": {"functionReference": 7, "arguments": []}},
                                {"scalarFunction": {"functionReference": 8, "arguments": []}},
                            ]
                        }
                    }
                }
            }
        ],
    }


@pytest.mark.parametrize(
    ("first", "second"), [("list_prepend", "flatten"), ("flatten", "list_prepend")]
)
def test_the_first_refusal_in_plan_order_is_reported(first: str, second: str) -> None:
    """`check` walks the plan in document order (`objects(…, ordered=True)`,
    #2855): of two calls Snowflake refuses, the first one written is named."""
    label = re.escape(_support._LABELS.get(first, first))
    with pytest.raises(Unsupported, match=f"^{label} runs on duckdb"):
        _support.check(two_calls(first, second), "snowflake", Unsupported)


@pytest.mark.parametrize("name", ["arg_min", "arg_max"])
def test_argmin_and_argmax_run_where_their_written_first_does(name: str) -> None:
    """`arg_min`/`arg_max` reach the writers as an ordered `first`, which DuckDB,
    Polars and Spark run (#2540): the gate reads the plan before Lean writes it."""
    for engine in ("duckdb", "polars", "spark"):
        _support.check(plan(name, "measure"), engine, Unsupported)
    with pytest.raises(Unsupported, match="runs on duckdb, polars and spark only"):
        _support.check(plan(name, "measure"), "snowflake", Unsupported)


@needs_repo
def test_every_name_the_model_writes_is_standard() -> None:
    """Each `sverify_` function the Lean sources name, a guard included, is a
    standard function or a black box, so no engine refuses it for being
    unlisted (#3653: `sverify_and` and `sverify_or` were)."""
    root = Path(__file__).resolve().parents[2]
    out = subprocess.run(
        ["git", "grep", "-ohE", '"sverify_[a-z_0-9]+"', "--", "*.lean"],
        cwd=root, capture_output=True, text=True, check=True,
    )  # fmt: skip
    names = {n.strip('"') for n in out.stdout.split()}
    known = black_box.standard_names() | black_box.NAMES
    assert names, "the Lean sources name no sverify_ function"
    assert names <= known, names - known


@pytest.mark.parametrize(
    ("name", "engine", "why"),
    [
        ("atan2", "spark", "Spark's ATAN2 adds 0.0 to its arguments, so -0.0 is 0.0 (zero_sign)"),
        ("atan2", "snowflake", "Snowflake's ATAN2 is not documented to be C's libm"),
        (
            "ln",
            "snowflake",
            "Snowflake's LN is not documented to be C's libm, which the Lean model uses",
        ),
        (
            "bitwise_shift_left",
            "snowflake",
            "Snowflake's bit shifts are not 64-bit (bitwise_shift_left)",
        ),
    ],
)
def test_a_function_refused_for_good_says_why_and_to_rewrite(name, engine, why):
    """#5005: the manifest alone states such a refusal. Its text is what the
    dialect's own list gave, both before the plan is written and where a
    writer's hook asks for the function."""
    pytest.importorskip(f"sverify_{engine}")
    with pytest.raises(Unsupported) as e:
        _support.check(plan(name), engine, Unsupported)
    assert str(e.value) == f"{why}; rewrite this step"
    assert (e.value.why, e.value.hint) == (why, "rewrite this step")
    _support.check(plan(name), engine, for_good=False)
    from sverify.sql import dialect_of

    with pytest.raises(Unsupported) as hook:
        dialect_of(engine).fn(name, "a", "b")
    assert str(hook.value) == str(e.value)


@pytest.mark.parametrize(
    ("tracked", "said"),
    [
        ({}, "acme's package refuses md5: no MD5 \\(MYDB-12\\); rewrite this step$"),
        ({"ids": ("acme-no-md5",)}, "no MD5 .*; run it with engine='duckdb' \\(see acme-no-md5 in"),
        ({"issue": 7}, "no MD5 .*; run it with engine='duckdb' \\(see #7, https://"),
    ],
    ids=["nothing", "a fact", "an issue"],
)
def test_what_tracks_a_refusal_gives_its_hint(
    install_plugins: Callable[..., None],
    state_engine: Callable[..., None],
    tracked: dict[str, Any],
    said: str,
) -> None:
    """Ruling 688, D-1 and F-5: without a tracker sverify says whose word the refusal is."""
    from sverify.engines import PLUGIN_API, EnginePlugin, Runner

    stated: dict[str, Any] = {"ids": (), "issue": None, **tracked}
    row = _checker.RefusedFunction("md5", "no MD5 (MYDB-12)", **stated)
    state_engine("acme", refused={"md5": row})
    install_plugins(
        ("acme", EnginePlugin(engine="acme", runner=Runner(run=print), built_for=PLUGIN_API))
    )
    with pytest.raises(Unsupported, match=said):
        _support.check(plan("md5"), "acme", Unsupported)


def test_snowflake_refuses_every_elementary_function_and_shift():
    """Its manifest names them; one added to the function table is refused too."""
    from sverify.sql.core import BITWISE, FMATH

    pytest.importorskip("sverify_snowflake")
    for name in (*FMATH, "atan2", *(f for f in BITWISE if "shift" in f)):
        assert _support.reason(name, "snowflake"), name

"""`substrait-check`'s own command line (#2239): `--help`, and the usage
errors for an unknown flag or a file it can't read."""

from __future__ import annotations

import json
import math
import subprocess
from pathlib import Path

import pytest

from sverify._checker import decode_double
from sverify._lean_eval import literal, parse_rows
from sverify.engine import checker_path

# The flags `sverify` and its tools call the checker with: their names stay.
CALLED = [
    "--assumed", "--build", "--contract", "--delta", "--dependencies", "--eval-choices",
    "--functions", "--lift-table", "--lowering-table", "--may-raise", "--options", "--outcomes",
    "--outcomes-duckdb", "--outcomes-polars", "--outcomes-spark", "--profile-diff", "--raises",
    "--realizability", "--rows", "--rows-codes",
    "--serve", "--shard", "--transfer", "--version", "--write", "--write-sorts",
]  # fmt: skip


def run(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [str(checker_path()), *args], capture_output=True, text=True, timeout=60, check=False
    )


@pytest.mark.parametrize("flag", ["--help", "-h"])
def test_help_lists_every_flag_in_groups(flag: str) -> None:
    done = run(flag)
    assert done.returncode == 0 and done.stderr == ""
    page = done.stdout
    for group in ("Checking a plan:", "Diagnostics:", "Serving:", "Tables and coverage:"):
        assert group in page
    assert "Example:" in page
    flags = {line.split()[0] for line in page.splitlines() if line.startswith("  --")}
    assert set(CALLED) <= flags


def test_an_unknown_flag_is_a_usage_error() -> None:
    done = run("--nope")
    assert done.returncode == 2 and done.stdout == ""
    assert done.stderr.splitlines() == [
        "substrait-check: unknown option --nope",
        "Run substrait-check --help for the flags.",
    ]
    assert run("--nope", "plan.json").returncode == 2


@pytest.mark.parametrize("args", [(), ("--write",), ("--version", "plan.json"), ("a", "b", "c")])
def test_a_misused_flag_is_a_usage_error(args: tuple[str, ...]) -> None:
    done = run(*args)
    assert done.returncode == 2 and "uncaught exception" not in done.stderr


@pytest.mark.parametrize("args", [(), ("--write",)])
def test_a_missing_file_names_it(tmp_path: Path, args: tuple[str, ...]) -> None:
    missing = tmp_path / "missing.json"
    done = run(*args, str(missing))
    assert done.returncode == 2 and done.stdout == ""
    [line] = done.stderr.splitlines()
    assert line.startswith(f"substrait-check: cannot read {missing}: ")


def test_a_checker_without_may_raise_fails_loudly(monkeypatch: pytest.MonkeyPatch) -> None:
    """`--may-raise` is read only by `sverify_dev` (the replay's and the fuzz's
    oracle), so it carries no protocol bump: a checker older than the mode
    answers with its usage error, and `lean_may_raise` raises it, naming the
    mode, rather than returning no issue."""
    from sverify import _lean_eval

    def old_checker(flags: tuple[str, ...], plan_json: str) -> tuple[int, str, str]:
        return 2, "", f"substrait-check: unknown option {flags[0]}\n"

    monkeypatch.setattr(_lean_eval, "run_checker", old_checker)
    with pytest.raises(subprocess.CalledProcessError) as raised:
        _lean_eval.lean_may_raise("{}")
    assert raised.value.returncode == 2
    assert "unknown option --may-raise" in raised.value.stderr
    # The checker itself answers an unknown mode so (`--nope` above).
    assert run("--may-raise-nope", "plan.json").returncode == 2


#: Doubles a six-decimal rendering loses or merges.
DOUBLES = [0.1, 0.30000000000000004, 1e-7, 5e-324, -0.0, math.inf, math.nan, 1e300]


def test_rows_codes_prints_doubles_as_codes_and_rows_prints_them_as_before(
    tmp_path: Path,
) -> None:
    """`--rows-codes` is `--rows` with each double as its integer code, so a
    test reads every bit; `--rows` itself prints six decimals and a `d`."""
    plan = {
        "relations": [
            {
                "root": {
                    "names": ["c0"],
                    "input": {
                        "read": {
                            "baseSchema": {"names": ["c0"], "struct": {"types": [{"fp64": {}}]}},
                            "virtualTable": {
                                "expressions": [{"fields": [literal(x)]} for x in DOUBLES]
                            },
                        }
                    },
                }
            }
        ]
    }
    file = tmp_path / "plan.json"
    file.write_text(json.dumps(plan))
    default = run("--rows", str(file))
    assert default.returncode == 0, default.stderr
    printed = [line for line in default.stdout.splitlines() if line.startswith("  (")]
    assert printed[:2] == ["  (0.100000d)", "  (0.300000d)"]
    codes = run("--rows-codes", str(file))
    assert codes.returncode == 0, codes.stderr
    got = [decode_double(code) for (code,) in parse_rows(codes.stdout)]
    assert [(math.copysign(1, g), g) if not math.isnan(g) else "nan" for g in got] == [
        (math.copysign(1, x), x) if not math.isnan(x) else "nan" for x in DOUBLES
    ]


def test_rows_are_read_from_the_last_rows_header():
    """A plan's text before the rows, or a cell, can hold `rows (`: the rows are
    the N lines after the last line `rows (N):` (#4354, T30)."""
    out = "\n".join(
        [
            'plan: read "rows (9):" ...',
            "rows (2):",
            '  ("rows (", 1)',
            '  ("b", 2)',
            "",
        ]
    )
    assert parse_rows(out) == [("rows (", 1), ("b", 2)]
    with pytest.raises(ValueError, match="no rows section"):
        parse_rows("roundtrip: ok\n")

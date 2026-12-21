"""The dbt replay's crash gate (`python/scripts/ci/dbt_replay_crashed.py`, #4196)."""

import importlib.util
import subprocess
import sys

import pytest

from _repo import ROOT, needs_repo

pytestmark = needs_repo

SCRIPT = ROOT / "python" / "scripts" / "ci" / "dbt_replay_crashed.py"

OUTCOMES = [
    "dbt-utils: not_empty_string_test_nullcheck.a51d259bb5: not proved/pass -> not checked/pass\n",
    "dbt-utils: expect_table_columns.078611f042: proved/pass -> not checked/pass\n",
]
# As #4182's first run printed it: an exception in a `__del__`, which Python reports and ignores.
IGNORED = [
    "Exception ignored in: <function Comparable.__del__ at 0x79be1a5d5da0>\n",
    "Traceback (most recent call last):\n",
    '  File ".../ibis/common/bases.py", line 172, in __del__\n',
    "    eqs2 = self.__cache__[id2]\n",
    "KeyError: 133856880049232\n",
]
CRASH = [
    "Traceback (most recent call last):\n",
    '  File ".../sverify_dbt/replay.py", line 1, in <module>\n',
    "RuntimeError: boom\n",
]
WHILE = ["Exception ignored while finalizing generator:\n", *IGNORED[1:]]
LOST = ["dbt-utils: not_empty_string_test.a41c0bc021: proved/pass -> None/None\n"]
LOST_NOT_RUN = ["dbt-core: t.a41c0bc021: proved/not run -> None/None\n"]  # dbt's value has a space


@pytest.fixture(scope="module")
def gate():
    spec = importlib.util.spec_from_file_location("dbt_replay_crashed", SCRIPT)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize(
    ("lines", "crashed"),
    [
        (OUTCOMES, False),
        (IGNORED + OUTCOMES, False),
        (OUTCOMES + IGNORED + OUTCOMES, False),
        (WHILE + OUTCOMES, False),
        (OUTCOMES + CRASH, True),
        (IGNORED + CRASH, True),
        (OUTCOMES + LOST, True),
        (OUTCOMES + LOST_NOT_RUN, True),
    ],
    ids=[
        "outcomes",
        "ignored",
        "ignored-between",
        "ignored-while",
        "crash",
        "crash-after-ignored",
        "lost-record",
        "lost-not-run-record",
    ],
)
def test_a_crash_fails_and_an_ignored_exception_does_not(gate, lines, crashed):
    assert gate.crashed(lines) is crashed


def test_the_script_exits_1_on_a_crash(tmp_path):
    for lines, code in [(IGNORED + OUTCOMES, 0), (OUTCOMES + CRASH, 1)]:
        (tmp_path / "replay.txt").write_text("".join(lines), encoding="utf-8")
        run = [sys.executable, str(SCRIPT), str(tmp_path / "replay.txt")]
        assert subprocess.run(run, check=False).returncode == code

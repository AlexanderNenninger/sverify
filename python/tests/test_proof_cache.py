"""The checker's answers on disk (`sverify._proof_cache`, #825) and the
long-running checker process (#182).

Each test has a cache of its own. `_new_process` drops this process's memo,
as a new `sverify check` would start without it.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import textwrap
import warnings
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import ibis
import pytest
from ibis import _

import sverify as sv
from sverify import _checker, _proof_cache, _stages
from sverify import engine as E
from sverify.ibis_substrait import to_substrait_json

T = ibis.table({"id": "int64", "x": "int64"}, name="t")


@pytest.fixture(autouse=True)
def cache(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    root = tmp_path / "cache"
    monkeypatch.setenv("SVERIFY_CACHE_DIR", str(root))
    monkeypatch.delenv("SVERIFY_CACHE", raising=False)
    _new_process()
    yield root
    _new_process()


def _new_process() -> None:
    E._run_checker.cache_clear()
    _proof_cache._private_dir.cache_clear()


def _verify(query: ibis.Table, **kw: Any) -> tuple[sv.Report, _stages.Timings]:
    with _stages.timing() as t:
        report = sv.verify(query, requires={"t": [_.x >= 0]}, ensures=[_.y >= 0], **kw)
    return report, t


def _query(k: int = 1) -> ibis.Table:
    return T.mutate(y=_.x * k)


def _entries(root: Path) -> list[Path]:
    return sorted(root.rglob("*.json"))


def test_an_unchanged_transform_is_not_proved_again(cache: Path) -> None:
    first, t1 = _verify(_query())
    assert t1.calls["checker"] >= 1 and first.verdict == sv.Verdict.PROVED
    assert _entries(cache)
    _new_process()
    second, t2 = _verify(_query())
    assert t2.calls["checker"] == 0
    assert t2.hits["disk"] >= 1
    assert second.verdict == sv.Verdict.PROVED == first.verdict == sv.Verdict.PROVED
    assert [c.value for c in second.ensures] == [c.value for c in first.ensures]


def test_within_a_process_the_memo_answers(cache: Path) -> None:
    _verify(_query())
    _, t = _verify(_query())
    assert t.calls["checker"] == 0 and t.hits["memo"] >= 1


def test_a_changed_plan_misses(cache: Path) -> None:
    _verify(_query(1))
    _new_process()
    report, t = _verify(_query(-1))
    assert t.calls["checker"] >= 1
    assert report.verdict == sv.Verdict.UNPROVED


def test_a_changed_condition_misses(cache: Path) -> None:
    _verify(_query())
    _new_process()
    with _stages.timing() as t:
        report = sv.verify(_query(), requires={"t": [_.x >= 1]}, ensures=[_.y >= 1])
    assert t.calls["checker"] >= 1 and report.verdict == sv.Verdict.PROVED


def test_a_changed_profile_misses(cache: Path) -> None:
    _verify(_query())
    _new_process()
    report, t = _verify(_query(), semantics="polars")
    assert t.calls["checker"] >= 1
    assert report.semantics == "portable"  # polars is pending (#271)


def test_another_version_misses(cache: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _verify(_query())
    _new_process()
    monkeypatch.setattr(_proof_cache, "_version", lambda: "0.0.0-other")
    _, t = _verify(_query())
    assert t.calls["checker"] >= 1


def test_another_checker_build_misses(cache: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _verify(_query())
    _new_process()
    monkeypatch.setattr(_proof_cache, "binary_hash", lambda binary: "0" * 64)
    _, t = _verify(_query())
    assert t.calls["checker"] >= 1
    # Each build keeps its entries apart.
    builds = {p.name for p in (cache / "checker").iterdir()}
    assert len(builds) == 2


def test_the_binary_hash_follows_its_content(tmp_path: Path) -> None:
    f = tmp_path / "substrait-check"
    f.write_bytes(b"one build")
    a = _proof_cache.binary_hash(_proof_cache.build(str(f)))
    f.write_bytes(b"another build")
    os.utime(f, ns=(1, 1))
    assert _proof_cache.binary_hash(_proof_cache.build(str(f))) != a


@pytest.mark.parametrize("when", ["before the hash", "while it answers", "in place"])
def test_an_answer_is_never_kept_under_another_build(
    cache: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, when: str
) -> None:
    """The checker's file is replaced while it is in use, as by an upgrade (#6854)."""
    checker = tmp_path / "substrait-check"
    checker.write_bytes(b"one build")
    path, request = str(checker), (("--contract",), "{}")

    def replace() -> None:
        new = checker if when == "in place" else tmp_path / "new"
        new.write_bytes(b"another build")
        os.utime(new, ns=(1, 1))
        os.replace(new, checker)

    def ask(*_: Any) -> tuple[int, str, str]:
        if when != "before the hash":
            replace()
        return 0, "the old build's", ""

    build = _proof_cache.build(path)
    if when == "before the hash":
        replace()
    monkeypatch.setattr(_checker._CHECKER, "ask", ask)
    assert _checker._run_checker(path, build, *request, ()) == (0, "the old build's", "")
    assert _proof_cache.build(path) != build and not _entries(cache)
    # The new build's own answer is kept.
    monkeypatch.setattr(_checker._CHECKER, "ask", lambda *_: (0, "the new build's", ""))
    build = _proof_cache.build(path)
    _checker._run_checker(path, build, *request, ())
    assert _proof_cache.get(build, *request) == (0, "the new build's", "")


def test_one_request_never_answers_another() -> None:
    path = _proof_cache.build(str(E.checker_path()))
    _proof_cache.put(path, ("--contract",), '{"a": 1}', (0, "A", ""))
    assert _proof_cache.get(path, ("--contract",), '{"a": 1}') == (0, "A", "")
    assert _proof_cache.get(path, ("--contract",), '{"a": 2}') is None
    assert _proof_cache.get(path, ("--write",), '{"a": 1}') is None


def test_a_damaged_entry_is_a_miss(cache: Path) -> None:
    first, _ = _verify(_query())
    for entry in _entries(cache):
        entry.write_text('{"answer": [0, "trunc')
    _new_process()
    second, t = _verify(_query())
    assert t.calls["checker"] >= 1
    assert second.verdict == sv.Verdict.PROVED == first.verdict == sv.Verdict.PROVED


def test_evaluation_requests_are_not_kept() -> None:
    path = _proof_cache.build(str(E.checker_path()))
    _proof_cache.put(path, ("--eval-spec",), "{}", (0, "rows", ""))
    assert _proof_cache.get(path, ("--eval-spec",), "{}") is None


@pytest.mark.parametrize("off", ["off", "0", "false"])
def test_the_cache_can_be_turned_off(
    cache: Path, monkeypatch: pytest.MonkeyPatch, off: str
) -> None:
    monkeypatch.setenv("SVERIFY_CACHE", off)
    _verify(_query())
    assert not cache.exists()
    _new_process()
    _, t = _verify(_query())
    assert t.calls["checker"] >= 1


def test_the_default_directory(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.delenv("SVERIFY_CACHE_DIR")
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "xdg"))
    assert _proof_cache.cache_dir() == tmp_path / "xdg" / "sverify"
    monkeypatch.delenv("XDG_CACHE_HOME")
    assert _proof_cache.cache_dir() == Path.home() / ".cache" / "sverify"


def test_an_unwritable_cache_is_skipped(cache: Path) -> None:
    cache.write_text("a file where the directory would be", encoding="utf-8")
    report, _ = _verify(_query())
    assert report.verdict == sv.Verdict.PROVED


def test_an_entry_answers_only_its_own_request() -> None:
    """An entry copied to another request's name is a miss (#3689)."""
    path = _proof_cache.build(str(E.checker_path()))
    _proof_cache.put(path, ("--contract",), '{"a": 1}', (0, "proved", ""))
    _proof_cache.put(path, ("--contract",), '{"a": 2}', (0, "unproved", ""))
    proved = _proof_cache._entry(path, ("--contract",), '{"a": 1}')
    unproved = _proof_cache._entry(path, ("--contract",), '{"a": 2}')
    assert proved and unproved
    unproved[0].write_bytes(proved[0].read_bytes())
    assert _proof_cache.get(path, ("--contract",), '{"a": 2}') is None


posix = pytest.mark.skipif(not hasattr(os, "getuid"), reason="user ids are POSIX's")


@posix
def test_the_cache_is_the_users_own(cache: Path) -> None:
    """Only the user can read or write the directories (#3689)."""
    _verify(_query())
    dirs = [cache, *(p for p in cache.rglob("*") if p.is_dir())]
    assert len(dirs) == 4
    assert {p.stat().st_mode & 0o777 for p in dirs} == {0o700}


@posix
def test_the_users_own_shared_cache_becomes_private(cache: Path) -> None:
    """A cache directory the user owns that its group may write, as an earlier
    sverify made it under a umask of 002, loses the group's write and stays
    in use, without a warning (#3689)."""
    cache.mkdir()
    cache.chmod(0o775)
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        _verify(_query())
        _new_process()
        _, t = _verify(_query())
    assert cache.stat().st_mode & 0o777 == 0o755
    assert t.calls["checker"] == 0


@posix
def test_a_cache_another_user_owns_is_skipped(cache: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Whoever writes the cache decides verdicts, so a cache directory another
    user owns is neither read nor written (#3689)."""
    _verify(_query())
    _new_process()
    uid = os.getuid()
    monkeypatch.setattr(os, "getuid", lambda: uid + 1)
    with pytest.warns(UserWarning, match="proof cache skips"):
        report, t = _verify(_query())
    assert t.calls["checker"] >= 1
    assert report.verdict == sv.Verdict.PROVED


@posix
def test_an_entry_others_may_write_is_a_miss(cache: Path) -> None:
    _verify(_query())
    _new_process()
    for entry in _entries(cache):
        entry.chmod(0o664)
    _, t = _verify(_query())
    assert t.calls["checker"] >= 1


@posix
def test_only_the_users_own_files_are_private() -> None:
    def st(mode: int, uid: int) -> os.stat_result:
        return os.stat_result((mode, 0, 0, 1, uid, 0, 0, 0, 0, 0))

    me = os.getuid()
    assert _proof_cache._private(st(0o100600, me))
    assert _proof_cache._private(st(0o40755, me))
    assert not _proof_cache._private(st(0o100600, me + 1))
    assert not _proof_cache._private(st(0o100620, me))
    assert not _proof_cache._private(st(0o40777, me))


def test_processes_share_the_cache(cache: Path) -> None:
    script = textwrap.dedent(
        """
        import ibis, sverify as sv
        from ibis import _
        from sverify import _stages
        t = ibis.table({"id": "int64", "x": "int64"}, name="t")
        with _stages.timing() as s:
            r = sv.verify(t.mutate(y=_.x), requires={"t": [_.x >= 0]}, ensures=[_.y >= 0])
        print(r.verdict == sv.Verdict.PROVED, s.calls["checker"], s.hits["disk"])
        """
    )
    env = {**os.environ, "SVERIFY_CACHE_DIR": str(cache)}
    procs = [
        subprocess.Popen([sys.executable, "-c", script], env=env, stdout=subprocess.PIPE, text=True)
        for _ in range(2)  # two writers race for the same entries
    ]
    outs = [p.communicate(timeout=300)[0].split() for p in procs]
    assert all(p.returncode == 0 for p in procs)
    assert all(o[0] == "True" for o in outs)
    for entry in _entries(cache):
        json.loads(entry.read_text())
    again = subprocess.run(
        [sys.executable, "-c", script], env=env, capture_output=True, text=True, check=True
    ).stdout.split()
    assert again == ["True", "0", again[2]] and int(again[2]) >= 1


class _Interrupt(BaseException):
    pass


def test_an_interrupted_request_does_not_poison_the_checker(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A request interrupted after it was sent (the CLI's alarm, Ctrl-C)
    leaves its answer in the pipe: the process is ended, so the next
    request reads its own answer."""
    monkeypatch.setenv("SVERIFY_CACHE", "off")
    a = to_substrait_json(_query(1))
    b = to_substrait_json(T.filter(_.x > 0))
    want_b = E._CHECKER.ask((), b)
    assert want_b != E._CHECKER.ask((), a)
    proc = E._CHECKER.proc
    assert proc is not None

    real = proc.stdout

    class Stdout:
        def __getattr__(self, name: str) -> object:
            return getattr(real, name)

        def readline(self) -> bytes:
            raise _Interrupt

    monkeypatch.setattr(proc, "stdout", Stdout())
    with pytest.raises(_Interrupt):
        E._CHECKER.ask((), a)
    monkeypatch.undo()
    assert E._CHECKER.proc is None
    assert proc.poll() is not None
    assert E._CHECKER.ask((), b) == want_b
    assert E._CHECKER.proc is not proc


def test_the_checker_process_is_reused() -> None:
    plan = to_substrait_json(_query())
    E._CHECKER.ask((), plan)
    proc = E._CHECKER.proc
    E._CHECKER.ask(("--write",), plan)
    assert E._CHECKER.proc is proc

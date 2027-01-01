"""Which build the checker is (`substrait-check --build`): a report says
whether the generated proofs behind it were checked (#1484)."""

from __future__ import annotations

import json
import stat
import sys
from pathlib import Path

import ibis
import pytest
from ibis import _

import sverify as sv
from sverify import _checker, _proof_cache
from sverify._meta import VERSION
from sverify.report import UNCHECKED_CHECKER, Report

orders = ibis.table({"id": "int64", "total": "int64"}, name="orders")
BOUNDED = {"orders": [_.total >= 0, _.total < 1000, sv.unique("id")]}


def _verify(monkeypatch: pytest.MonkeyPatch, answer: bool | None) -> Report:
    monkeypatch.setattr(_checker, "_generated_proofs", lambda path, build: answer)
    monkeypatch.setenv("SVERIFY_CACHE", "off")
    _checker._run_checker.cache_clear()
    return sv.verify(
        orders.select("id", d=_.total * 2), requires=BOUNDED, ensures=[_.d >= 0, sv.unique("id")]
    )


def test_checked_build(monkeypatch: pytest.MonkeyPatch) -> None:
    report = _verify(monkeypatch, True)
    assert report.verdict == sv.Verdict.PROVED and str(report).splitlines()[0] == "proved"
    assert UNCHECKED_CHECKER not in report.details()
    assert json.loads(report.to_json())["checker"]["generated_proofs"] is True


def test_unchecked_build_names_itself(monkeypatch: pytest.MonkeyPatch) -> None:
    report = _verify(monkeypatch, False)
    assert report.verdict == sv.Verdict.PROVED
    assert str(report).splitlines()[0] == report.details().splitlines()[0] == "proved"
    assert UNCHECKED_CHECKER in report.details().splitlines()
    back = Report.from_json(report.to_json())
    assert UNCHECKED_CHECKER in back.details().splitlines()
    assert json.loads(back.to_json())["checker"] == json.loads(report.to_json())["checker"]
    assert json.loads(back.to_json())["checker"]["generated_proofs"] is False


def test_unknown_build_is_null(monkeypatch: pytest.MonkeyPatch) -> None:
    report = _verify(monkeypatch, None)
    assert str(report).splitlines()[0] == "proved"
    assert json.loads(report.to_json())["checker"]["generated_proofs"] is None


def test_report_without_the_field_reads() -> None:
    """A report an earlier 1.x wrote has no `checker` key."""
    doc = json.loads(
        sv.verify(orders.select("id"), requires=BOUNDED, ensures=[sv.unique("id")]).to_json()
    )
    del doc["checker"]
    assert Report.from_json(doc)._generated_proofs is None


def _fake(tmp_path: Path, text: str) -> str:
    if sys.platform == "win32":
        pytest.skip("a fake checker is a /bin/sh script, which Windows cannot run")
    path = tmp_path / "substrait-check"
    path.write_text(f"#!/bin/sh\necho '{text}'\n")
    path.chmod(path.stat().st_mode | stat.S_IEXEC)
    return str(path)


@pytest.mark.parametrize(
    ("text", "want"),
    [
        ("generated proofs checked", True),
        ("generated proofs unchecked", False),
        ("something else", None),
    ],
)
def test_reads_the_build_once_per_binary(tmp_path: Path, text: str, want: bool | None) -> None:
    path = _fake(tmp_path, text)
    _checker._generated_proofs.cache_clear()
    build = _checker._build(path)
    assert _checker._generated_proofs(path, build) is want
    assert _checker._generated_proofs(path, build) is want
    assert _checker._generated_proofs.cache_info().hits == 1


def test_missing_binary_is_unknown(tmp_path: Path) -> None:
    _checker._generated_proofs.cache_clear()
    assert _checker._generated_proofs(str(tmp_path / "nope"), None) is None


def test_the_report_names_its_checker(monkeypatch: pytest.MonkeyPatch) -> None:
    """The JSON records the checker's SHA-256 and where it comes from, never
    its path (#3705)."""
    path = _checker.checker_path()
    monkeypatch.delenv("SVERIFY_CHECKER", raising=False)
    monkeypatch.setattr(_checker, "_checker_source", lambda: (path, "bundled"))
    checker = json.loads(_verify(monkeypatch, True).to_json())["checker"]
    assert checker == {
        "sverify": VERSION,
        "generated_proofs": True,
        "sha256": _proof_cache.binary_hash(_proof_cache.build(str(path))),
        "source": "bundled",
        **_proof_cache.host_record(),
    }
    assert str(path) not in json.dumps(checker)


def test_the_checkers_host(monkeypatch: pytest.MonkeyPatch) -> None:
    """The record names the checker's host by platform and libm (#3794): glibc
    by its version on Linux, libSystem by the OS version on macOS, and None
    where Python can't tell."""
    import platform

    def host(system: str, mac: str = "", libc: tuple[str, str] = ("", "")) -> dict:
        monkeypatch.setattr(platform, "system", lambda: system)
        monkeypatch.setattr(platform, "machine", lambda: "x86_64")
        monkeypatch.setattr(platform, "mac_ver", lambda: (mac, ("", "", ""), ""))
        monkeypatch.setattr(platform, "libc_ver", lambda: libc)
        _proof_cache.host_record.cache_clear()
        return _proof_cache.host_record()

    try:
        assert host("Linux", libc=("glibc", "2.39")) == {
            "platform": "Linux-x86_64",
            "libm": "glibc 2.39",
        }
        assert host("Darwin", mac="15.2")["libm"] == "libSystem 15.2"
        assert host("Linux")["libm"] is None  # musl: no version Python reads
        # The proof cache keys on the host: an OS update's libm misses it.
        host("Linux", libc=("glibc", "2.39"))
        before = _proof_cache.key("b", ("--contract",), "{}")
        host("Linux", libc=("glibc", "2.40"))
        assert _proof_cache.key("b", ("--contract",), "{}") != before
    finally:
        monkeypatch.undo()
        _proof_cache.host_record.cache_clear()


def test_the_checkers_source(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:
    """`SVERIFY_CHECKER` wins over a profile's checker, which wins over the
    bundled one; a profile's checker is named by its distribution."""
    from sverify import _plugins

    monkeypatch.setenv("SVERIFY_CHECKER", str(tmp_path / "mine"))
    assert _checker._checker_source() == (tmp_path / "mine", "env")
    monkeypatch.delenv("SVERIFY_CHECKER")
    monkeypatch.setattr(_plugins, "checker", lambda: (tmp_path / "theirs", "dummy"))
    assert _checker._checker_source() == (tmp_path / "theirs", "dummy")
    assert _checker.checker_record()["sha256"] is None  # no such file


def test_a_report_before_the_checker_keys_reads() -> None:
    """A report written before #3705 has only `generated_proofs`; written
    again, it names no sverify that verified it (#4961)."""
    doc = json.loads(
        sv.verify(orders.select("id"), requires=BOUNDED, ensures=[sv.unique("id")]).to_json()
    )
    doc["checker"] = {"generated_proofs": True}
    back = Report.from_json(doc)
    assert back._generated_proofs is True
    assert json.loads(back.to_json())["checker"] == {"sverify": None, "generated_proofs": True}

"""The registry of generated text (#3388): marker blocks, whole files, and
`--write`/`--check` over them."""

from __future__ import annotations

from pathlib import Path

import pytest

from _repo import needs_repo
from sverify_dev import generated as g


def test_the_block_replaces_what_its_markers_hold(tmp_path: Path) -> None:
    readme = tmp_path / "README.md"
    readme.write_text("head\n<!-- x:start -->\nold\n<!-- x:end -->\ntail\n")
    g.write_block(readme, "x", ["new", "rows"])
    assert readme.read_text() == "head\n<!-- x:start -->\nnew\nrows\n<!-- x:end -->\ntail\n"
    assert g.block(readme.read_text(), "x") == "new\nrows"
    assert g.block(readme.read_text(), "y") is None
    with pytest.raises(SystemExit):
        g.write_block(readme, "y", ["z"])
    g.write_block(readme, "y", ["z"], create=True)
    assert readme.read_text().endswith("tail\n\n<!-- y:start -->\nz\n<!-- y:end -->\n")


def test_an_entry_is_stale_until_written(tmp_path: Path) -> None:
    page = tmp_path / "page.md"
    page.write_text("a\n<!-- t:start -->\nold\n<!-- t:end -->\n")
    entry = g.Generated("t", page, lambda: "| new |", "t")
    assert entry.current() == "old" and entry.stale()
    entry.write()
    assert not entry.stale()
    assert page.read_text() == "a\n<!-- t:start -->\n| new |\n<!-- t:end -->\n"
    whole = g.Generated("w", tmp_path / "whole.md", lambda: "text\n")
    assert whole.current() is None and whole.stale()
    whole.write()
    assert whole.current() == "text\n"


def test_a_ledger_is_written_or_checked(tmp_path: Path) -> None:
    ledger = tmp_path / "ledger.json"
    assert g.write_or_check(ledger, {"b": "é", "a": [1]}, check=True) == 1
    assert g.write_or_check(ledger, {"b": "é", "a": [1]}) == 0
    assert ledger.read_text(encoding="utf-8") == '{\n  "b": "é",\n  "a": [\n    1\n  ]\n}\n'
    assert g.write_or_check(ledger, {"b": "é", "a": [1]}, check=True) == 0
    assert g.write_or_check(ledger, {"a": [1], "b": "é"}, check=True, sort_keys=True) == 1


def test_names_choose_entries() -> None:
    assert g.chosen(["tables"]) == list(g.TABLES)
    assert g.chosen(["coverage", "tables"])[0].name == "coverage"
    assert len(g.chosen(["all"])) == len(g.ENTRIES)
    lean = g.chosen(["lean-tables"])
    assert [e.path.stem for e in lean] == list(g.EXPORTS)
    assert not set(lean) & set(g.TABLES)
    with pytest.raises(SystemExit):
        g.chosen(["nothing"])


@needs_repo
def test_every_entry_finds_its_file_and_block() -> None:
    for entry in g.ENTRIES.values():
        assert entry.current() is not None, entry.name

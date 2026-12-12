"""Each case the coverage tests leave the Ibis oracle out of names what allows
the difference (D74, ruling 425): its row of D74, its class under D47, the
decision under which the reference raises, or the test that shows agreement."""

import re

from _repo import ROOT, needs_repo
from sverify_dev.coverage import NO_DUCKDB_SQL

pytestmark = needs_repo

NAMES = re.compile(r"^(D74 row (\d+)|D47 (tie_pick|tie_order)|(D\d+)|(test_\w+)):")


DECISIONS = ROOT / "docs" / "decisions.md"


def d74_rows() -> int:
    text = DECISIONS.read_text(encoding="utf-8")
    section = text.split("### D74.", 1)[1].split("\n### ", 1)[0]
    table = [r for r in section.splitlines() if r.startswith("| ") and "---" not in r]
    return len(table) - 1  # less the header


def test_every_skip_names_what_allows_it():
    rows = d74_rows()
    decisions = DECISIONS.read_text(encoding="utf-8")
    files = (ROOT / "python" / "tests").glob("*.py")
    tests = "\n".join(p.read_text(encoding="utf-8") for p in files)
    wrong = []
    for case, reason in NO_DUCKDB_SQL.items():
        m = NAMES.match(reason)
        if m is None:
            wrong.append(f"{case}: names no row, class, decision or test")
        elif m[2] and not 1 <= int(m[2]) <= rows:
            wrong.append(f"{case}: D74 has no row {m[2]}")
        elif m[4] and f"\n### {m[4]}." not in decisions:
            wrong.append(f"{case}: no decision {m[4]}")
        elif m[5] and f"def {m[5]}(" not in tests:
            wrong.append(f"{case}: no test {m[5]}")
    assert not wrong, "; ".join(wrong)

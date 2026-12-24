"""The stored form of a plan is a promise across releases: a node resumes on a
sink only where its plan still has the form the sink recorded. Otherwise the
upgrade computes it again, and refuses it where only the sink holds its final
time buckets (ruling 518)."""

import json
from pathlib import Path

import pytest

from _repo import needs_repo

FORMATS = Path(__file__).parent / "formats"
RELEASES = sorted(p.parent.name for p in FORMATS.glob("*/plans.json"))

_DATES = "b6039be76 (#4334, #4335): SQL's DATE ± INTERVAL and date_trunc of a DATE as an operand"

_DASH = "1542bdff0 (#4656): an edge dash of a class escaped"

_LISTS = "673a102b6 (#4382): each element of a list cast narrowed"

#: The plans whose stored form changed since a release, and the change. A pull
#: request that changes a form adds the plan here, with its number, and a line
#: on the upgrading page that says which nodes it computes again. Keep today's
#: form instead where the result is the same.
CHANGED: dict[str, dict[str, str]] = {
    "0.11.0": {
        "ibis:list_cast_to_narrower": _LISTS,
        "ibis:regex_class_edge_dash": _DASH,
        "ibis:substr": "9da973150 (#4352): no `negative_start` option",
        "sql:list-cast-to-narrower": _LISTS,
        "sql:select year(d + INTERVAL 1 DAY)": _DATES,
        "sql:ts-dau-rolling-7d": _DATES,
        "sql:unnest-mixed-types": "a32a25659 (#4598): each element at the list's type",
        "sql:where CAST(ts AS DATE) > e - INTERVAL 7 DAY": _DATES,
        "sql:where d = e + INTERVAL 1 DAY": _DATES,
        "sql:where d > CURRENT_DATE - INTERVAL 7 DAY": _DATES,
        "sql:where d > e - INTERVAL 7 DAY": _DATES,
        "sql:where d BETWEEN e - INTERVAL 7 DAY AND e": _DATES,
        "sql:where d IN (e + INTERVAL 1 DAY)": _DATES,
        "sql:where date_trunc('month', d) = DATE '2026-01-01'": _DATES,
        "sql:where date_trunc('month', d) = d": _DATES,
    },
    "0.12.0": {
        "ibis:regex_class_edge_dash": _DASH,
    },
}


@needs_repo
@pytest.mark.parametrize("version", RELEASES)
def test_plans_keep_the_form_a_release_stored(version: str) -> None:
    stored_plans = pytest.importorskip("sverify_dev.stored_plans")
    pytest.importorskip("sverify_duckdb")
    then = json.loads((FORMATS / version / "plans.json").read_text())
    now = stored_plans.digests()
    assert now.keys() >= then.keys(), sorted(then.keys() - now.keys())
    changed = {name for name, digest in then.items() if now[name] != digest}
    listed = CHANGED.get(version, {}).keys()
    assert not changed - listed, (
        f"{sorted(changed - listed)}: stored in another form than {version} stored them. Every "
        "node with such a plan is computed again after an upgrade, or refused if it dropped "
        "final time buckets. Keep the form, or list it in CHANGED with the reason"
    )
    assert not listed - changed, f"{sorted(listed - changed)} have {version}'s form again"


def test_a_releases_digests_are_never_written_over(tmp_path: Path) -> None:
    """A checkout's digests in a release's place would hide every change."""
    stored_plans = pytest.importorskip("sverify_dev.stored_plans")
    out = tmp_path / "plans.json"
    out.write_text("{}")
    with pytest.raises(SystemExit, match="written once"):
        stored_plans.write(out)
    assert out.read_text() == "{}"

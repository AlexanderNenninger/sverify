"""The probing harness (`sverify_dev.probe`, #242): DuckDB's functions on edge
cases against Lean's outcomes under each candidate option, and the verdicts
recorded in `engines/duckdb/replay/probes.json`."""

import json
import math

import duckdb
import pytest

from sverify.contracts import decode_double
from sverify_dev import canary, probe, slt

pytestmark = pytest.mark.backend("duckdb")


@pytest.mark.parametrize("x", [0.0, 0.5, -2.5, 1e308, 5e-324, math.inf, -math.inf])
def test_double_codes_round_trip(x):
    assert decode_double(probe.encode_double(x)) == x


def test_nan_code():
    assert math.isnan(decode_double(probe.encode_double(math.nan)))


def test_negative_zero_code():
    # -0.0 has a code of its own (D31), below -inf.
    code = probe.encode_double(-0.0)
    assert code < probe.encode_double(-math.inf)
    assert math.copysign(1.0, decode_double(code)) == -1.0


def _verdict(construct: str, args: tuple[str, ...]) -> dict:
    p = next(p for p in probe.PROBES if p.construct == construct and p.args == args)
    return probe.run_probe(duckdb.connect(), p)


def test_integer_addition_raises_on_overflow():
    assert _verdict("{0} + {1}", ("int64", "int64"))["matching"] == ["ERROR"]


def test_double_division_is_ieee_but_for_nan():
    # DuckDB's `/` of doubles is IEEE's: `±inf` by a zero and NaN at `±inf / ±inf` and
    # `0 / 0`. The reference raises at both: a zero divisor (D76) and a NaN (D37).
    r = _verdict("{0} / {1}", ("float64", "float64"))
    assert r["matching"] == []
    ieee = r["candidates"]["IEEE"]
    assert ieee["differ"] == 15

    def by_zero_or_infinities(row: str) -> bool:
        x, y = row.strip("[]").split(", ")
        return y in ("0.0", "-0.0") or ("inf" in x and "inf" in y)

    assert all(by_zero_or_infinities(e["row"]) for e in ieee["examples"])


# The Wheels workflow runs these tests from `python/tests` alone: there the
# repository's files are not here.
@pytest.mark.slow
@pytest.mark.skipif(
    not (slt.REPLAY_DIR / "probes.json").is_file(),
    reason="the repository's replay is not here",
)
def test_probes_json_is_current():
    """`probes.json` is what the harness finds now (rerun
    `python -m sverify_dev.probe --write` after a model or DuckDB change)."""
    recorded = json.loads((slt.REPLAY_DIR / "probes.json").read_text())
    assert recorded["duckdb"] == duckdb.__version__
    now = probe.probe_all(log=lambda _: None)
    recorded_probes = [r for r in recorded["probes"] if "sql" not in r]
    # The canary's comparison (`sverify_dev.canary.drift`): settings, construct, `matching`,
    # and each candidate's `differ` count and examples.
    assert canary.drift({"probes": recorded_probes}, {"probes": now}) == []


@pytest.mark.skipif(
    not (slt.REPLAY_DIR / "probes.json").is_file(),
    reason="the repository's replay is not here",
)
def test_observations_are_current():
    """The observations in `probes.json` (DuckDB queries the facts cite) are
    what DuckDB gives now (rerun `python -m sverify_dev.probe --observations
    --write` after a DuckDB upgrade). They need no Lean, so they run fast."""
    recorded = json.loads((slt.REPLAY_DIR / "probes.json").read_text())
    assert recorded["duckdb"] == duckdb.__version__
    observed = [r for r in recorded["probes"] if "sql" in r]
    assert observed == probe.observe_all(log=lambda _: None)

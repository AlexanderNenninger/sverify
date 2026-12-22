"""The formats a running pipeline reads stay readable across releases
(`docs/stability.md`, #734, #735, #736).

`tests/formats/<version>/` holds what each version wrote
(`python -m sverify_dev.formats`): a Delta table and an Iceberg table's
metadata with the sink's contract record, exports of `to_substrait` and
reports as JSON.
Each test reads every version's fixtures with this version, as a job would,
and checks what it read against the schemas in `sverify/schemas/`, which
describe the current format; a fixture of an earlier format reads as it. The tests that
write the formats afresh check that this version only adds keys."""

from __future__ import annotations

import json
import re
import shutil
import warnings
from pathlib import Path

import pyarrow as pa
import pytest

import sverify as sv
from sverify.io import Contract
from sverify.io._common import CONTRACT_FORMAT
from sverify.nodes import SinkKept
from sverify.substrait_export import TYPE_URL, read

jsonschema = pytest.importorskip("jsonschema")

HERE = Path(__file__).resolve().parent
FORMATS = HERE / "formats"
SCHEMAS = Path(sv.__file__).resolve().parent / "schemas"
PROTO = Path(sv.__file__).resolve().parent / "substrait_contract.proto"

VERSIONS = sorted(p.name for p in FORMATS.iterdir() if (p / "VERSION").exists())
EXPORTS = sorted((v, p.stem) for v in VERSIONS for p in (FORMATS / v / "substrait").glob("*.json"))
REPORTS = sorted((v, p.stem) for v in VERSIONS for p in (FORMATS / v / "report").glob("*.json"))


def _schema(name: str) -> dict:
    return json.loads((SCHEMAS / name).read_text())


def _valid(doc: object, schema: str) -> None:
    jsonschema.validate(doc, _schema(schema))


#: The releases whose fixtures stay: a release adds its version
#: (`python -m sverify_dev.formats`), and none leaves. 0.4.0 wrote the sink record only.
RELEASED = ("0.4.0", "0.8.0", "0.9.0", "0.10.0", "0.11.0")
#: The cases every release since 0.8.0 keeps: a fixture deleted from a released
#: version fails here, where a check that each version has some fixture passes (V99).
RELEASED_EXPORTS = {"aggregate", "double_shims", "row_and_table", "substrait_profile"}
RELEASED_REPORTS = {"assumed", "needs", "not_proved", "proved", "ran"}


def test_fixtures_exist() -> None:
    """The baseline: every release's fixtures, and this branch's own."""
    assert set(RELEASED) <= set(VERSIONS), set(RELEASED) - set(VERSIONS)
    for version in set(RELEASED) - {"0.4.0"}:
        exports = {c for v, c in EXPORTS if v == version}
        reports = {c for v, c in REPORTS if v == version}
        assert exports >= RELEASED_EXPORTS, f"{version} lost {RELEASED_EXPORTS - exports}"
        assert reports >= RELEASED_REPORTS, f"{version} lost {RELEASED_REPORTS - reports}"
    assert len(VERSIONS) > len(RELEASED), "no fixtures of this branch's own"


# -- the sink's contract record (#734) -------------------------------------------


@pytest.mark.parametrize("version", VERSIONS)
def test_sink_record_reads(version: str) -> None:
    """Each version's record reads as the current format, which follows the
    schema; a record of format 1 names the node `view`, and one of format 1
    or 2 names the semantics `profile` (#2345)."""
    text = (FORMATS / version / "sink" / "contract.json").read_text()
    c = Contract.from_json(text)
    _valid(json.loads(c.to_json()), "sink-contract.schema.json")
    assert c.format == CONTRACT_FORMAT == 3
    raw = json.loads(text)
    assert c.semantics == raw.get("semantics", raw.get("profile"))
    assert c.node == "doubled" and c.sources == {"orders": 2} and c.epoch == 2
    assert "id" in c.not_null and c.unique == [["id"]]


@pytest.mark.parametrize("version", VERSIONS)
def test_delta_sink_record(version: str, tmp_path: Path) -> None:
    """A `DeltaSource` reads the contract each version's `DeltaSink` committed,
    under the key `sverify.contract` or, before 1.0, `sverify`, and every
    commit's record reads as one that follows the schema."""
    from deltalake import DeltaTable

    from sverify.io import DeltaSource
    from sverify.io.delta import LEGACY_METADATA_KEY, METADATA_KEY

    table = tmp_path / "doubled"
    shutil.copytree(FORMATS / version / "sink" / "delta" / "doubled", table)
    records = [
        c.get(METADATA_KEY, c.get(LEGACY_METADATA_KEY))
        for c in DeltaTable(str(table)).history()
        if METADATA_KEY in c or LEGACY_METADATA_KEY in c
    ]
    assert len(records) == 2
    for r in records:
        _valid(json.loads(Contract.from_json(r).to_json()), "sink-contract.schema.json")
    expected = Contract.from_json((FORMATS / version / "sink" / "contract.json").read_text())
    assert DeltaSource(str(table)).contract() == expected


@pytest.mark.parametrize("version", VERSIONS)
def test_delta_sink_resumes(version: str, tmp_path: Path) -> None:
    """A pipeline on this version refreshes into a Delta table an earlier
    version's sink wrote, and records its contract in the current format."""
    formats = pytest.importorskip("sverify_dev.formats")
    from deltalake import DeltaTable

    from sverify.io import DeltaSink, DeltaSource, StaticSource

    table = tmp_path / "doubled"
    shutil.copytree(FORMATS / version / "sink" / "delta" / "doubled", table)
    more = pa.table({"id": [4, 5], "amount": [11, 3], "region": ["us", "eu"]})
    rows = pa.concat_tables([formats.ORDERS, more.cast(formats.ORDERS.schema)])
    src = StaticSource(rows, version=3, name="orders")
    node = formats.doubled(src).write(DeltaSink(str(table)))
    node.refresh()
    rows = DeltaTable(str(table)).to_pyarrow_table().sort_by("id")
    assert rows.column("id").to_pylist() == [1, 2, 4, 5]
    assert rows.column("doubled").to_pylist() == [10, 14, 22, 6]
    c = DeltaSource(str(table)).contract()
    assert c is not None and c.format == CONTRACT_FORMAT and c.sources == {"orders": 3}


@pytest.mark.parametrize("version", VERSIONS)
def test_iceberg_sink_record(version: str) -> None:
    """An Iceberg table's property `sverify.contract` holds each version's
    record, and the current snapshot's summary names its plan and epoch, as
    `IcebergSource.stored` and `IcebergSink.committed` read them."""
    from pyiceberg.table import StaticTable

    from sverify.io import iceberg

    meta = FORMATS / version / "sink" / "iceberg" / "doubled.metadata.json"
    t = StaticTable.from_metadata(str(meta))
    text = t.properties[iceberg.KEY]
    c = Contract.from_json(text)
    _valid(json.loads(c.to_json()), "sink-contract.schema.json")
    assert c == Contract.from_json((FORMATS / version / "sink" / "contract.json").read_text())
    snapshot = t.current_snapshot()
    assert snapshot is not None and snapshot.summary is not None
    summary = snapshot.summary
    assert summary.get(iceberg.PLAN) == c.plan
    assert summary.get(iceberg.EPOCH) == str(c.epoch)
    assert summary.get(iceberg.APP) == "sverify:doubled"


def test_sink_record_only_gains_keys(tmp_path: Path) -> None:
    """The record this version writes follows the schema and has every key
    an earlier version's record has, read as the current format."""
    from sverify.io import DeltaSink, DeltaSource, StaticSource

    formats = pytest.importorskip("sverify_dev.formats")
    node = formats.doubled(StaticSource(formats.ORDERS, version=1, name="orders"))
    node.write(DeltaSink(str(tmp_path / "t"))).refresh()
    c = DeltaSource(str(tmp_path / "t")).contract()
    assert c is not None
    now = json.loads(c.to_json())
    _valid(now, "sink-contract.schema.json")
    assert now["format"] == CONTRACT_FORMAT
    for version in VERSIONS:
        text = (FORMATS / version / "sink" / "contract.json").read_text()
        old = {
            k
            for k in json.loads(text)
            if k in Contract.__dataclass_fields__ or k in ("view", "profile")
        }
        renamed = {"view": "node", "profile": "semantics"}
        old = {renamed.get(k, k) for k in old} | {"format"}
        assert old <= set(now), f"keys of {version}'s record dropped: {set(old) - set(now)}"


def test_newer_record_refused() -> None:
    """A record of a format this version does not know is refused, and the
    error says to upgrade; unknown keys are left out."""
    text = (FORMATS / VERSIONS[-1] / "sink" / "contract.json").read_text()
    data = json.loads(text)
    with pytest.raises(ValueError, match="upgrade sverify"):
        Contract.from_json(json.dumps({**data, "format": CONTRACT_FORMAT + 1}))
    assert Contract.from_json(json.dumps({**data, "added_in_1_9": [1]})) == Contract.from_json(text)


def test_reference_reads_as_portable_only_in_the_formats_before_1_0() -> None:
    """A report below format 4 and a manifest below format 3 say
    `"reference"` for `"portable"`, and read as `"portable"`; 1.0's formats
    keep no second name, so there `"reference"` does not read as
    `"portable"` (#2081, ruling 214 T2)."""
    from sverify.substrait_export import FORMAT, _manifest

    old = {"substrait": "0.106.0", "semantics": "reference"}
    assert _manifest({**old, "format": FORMAT - 1})["semantics"] == "portable"
    assert _manifest({**old, "format": FORMAT})["semantics"] == "reference"

    v3 = json.loads((FORMATS / "main-05c1e667" / "report" / "ran.json").read_text())
    assert v3["format"] == 3 and v3["semantics"] == "reference"
    report = sv.Report.from_json(v3)
    assert report.semantics == "portable"
    assert {r.semantics for r in report.routes.values()} == {"portable"}
    now = json.loads(report.to_json())
    route = next(iter(now["routes"]))
    said = {
        **now,
        "semantics": "reference",
        "routes": {route: {**now["routes"][route], "semantics": "reference"}},
    }
    read = sv.Report.from_json(said)
    assert read.semantics == "reference" and read.routes[route].semantics == "reference"


def test_sink_record_profile(tmp_path: Path) -> None:
    """No release wrote a `profile` into the sink's record, so a 0.8.0 record
    has none, and a record written now says `"portable"` (ruling 214 U3)."""
    from sverify.io import DeltaSink, DeltaSource, StaticSource

    old = Contract.from_json((FORMATS / "0.8.0" / "sink" / "contract.json").read_text())
    assert old.semantics is None
    formats = pytest.importorskip("sverify_dev.formats")
    node = formats.doubled(StaticSource(formats.ORDERS, version=1, name="orders"))
    node.write(DeltaSink(str(tmp_path / "t"))).refresh()
    c = DeltaSource(str(tmp_path / "t")).contract()
    assert c is not None and c.semantics == "portable"


# -- the Substrait contract metadata (#735) --------------------------------------


@pytest.mark.parametrize(("version", "case"), EXPORTS)
def test_substrait_export_reads_and_proves(version: str, case: str) -> None:
    """`from_substrait` reads each version's export and proves its contract
    again: the same postconditions, each with the status the export
    records."""
    text = (FORMATS / version / "substrait" / f"{case}.json").read_text()
    imp = read(text)
    _valid(imp.manifest, "substrait-manifest.schema.json")
    report = sv.Report.from_substrait(text)
    assert report.verdict in (sv.Verdict.PROVED, sv.Verdict.PROVED_WITH_CHECKS), str(report)
    assert [(c.label, c.proved) for c in report.ensures] == [
        (e["text"], e.get("proved", False)) for e in imp.ensures
    ]


@pytest.mark.parametrize("version", sorted({v for v, _ in EXPORTS}))
def test_substrait_binary_export(version: str) -> None:
    """The binary form of an export reads as its JSON form does."""
    folder = FORMATS / version / "substrait"
    binary = (folder / "row_and_table.bin").read_bytes()
    assert read(binary) == read((folder / "row_and_table.json").read_text())
    assert sv.Report.from_substrait(binary).verdict == sv.Verdict.PROVED


def test_substrait_manifest_only_gains_keys() -> None:
    """The manifest this version writes follows the schema and has every key
    an earlier version's manifest has."""
    import ibis
    from ibis import _

    orders = ibis.table({"id": "int64", "amount": "int64"}, name="orders")
    report = sv.verify(
        orders.select("id", total=_.amount * 2),
        requires={"orders": [_.amount >= 0, _.amount < 1000, sv.unique("id")]},
        ensures=[_.total >= 0, sv.unique("id")],
    )
    now = read(report.to_substrait()).manifest
    _valid(now, "substrait-manifest.schema.json")
    for version, case in EXPORTS:
        old = read((FORMATS / version / "substrait" / f"{case}.json").read_text()).manifest
        assert set(old) <= set(now), f"keys of {version}/{case} dropped: {set(old) - set(now)}"


def test_substrait_manifest_of_formats_1_and_2() -> None:
    """A manifest of format 1 or 2, written before 1.0, reads with the names
    of format 3 (`semantics`, `lenses`, `lenses_components`, an `up_to`
    entry's `lenses`); a newer format is refused."""
    from sverify.substrait_export import FORMAT, _manifest

    def text(v: str, c: str) -> str:
        return (FORMATS / v / "substrait" / f"{c}.json").read_text()

    for old_key in ('"profile"', '"equivalence"'):
        olds = [(v, c) for v, c in EXPORTS if old_key in text(v, c)]
        assert olds, f"no export with {old_key} among the fixtures"
        for v, c in olds:
            m = read(text(v, c)).manifest
            assert m["format"] == FORMAT == 3
            gone = {"profile", "observation", "equivalence", "equivalence_components"}
            assert not gone & set(m)
            assert m["semantics"] in ("portable", "substrait") and isinstance(m["lenses"], str)
            assert all("equivalence" not in u and "observation" not in u for u in m["up_to"])
    with pytest.raises(ValueError, match="upgrade sverify"):
        _manifest({"format": FORMAT + 1})


#: The fields of the contract messages as 1.0 fixes them: a field keeps its
#: number and type, and new fields take new numbers (`docs/stability.md`).
PROTO_FIELDS = {
    "Contract": {
        "manifest": (1, "google.protobuf.Struct"),
        "requires": (2, "repeated Condition"),
        "ensures": (3, "repeated Condition"),
    },
    "Condition": {
        "text": (1, "string"),
        "table": (2, "string"),
        "kind": (3, "string"),
        "inferred": (4, "bool"),
        "plan": (5, "substrait.Plan"),
        "entry": (6, "google.protobuf.Value"),
        "proved": (7, "bool"),
    },
}


def _proto_fields() -> tuple[str, dict[str, dict[str, tuple[int, str]]]]:
    text = re.sub(r"//[^\n]*", "", PROTO.read_text())
    package = re.search(r"package\s+([\w.]+);", text)
    assert package is not None
    fields: dict[str, dict[str, tuple[int, str]]] = {}
    for name, body in re.findall(r"message\s+(\w+)\s*\{([^}]*)\}", text):
        fields[name] = {
            f: (int(n), " ".join(ty.split()))
            for ty, f, n in re.findall(r"((?:repeated\s+)?[\w.]+)\s+(\w+)\s*=\s*(\d+);", body)
        }
    return package[1], fields


def test_proto_keeps_its_fields() -> None:
    """`substrait_contract.proto` keeps its package and every field's number
    and type; a field it adds takes a number no field had."""
    package, fields = _proto_fields()
    assert package == "io.sverify.substrait.v1"
    assert f"type.googleapis.com/{package}.Contract" == TYPE_URL
    for message, frozen in PROTO_FIELDS.items():
        now = fields[message]
        for name, spec in frozen.items():
            assert now.get(name) == spec, f"{message}.{name} changed: {now.get(name)} != {spec}"
        numbers = [n for n, _ in now.values()]
        assert len(numbers) == len(set(numbers)), f"{message} reuses a field number"


# -- the report as JSON (#736) ---------------------------------------------------


@pytest.mark.parametrize(("version", "case"), REPORTS)
def test_report_reads(version: str, case: str) -> None:
    """`Report.from_json` reads each version's report: it follows the schema,
    keeps its verdict, and writes every key it read back."""
    doc = json.loads((FORMATS / version / "report" / f"{case}.json").read_text())
    _valid(doc, "report.schema.json")
    report = sv.Report.from_json(doc)
    assert report._proved == doc["proved"]
    # In format 2 `verdict` held the first line, which `summary` holds from format 3.
    stored = doc["summary"] if doc["format"] >= 3 else doc["verdict"]
    if stored == "proved" and report.verdict == sv.Verdict.PROVED_WITH_CHECKS:
        # Written before the first line said "proved with checks" (#1484).
        stored = f"proved with checks: {len(report.assumed)} assumption"
        stored += "" if len(report.assumed) == 1 else "s"
    # The first line is prose: "assumption" became "run-time check" (#1997).
    stored = re.sub(r"(\d+) assumption(s?)$", r"\1 run-time check\2", stored)
    assert report._summary == stored
    assert [c.label for c in report.ensures] == [c["properties"]["label"] for c in doc["ensures"]]
    assert [n.code for n in report.needs] == [n["code"] for n in doc["needs"]]
    assert set(report.routes) == set(doc["routes"])
    now = json.loads(report.to_json())
    _valid(now, "report.schema.json")
    if doc["format"] < 4:
        now = _needs_by_label(now)
        # Format 3 wrote no bounds: the rest of each column's facts compares.
        now["facts"] = {
            c: {"text": f["text"], "nullable": f["nullable"]} for c, f in now["facts"].items()
        }
    doc = _portable(_as_format_6(_as_format_5(_as_format_4(doc))))
    assert set(doc) <= set(now), f"keys of {version}/{case} dropped: {set(doc) - set(now)}"
    if "checker" in doc:
        # A report written before #4961 does not say which version verified it.
        doc["checker"] = {"sverify": None, **doc["checker"]}
    skip = {"sverify", "format", "verdict", "summary"}
    assert {k: v for k, v in now.items() if k in doc and k not in skip} == {
        k: v for k, v in doc.items() if k not in skip
    }


def _as_format_4(doc: dict) -> dict:
    """A report of format 2 or 3 as format 4 writes the same report: its
    `equivalence` named `lenses`, in a route and a postcondition's reason
    code too; each of `facts` an object (its text, and the nullability
    `not_null` gave; format 3 wrote no bounds, which the caller leaves out
    of the comparison); each of a postcondition's `needs` the whole `needed` object
    (only its table and label were written: `_needs_by_label` compares
    those)."""
    if doc["format"] >= 4:
        return doc
    out = {("lenses" if k == "equivalence" else k): v for k, v in doc.items()}
    out["routes"] = {
        e: {("lenses" if k == "equivalence" else k): v for k, v in r.items()}
        for e, r in doc.get("routes", {}).items()
    }
    not_null = set(doc.get("not_null", ()))
    out["facts"] = {
        c: {"text": t, "nullable": c not in not_null} for c, t in doc.get("facts", {}).items()
    }
    # The reason code `observation`, written `equivalence`, is `lenses`.
    out["ensures"] = [
        {**e, "ruleId": "lenses"} if e.get("ruleId") == "equivalence" else e
        for e in doc.get("ensures", [])
    ]
    # The columns `not_null` lists read back not nullable (#704).
    out["output"] = {
        c: f"!{t}" if c in doc.get("not_null", ()) and not t.startswith("!") else t
        for c, t in doc.get("output", {}).items()
    }
    return out


#: A route's keys before format 5 and their names since (#2345).
ROUTE_KEYS_4 = {
    "kind": "taken",
    "reason": "why",
    "facts": "engine_facts",
    "version": "probed_version",
    "proved_facts": "theorem_facts",
}


def _as_format_5(doc: dict) -> dict:
    """A report of format 4 or before, mapped to format 4 already, as format 5
    writes it: a route's `kind`, `reason`, `facts`, `version` and
    `proved_facts` named `taken`, `why`, `engine_facts`, `probed_version`
    and `theorem_facts`."""
    if doc["format"] >= 5:
        return doc
    routes = {
        e: {ROUTE_KEYS_4.get(k, k): v for k, v in r.items()}
        for e, r in doc.get("routes", {}).items()
    }
    return {**doc, "routes": routes}


def _as_format_6(doc: dict) -> dict:
    """A report of format 5 or before, mapped to format 5 already, as format 6
    writes it: `rewrites` an object of the rules by id, the gate (the top-level
    `run_gate` before) and the runs, which no earlier format wrote (#3837)."""
    if doc["format"] >= 6:
        return doc
    from sverify.report import _rule_ids

    out = {k: v for k, v in doc.items() if k != "run_gate"}
    if "rewrites" in doc or "run_gate" in doc:
        gate = doc.get("run_gate")
        out["rewrites"] = {
            "rules": [] if gate is not None else _rule_ids(doc.get("rewrites") or []),
            "gate": doc.get("run_gate"),
            "runs": {},
        }
    return out


def test_a_format_5_report_reads_its_rewrites_as_ids() -> None:
    """Format 5 wrote the checker's rule sentences and a top-level `run_gate`:
    a stored report of it reads back with the rules by id (#3837)."""
    doc = json.loads((FORMATS / "0.10.0" / "report" / "proved.json").read_text())
    assert doc["format"] == 5 and "run_gate" in doc
    taken = {**doc, "rewrites": ["DISTINCT on a key", "GROUP BY a key"], "run_gate": None}
    rewrites = sv.Report.from_json(taken).rewrites
    assert rewrites.rules == ("distinct_key", "group_by_key")
    assert rewrites.gate is None and rewrites.runs == {}
    # Where a gate kept the plan as written, no rule fired in a plan to run.
    kept = {**taken, "run_gate": "profile"}
    assert sv.Report.from_json(kept).rewrites.rules == ()


def _portable(doc: dict) -> dict:
    """`doc` with the semantics a report written before 1.0 calls
    `"reference"` named `"portable"`, in a route too (#2081)."""

    def name(s: str) -> str:
        return "portable" if s == "reference" else s

    return {
        **doc,
        "semantics": name(doc["semantics"]),
        "routes": {
            e: {**r, "semantics": name(r["semantics"])} for e, r in doc.get("routes", {}).items()
        },
    }


def _needs_by_label(doc: dict) -> dict:
    """`doc` with each postcondition's `needs` cut to the table and label
    that format 3 wrote."""
    ensures = [
        {
            **e,
            "properties": {
                **e["properties"],
                "needs": [
                    {"table": n["table"], "label": n["label"]}
                    for n in e["properties"].get("needs", [])
                ],
            },
        }
        for e in doc.get("ensures", [])
    ]
    return {**doc, "ensures": ensures}


def test_report_only_gains_keys() -> None:
    """The report this version writes has every key an earlier version's
    report of the same case has."""
    import ibis
    from ibis import _

    orders = ibis.table({"id": "int64", "qty": "int64", "total": "int64"}, name="orders")
    report = sv.verify(
        orders.select("id", d=_.total * 2),
        requires={"orders": [_.total >= 0, _.total < 1000, sv.unique("id")]},
        ensures=[_.d >= 0, sv.unique("id")],
    )
    now = json.loads(report.to_json())
    _valid(now, "report.schema.json")
    undescribed = set(now) - set(_schema("report.schema.json")["properties"])
    assert not undescribed, f"the schema does not describe {sorted(undescribed)}"
    for version, case in REPORTS:
        if case == "proved":
            old = _as_format_6(
                _as_format_5(
                    _as_format_4(
                        json.loads((FORMATS / version / "report" / f"{case}.json").read_text())
                    )
                )
            )
            assert set(old) <= set(now), f"keys of {version}/{case} dropped: {set(old) - set(now)}"
            for c_old, c_now in zip(old["ensures"], now["ensures"], strict=True):
                assert set(c_old) <= set(c_now)


def test_report_of_format_1_refused() -> None:
    """sverify 0.6.0, 0.7.0 and 0.7.1 wrote format 1 (#4963), which no reader of
    today reads: the refusal names the release and says to verify again."""
    wrote = "format 1, which sverify 0.6 and 0.7 wrote .* verify the plan"
    with pytest.raises(ValueError, match=wrote):
        sv.Report.from_json({"format": 1})
    with pytest.raises(ValueError, match="format 0, which no release wrote"):
        sv.Report.from_json({"format": 0})


# -- a restart on the sinks an earlier release wrote (ruling 518) -------------------

RESTARTS = sorted(v for v in VERSIONS if (FORMATS / v / "restart").exists())


def _restart(version: str, fixture: str, tmp_path: Path, name: str | None = None) -> tuple:
    """A fixture of `restart/`: its folder, a function that makes its node (the
    one called `name`, by default as the fixture), and one that reads the
    sink's rows and record."""
    formats = pytest.importorskip("sverify_dev.formats")
    from sverify.io import DeltaSink, DeltaSource

    folder = tmp_path / fixture
    shutil.copytree(FORMATS / version / "restart" / fixture, folder)

    def job(transform=None):
        source = DeltaSource(str(folder / "samples"))
        return (transform or formats.RESTART[name or fixture])(source).write(
            DeltaSink(str(folder / "stored"))
        )

    def stored():
        table = DeltaSource(str(folder / "stored"))
        rows = sorted(map(str, table.snapshot().table.to_pylist()))
        return rows, table.contract()

    return folder, job, stored


def _entry(node):
    (entry,) = node.refresh().nodes
    return entry


@pytest.mark.parametrize("version", RESTARTS)
@pytest.mark.parametrize(
    "name",
    [
        "hourly_abs",  # a change of meaning touches its plan (D57)
        # Kept since #4465 and #4475, and its stored rows may be wrong (#5136).
        "hourly_of_all",
        "floored",
    ],
)
def test_a_sink_that_may_hold_the_only_final_buckets_is_not_replaced(version, name, tmp_path):
    """The source deleted the first two hours, so the sink holds their only
    copy, and the record of a release without `retention` doesn't say so."""
    formats = pytest.importorskip("sverify_dev.formats")
    from deltalake import DeltaTable

    folder, job, stored = _restart(version, name, tmp_path)
    before = stored()
    assert before[1].retention is None
    held = formats.RESTART[name](_source(folder))
    held.refresh()
    assert len(before[0]) > held.to_arrow().num_rows  # the source lost rows the sink has
    for _ in range(2):  # and not at the next try either
        with pytest.raises(ValueError, match="predates the field naming its final buckets") as e:
            job().refresh()
        assert "sverify changed what this plan computes" in str(e.value)
        assert "stay on the earlier version" in str(e.value)
    assert stored() == before
    assert DeltaTable(str(folder / "stored")).version() == 3


def _unchecked(caught) -> list[str]:
    return [str(w.message) for w in caught if "as it computed them" in str(w.message)]


@pytest.mark.parametrize("version", RESTARTS)
@pytest.mark.parametrize("name", ["hourly", "hourly_capped", "hourly_checked"])
def test_final_buckets_of_an_earlier_release_are_kept_and_said_unchecked(version, name, tmp_path):
    """Ruling 518, amendment B: no change of meaning touches the plan, so the
    node resumes on the rows as they are, also where it keeps every bucket
    since #4304 or #4305. It says so in a warning at each refresh, in the
    report, and in the record, which keeps it."""
    formats = pytest.importorskip("sverify_dev.formats")
    from deltalake import write_deltalake

    folder, job, stored = _restart(version, name, tmp_path)
    before, record = stored()
    assert len(before) == 6 and record.retention is None
    node = job()
    for minute in (None, 310, 311):
        if minute is not None:
            write_deltalake(str(folder / "samples"), formats.samples([minute]), mode="append")
        with warnings.catch_warnings(record=True) as caught:
            (entry,) = node.refresh().nodes
        assert len(_unchecked(caught)) == 1, (minute, caught)
        assert entry.unchecked_since == version and "upgrading page" in str(entry)
        if minute is None:
            assert entry.started.startswith("resumed from"), entry.started
            assert stored() == (before, record)
        else:
            assert entry.write.mode == "merge", entry.write
    rows, now = stored()
    assert len(rows) == 6 and rows[:5] == before[:5]
    assert now.plan != record.plan
    assert now.retention["expired"] is None and now.unchecked_since == version
    with warnings.catch_warnings(record=True) as caught:  # a new process
        job().refresh()
    assert len(_unchecked(caught)) == 1
    # The count of expired rows stays unknown, so another plan is refused.
    with pytest.raises(ValueError, match="the sources may have expired some of their rows"):
        job(formats.totals).refresh()
    assert stored() == (rows, now)


@pytest.mark.parametrize("version", RESTARTS)
def test_a_resumed_record_floors_the_watermark_by_its_rows(version, tmp_path) -> None:
    """The source's times fell back to hour 0. The six stored hours show that
    hours 0 to 2 are final, so a sample of hour 1 is late."""
    formats = pytest.importorskip("sverify_dev.formats")
    from deltalake import write_deltalake

    from sverify.errors import PreconditionError

    folder, job, stored = _restart(version, "hourly_back", tmp_path, name="hourly")
    before = stored()
    assert len(before[0]) == 6
    write_deltalake(str(folder / "samples"), formats.samples([90]), mode="append")
    with pytest.raises(PreconditionError, match="violate arrives_within"):
        job().refresh()
    assert stored() == before


def _source(folder: Path):
    from sverify.io import DeltaSource

    return DeltaSource(str(folder / "samples"))


@pytest.mark.parametrize("version", RESTARTS)
def test_a_source_with_history_is_computed_again_and_not_compared(version, tmp_path) -> None:
    """A Delta source's snapshots and deletes say what left it, so a
    difference is a correction: also where the sums are of other values."""
    formats = pytest.importorskip("sverify_dev.formats")
    _, job, stored = _restart(version, "totals", tmp_path)
    before = stored()[0]
    started = _entry(job()).started
    assert started.startswith("computed: sverify changed what this plan computes"), started
    assert stored()[0] == before
    assert _entry(job()).started.startswith("resumed from")

    _, job, stored = _restart(version, "totals", tmp_path / "other")
    doubled = formats.sv.transform(
        requires={"samples": [formats._.cpu >= 0, formats._.cpu < 1000]}
    )(
        lambda samples: samples.group_by("host").aggregate(
            n=samples.count(), cpu=(samples.cpu * 2).sum()
        )
    )
    started = _entry(job(doubled)).started
    assert "the plan changed: the query, or how sverify reads it since" in started, started
    assert stored()[0] != before


def _queried(version: str, name: str, tmp_path: Path):
    formats = pytest.importorskip("sverify_dev.formats")
    from sverify.io import DeltaSink, DeltaSource

    out = tmp_path / "stored"
    shutil.copytree(FORMATS / version / "restart" / name / "stored", out)

    def job(held, transform=None):
        node = (transform or formats.QUERIED[name])(formats.query(held))
        return node.write(DeltaSink(str(out)))

    def rows():
        table = DeltaSource(str(out)).snapshot().table
        return sorted(tuple(r.values()) for r in table.to_pylist())

    return job, rows


def _record(tmp_path: Path):
    from sverify.io import DeltaSink

    record = DeltaSink(str(tmp_path / "stored")).contract()
    assert record is not None
    return record


@pytest.mark.parametrize("version", RESTARTS)
def test_rows_a_query_no_longer_returns_stay_in_the_sink(version, tmp_path) -> None:
    """#5137: the sink holds ids 1 to 4 and the query returns 4 on. The
    recompute an upgrade asks for replaced the sink with what is left. The
    node resumes on the four rows, and says so at every refresh, in the
    report and in the record."""
    job, rows = _queried(version, "ids", tmp_path)
    kept = [(1,), (2,), (3,), (4,)]
    assert rows() == kept and _record(tmp_path).unchecked_since is None
    held = [3, 4]
    node = job(held)
    for new in (None, 5, 6):
        held += [new] * (new is not None)
        with warnings.catch_warnings(record=True) as caught:
            (entry,) = node.refresh().nodes
        assert len(_unchecked(caught)) == 1, (new, caught)
        assert entry.unchecked_since == version == entry.to_dict()["unchecked_since"]
        assert "upgrading page" in str(entry)
        if new is None:
            assert entry.started.startswith("resumed from"), entry.started
            assert "kept 2 row(s) its sources no longer give" in entry.started
        else:
            kept.append((new,))
            assert entry.write.mode == "merge", entry.write
            assert _record(tmp_path).unchecked_since == version
        assert rows() == kept
    with warnings.catch_warnings(record=True) as caught:  # a new process
        (entry,) = job([6, 7]).refresh().nodes
    assert len(_unchecked(caught)) == 1 and "kept 5 row(s)" in entry.started
    assert rows() == [*kept, (7,)] and _record(tmp_path).unchecked_since == version


@pytest.mark.parametrize("version", RESTARTS)
def test_kept_rows_are_never_computed_again(version, tmp_path) -> None:
    """A changed plan is refused for the life of the sink, under this release
    too, and an audit has nothing to compare the kept rows with."""
    formats = pytest.importorskip("sverify_dev.formats")
    job, rows = _queried(version, "ids", tmp_path)
    (entry,) = job([3, 4, 5]).refresh(audit=True).nodes
    assert "audit: not compared" in entry.started
    assert rows() == [(1,), (2,), (3,), (4,), (5,)]
    some = formats.sv.transform()(lambda events: events.filter(events.id > 0).select("id"))
    with pytest.raises(ValueError, match="which can't be computed again"):
        job([3, 4, 5], some).refresh()
    assert rows() == [(1,), (2,), (3,), (4,), (5,)]


@pytest.mark.parametrize("version", RESTARTS)
def test_a_cursor_no_row_has_is_not_resumed_from(version, tmp_path) -> None:
    """0.11's cursor names no column. Where no row of the query has its value,
    it may be another column's, and the next read could give rows again."""
    job, rows = _queried(version, "ids", tmp_path)
    for held in ([3, 5], []):
        with pytest.raises(ValueError, match=r"row\(s\) that the view computed") as e:
            job(held).refresh()
        assert "new sink" in str(e.value) and "leaves a value open" not in str(e.value)
        assert isinstance(e.value, SinkKept) and e.value.rows is not None
        assert {1, 2} <= set(e.value.rows["id"].to_pylist())
        assert rows() == [(1,), (2,), (3,), (4,)]


@pytest.mark.parametrize("version", RESTARTS)
def test_a_group_whose_rows_are_partly_gone_is_not_computed_from_the_rest(
    version, tmp_path
) -> None:
    """The count of the odd ids is 2, and the query still has one of them. A
    new odd id would count what is left; the sink keeps its rows."""
    job, rows = _queried(version, "parity", tmp_path)
    before = rows()
    held = [3, 4]
    node = job(held)
    assert "kept 1 row(s)" in _entry(node).started and rows() == before
    held.append(5)
    for refresh in (node.refresh, job(held).refresh):  # and after a restart
        with pytest.raises(SinkKept, match="the sink has the only copy"):
            refresh()
        assert rows() == before


@pytest.mark.parametrize("version", RESTARTS)
def test_a_query_that_forgot_nothing_is_computed_again(version, tmp_path) -> None:
    """The cursor of 0.11, a value without its column's name, is read as
    `cursor_on`'s: the stored rows are compared at it, and the new row comes
    after, once. The next restart resumes."""
    job, rows = _queried(version, "ids", tmp_path)
    (entry,) = job([1, 2, 3, 4, 5]).refresh().nodes
    assert entry.started.startswith("computed: sverify changed"), entry.started
    assert rows() == [(1,), (2,), (3,), (4,), (5,)]
    (entry,) = job([3, 4, 5, 6]).refresh().nodes  # forgets now, under one release
    assert entry.started.startswith("resumed from"), entry.started
    assert rows() == [(1,), (2,), (3,), (4,), (5,), (6,)]


@pytest.mark.parametrize("version", RESTARTS)
def test_a_changed_value_over_a_query_is_refused(version, tmp_path) -> None:
    """A row a fix corrects can't be told from one whose input is gone."""
    formats = pytest.importorskip("sverify_dev.formats")
    job, rows = _queried(version, "ids", tmp_path)
    moved = formats.sv.transform()(lambda events: events.select(id=events.id.clip(lower=100)))
    with pytest.raises(ValueError, match=r"holds 4 row\(s\).* or a fix since"):
        job([1, 2, 3, 4], moved).refresh()
    assert rows() == [(1,), (2,), (3,), (4,)]


_PIPELINE = """
import pyarrow as pa
from sverify.io import DeltaSink, DeltaSource
from sverify_dev import formats

node = formats.{node}({source}).write(DeltaSink({stored!r}))
"""


@pytest.mark.parametrize("version", RESTARTS)
@pytest.mark.parametrize("name", ["hourly_abs", "ids"])
def test_the_command_line_says_why_a_sink_is_kept_and_shows_no_row(version, name, tmp_path, capsys):
    """`sverify refresh` hides the text of an error that isn't sverify's."""
    pytest.importorskip("sverify_dev.formats")
    from sverify.cli import main

    folder = tmp_path / name
    shutil.copytree(FORMATS / version / "restart" / name, folder)
    source = (
        "formats.query([3, 4])" if name == "ids" else f"DeltaSource({str(folder / 'samples')!r})"
    )
    file = tmp_path / "pipeline.py"
    file.write_text(
        _PIPELINE.format(node=name, source=source, stored=str(folder / "stored")), encoding="utf-8"
    )
    for form in ("text", "json"):
        assert main(["refresh", f"{file}:node", "--format", form]) != 0
        out = "".join(capsys.readouterr())
        assert "new sink and keep this one as the record" in out, out
        assert "earlier version" in out and "its message is not shown" not in out
        assert "'id': " not in out


def test_a_changed_plan_over_a_query_says_what_the_sink_is_rebuilt_from(tmp_path) -> None:
    """Under one release the user asked for the recompute: the sink is written
    from what the query returns now, and the report says so."""
    formats = pytest.importorskip("sverify_dev.formats")
    from deltalake import DeltaTable

    from sverify.io import DeltaSink

    out = str(tmp_path / "stored")
    for held in ([1, 2, 3], [3, 4]):
        formats.ids(formats.query(held)).write(DeltaSink(out)).refresh()
    some = formats.sv.transform()(lambda events: events.filter(events.id > 0).select("id"))
    report = some(formats.query([3, 4])).write(DeltaSink(out)).refresh()
    says = "rebuilt from what events returns now: 4 row(s) before, 2 after"
    assert says in str(report) and says in report.to_json()
    assert sorted(DeltaTable(out).to_pyarrow_table()["id"].to_pylist()) == [3, 4]


def test_a_node_that_keeps_every_bucket_records_that_it_dropped_none(tmp_path) -> None:
    """A sink this release starts for `hourly_capped` says that no bucket was
    dropped, so a change of its plan computes it again, unlike 0.11's."""
    formats = pytest.importorskip("sverify_dev.formats")
    from deltalake import write_deltalake

    from sverify.io import DeltaSink, DeltaSource

    source, out = str(tmp_path / "samples"), str(tmp_path / "stored")
    write_deltalake(source, formats.samples(range(0, 300, 30)))
    formats.hourly_capped(DeltaSource(source)).write(DeltaSink(out)).refresh()
    record = DeltaSource(out).contract()
    assert record is not None
    assert record.retention == {"column": "ts", "final_through": None, "expired": 0}
    changed = formats.totals(DeltaSource(source)).write(DeltaSink(out))
    assert _entry(changed).started.startswith("computed: the plan changed")


# -- the quarantine table and the refresh report (#184) ----------------------------

QUARANTINED = sorted(v for v in VERSIONS if (FORMATS / v / "quarantine").exists())


def _quarantine_written(tmp_path: Path) -> tuple[Path, str]:
    formats = pytest.importorskip("sverify_dev.formats")
    out = tmp_path / "fixtures"
    out.mkdir()
    formats._write_quarantine(out)
    return out / "quarantine", (out / "quarantine" / "refresh.json").read_text()


def _check_quarantine_table(table: Path) -> None:
    from deltalake import DeltaTable

    from sverify._quarantine import RECORD_KEY, TABLE_SCHEMA, decode_row

    schema = _schema("quarantine.schema.json")
    dt = DeltaTable(str(table))
    records = [json.loads(c[RECORD_KEY]) for c in dt.history() if RECORD_KEY in c]
    assert records
    for r in records:
        jsonschema.validate(r, schema)
    rows = dt.to_pyarrow_table()
    assert set(TABLE_SCHEMA.names) <= set(rows.column_names)
    row_schema = {**schema["$defs"]["row"], "$defs": schema["$defs"]}
    for r in rows.to_pylist():
        jsonschema.validate({**r, "quarantined_at": str(r["quarantined_at"])}, row_schema)
        assert isinstance(decode_row(r["row"]), dict)


@pytest.mark.parametrize("version", QUARANTINED)
def test_quarantine_fixtures_read(version: str, tmp_path: Path) -> None:
    """Each version's quarantine table and refresh report follow the schemas
    and read with this version."""
    folder = FORMATS / version / "quarantine"
    table = tmp_path / "doubled_quarantine"
    shutil.copytree(folder / "doubled_quarantine", table)
    _check_quarantine_table(table)
    _valid(json.loads((folder / "refresh.json").read_text()), "refresh.schema.json")


def test_quarantine_formats_only_gain_keys(tmp_path: Path) -> None:
    """The quarantine table and refresh report this version writes follow the
    schemas and keep every key of an earlier version's."""
    folder, text = _quarantine_written(tmp_path)
    _check_quarantine_table(folder / "doubled_quarantine")
    now = json.loads(text)
    _valid(now, "refresh.schema.json")
    assert now["outcome"] == "quarantined"
    assert now["nodes"][0]["quarantined"] == 3
    for version in QUARANTINED:
        old = json.loads((FORMATS / version / "quarantine" / "refresh.json").read_text())
        assert set(old) <= set(now) and set(old["nodes"][0]) <= set(now["nodes"][0])


# -- the command line's JSON and the refresh report (#2345) -------------------------

#: The keys 1.0 renamed in format 2 of the command line's JSON and of the
#: refresh report, by the key that holds them: a write's counts and a fix's
#: words (ruling 264).
CLI_KEYS_1 = {
    "write": {"inserted": "inserts", "deleted": "deletes"},
    "fixes": {"reason": "why"},
}

CLI_HEAD = """\
import pyarrow as pa
import sverify as sv
from ibis import _
from sverify.io import DeltaSink, StaticSource

orders = StaticSource(
    pa.table({"id": [1, 2, 3], "customer": ["a", "b", "a"], "amount": [30, 5, 50]}),
    name="orders",
)
"""


def _paths(doc: object, at: tuple = ()) -> set[tuple]:
    """Every key path of a JSON document, list positions left out."""
    if isinstance(doc, dict):
        return {p for k, v in doc.items() for p in {(*at, k)} | _paths(v, (*at, k))}
    if isinstance(doc, list):
        return {p for v in doc for p in _paths(v, at)}
    return set()


def _renamed(paths: set[tuple]) -> set[tuple]:
    """Key paths of format 1 as format 2 names them: `CLI_KEYS_1`, and in a
    node's report (format 4 then) a route's keys (`ROUTE_KEYS_4`) and, from format
    6, its `run_gate` as `rewrites.gate`."""

    def name(p: tuple, i: int) -> str:
        k = p[i]
        if i >= 2 and p[i - 2] == "routes":
            return ROUTE_KEYS_4.get(k, k)
        return CLI_KEYS_1.get(p[i - 1], {}).get(k, k) if i else k

    def report_key(p: tuple) -> tuple:
        # A node's report of format 6 writes `run_gate` as `rewrites.gate` (#3837).
        return (*p[:-1], "rewrites", "gate") if p[-2:] == ("report", "run_gate") else p

    return {report_key(tuple(name(p, i) for i in range(len(p)))) for p in paths}


def _cli_json(argv: list[str], capsys: pytest.CaptureFixture[str]) -> dict:
    from sverify.cli import main

    main(argv)
    return json.loads(capsys.readouterr().out)


def test_cli_formats_only_rename_keys(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """Format 2 of the command line's JSON keeps every key of format 1
    (stored before 1.0 under `formats/main-portable/cli`), under the names
    `CLI_KEYS_1` gives the moved ones."""
    fix = tmp_path / "fix.py"
    fix.write_text(
        CLI_HEAD
        + "\n\n@sv.transform(requires={})\n"
        + "def doubled(orders):\n    return orders.select(orders.id, doubled=orders.amount * 2)\n"
        + "\n\nd = orders.pipe(doubled)\n"
    )
    stored = tmp_path / "stored.py"
    stored.write_text(
        CLI_HEAD
        + '\n\n@sv.transform(requires={"orders": [_.amount >= 0, _.amount < 1000]})\n'
        + "def doubled(orders):\n    return orders.select(orders.id, doubled=orders.amount * 2)\n"
        + f"\n\nstored = orders.pipe(doubled).write(DeltaSink({str(tmp_path / 'lake')!r}))\n"
    )
    folder = FORMATS / "main-portable" / "cli"
    for name, argv in [
        ("check-fix", ["check", str(fix), "--diff", "--format", "json"]),
        ("refresh", ["refresh", f"{stored}:stored", "--format", "json"]),
    ]:
        old = json.loads((folder / f"{name}.json").read_text())
        now = _cli_json(argv, capsys)
        assert (old["format"], now["format"]) == (1, 2)
        _valid(now, "cli.schema.json")
        assert _renamed(_paths(old)) != _paths(old), f"{name}: no renamed key stored"
        # Within 1.x a format may gain optional keys: every old key is kept, renamed.
        assert _renamed(_paths(old)) <= _paths(now), name


def test_refresh_report_only_renames_a_writes_counts(tmp_path: Path) -> None:
    """The refresh report of format 1 (each version's `quarantine/refresh.json`
    before 0.9.0) and of format 2 have the same keys but a write's `inserted`
    and `deleted`, named `inserts` and `deletes` (#2345)."""
    _, text = _quarantine_written(tmp_path)
    now = json.loads(text)
    assert now["format"] == 2 and now["nodes"][0]["write"].keys() >= {"inserts", "deletes"}
    for version in QUARANTINED:
        old = json.loads((FORMATS / version / "quarantine" / "refresh.json").read_text())
        assert old["format"] in (1, 2), version
        renamed = CLI_KEYS_1["write"] if old["format"] == 1 else {}
        write = {renamed.get(k, k) for k in old["nodes"][0]["write"]}
        assert write <= set(now["nodes"][0]["write"]), version


def test_the_lineage_facet_keeps_its_keys(tmp_path: Path) -> None:
    """Format 3 of the `sverify_contract` facet keeps every key of format 2
    (stored before 1.0 under `formats/main-portable/openlineage`), with the
    route's `kind` named `taken` as in the report JSON (#2345). sverify
    never reads the facet's route back."""
    from ibis import _

    import sverify.openlineage as ol
    from sverify.io import DeltaSink, StaticSource

    orders = StaticSource(
        pa.table({"id": [1, 2, 3], "cust": [10, 20, 10], "amount": [30, 5, 50]}), name="orders"
    )

    @sv.transform(
        requires={"orders": [_.amount >= 0, _.amount < 1000, sv.key("id")]},
        ensures=[_.amount > 10, sv.key("id")],
    )
    def paid(orders):
        return orders.filter(orders.amount > 10)

    log = tmp_path / "events.jsonl"
    node = orders.pipe(paid).write(DeltaSink(str(tmp_path / "paid")))
    node.refresh(lineage=ol.Lineage(log, namespace="shop"))
    done = json.loads(log.read_text().splitlines()[-1])
    now = done["outputs"][0]["facets"]["sverify_contract"]
    old = json.loads((FORMATS / "main-portable" / "openlineage" / "facet.json").read_text())
    assert (old["format"], now["format"]) == (2, 3)
    assert "kind" in old["route"] and now["route"]["taken"] == old["route"]["kind"]
    renamed = {("route", "taken") if p == ("route", "kind") else p for p in _paths(old)}
    assert renamed <= _paths(now)

"""An engine's manifest (#5010): the checker prints everything it holds for an engine as one
sealed JSON file, and reads it back. That a built-in engine's manifest is itself again after the
round trip is checked in Lean (`SubstraitLean/Manifests.lean`); here, what a caller of the
checker sees."""

from __future__ import annotations

import hashlib
import json
import re
import subprocess
from pathlib import Path
from typing import Any

import pytest

import sverify as sv
from _repo import ROOT, needs_repo
from sverify import _checker, _plugins, _support, contracts
from sverify._checker import run_checker
from sverify.cli import main
from sverify.cli._common import ExitCode
from sverify.engine import checker_path

ENGINES = ["duckdb", "polars", "spark"]
#: Every key of the built-in manifests, one path a line.
KEYS = Path(__file__).parent / "data" / "manifest_keys.txt"
#: The checker's own `--contract` requests.
CONTRACTS = "tests/contracts"


def run(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [str(checker_path()), *args], capture_output=True, text=True, timeout=60, check=False
    )


def printed(engine: str) -> dict[str, Any]:
    done = run("--manifest", engine)
    assert done.returncode == 0, done.stderr
    assert done.stdout.count("\n") == 1
    return json.loads(done.stdout)


def checked(tmp_path: Path, text: str) -> subprocess.CompletedProcess[str]:
    path = tmp_path / "manifest.json"
    path.write_text(text, encoding="utf-8")
    return run("--check-manifest", str(path))


@pytest.mark.parametrize("engine", ENGINES)
def test_a_printed_manifest_is_read_back(tmp_path: Path, engine: str) -> None:
    manifest = printed(engine)
    header = manifest["header"]
    assert header["engine"] == engine
    done = checked(tmp_path, json.dumps(manifest))
    assert done.returncode == 0, done.stderr
    assert json.loads(done.stdout) == {k: header[k] for k in ("engine", "schema", "seal")}


def test_the_seal_is_the_contents_and_not_the_files_bytes(tmp_path: Path) -> None:
    """A copy with other whitespace, key order and escapes holds the same contents."""
    manifest = printed("spark")
    shuffled = {k: manifest[k] for k in reversed(manifest)}
    assert checked(tmp_path, json.dumps(shuffled, indent=2, ensure_ascii=False)).returncode == 0


def test_the_header_names_the_checkers_own_model() -> None:
    done = run("--model")
    assert done.returncode == 0, done.stderr
    model = json.loads(done.stdout)
    header = printed("duckdb")["header"]
    assert model["model"] == header["model"]
    assert header["schema"] in model["schemas"]


@needs_repo
def test_the_model_names_sverifys_version() -> None:
    import tomllib

    root = Path(__file__).resolve().parents[2]
    version = tomllib.loads((root / "python" / "pyproject.toml").read_text())["project"]["version"]
    model = json.loads(run("--model").stdout)["model"]
    assert model is not None and model["sverify"] == version


def _edit(manifest: dict[str, Any], path: str, value: Any) -> dict[str, Any]:
    *keys, last = path.split(".")
    at = manifest
    for k in keys:
        at = at[k]
    at[last] = value
    return manifest


@pytest.mark.parametrize(
    ("path", "value", "why"),
    [
        ("profile.sameLibm", None, "header.seal: "),
        ("header.generated_proofs", None, "header: "),
        ("header.schema", 99, "header.schema: 99, and this sverify reads schema 2: "),
        ("header.schema", 1, "header.schema: 1, and this sverify reads schema 2: "),
        ("profile.surprise", 1, "profile.surprise: a key this sverify does not know"),
        ("surprise", {}, "surprise: a key this sverify does not know"),
    ],
)
def test_an_edited_manifest_is_refused_by_name(
    tmp_path: Path, path: str, value: Any, why: str
) -> None:
    done = checked(tmp_path, json.dumps(_edit(printed("duckdb"), path, value)))
    assert done.returncode == 1 and done.stdout == ""
    assert done.stderr.startswith(f"error: manifest: {why}"), done.stderr
    assert done.stderr.count("\n") == 1


def test_the_reader_is_strict_inside_a_row(tmp_path: Path) -> None:
    """Lean's derived decoders ignore a key they don't know and read an absent optional field as
    none. The reader refuses both, at any depth, by the place."""
    manifest = printed("duckdb")
    row = manifest["rows"][0][1][1]
    row["surprise"] = 1
    done = checked(tmp_path, json.dumps(manifest))
    assert done.returncode == 1
    assert done.stderr.startswith("error: manifest: rows[0][1][1].surprise: a key this sverify")
    del row["surprise"], row["engine"]
    done = checked(tmp_path, json.dumps(manifest))
    assert done.returncode == 1
    assert done.stderr == "error: manifest: rows[0][1][1].engine: missing\n"


def _keys(value: Any, path: str = "") -> set[str]:
    """The path of every key in `value`, the places in a list left out."""
    if isinstance(value, dict):
        return {f"{path}.{k}".lstrip(".") for k in value} | {
            p for k, v in value.items() for p in _keys(v, f"{path}.{k}")
        }
    if isinstance(value, list):
        return {p for v in value for p in _keys(v, path)}
    return set()


def test_the_formats_keys_are_as_pinned() -> None:
    """The keys are Lean's field names, so a renamed field is a change of format: it fails here,
    and is answered with a new schema (`Manifest.schema`). Every field of a section is in every
    manifest; below that, which kinds of evidence or choice appear depends on the engines' rows.
    Templates are left out: their keys are the model's functions, which come and go with it."""
    manifests = [printed(e) for e in ENGINES]
    for m in manifests:
        for table in ("un", "bin"):
            forms = [form for _, form in m["lowering"][table]]
            for form in forms:
                if "template" in form:
                    form["template"]["tmpl"] = None
            m["lowering"][table] = forms
        for family in m["lowering"]["families"]:
            for case in family["cases"]:
                if "template" in case["form"]:
                    case["form"]["template"]["tmpl"] = None
        for table in ("own", "portable") if "lift" in m else ():
            for row in m["lift"][table]["scalars"] + m["lift"][table]["aggregates"]:
                if "template" in row["form"]:
                    row["form"]["template"]["tmpl"] = None
    found = set().union(*map(_keys, manifests))
    pinned = set(KEYS.read_text(encoding="utf-8").split())
    assert found <= pinned, sorted(found - pinned)
    fields = {k for k in pinned if k.count(".") <= 1}
    assert fields <= found, sorted(fields - found)


#: What sverify trusts beside Lean's own three axioms (`docs/trusted-base.md`).
TRUSTED = {"propext", "Classical.choice", "Quot.sound", "Substrait.FloatCode.exp_fin"}


@pytest.mark.parametrize("engine", ENGINES)
def test_the_header_lists_the_axioms_of_every_theorem_it_names(engine: str) -> None:
    header = printed(engine)["header"]
    axioms = set(header["axioms"])
    # `sorryAx` stands for the generated proofs a plain build leaves unchecked.
    assert axioms - {"sorryAx"} == TRUSTED
    assert ("sorryAx" in axioms) != header["generated_proofs"]


def test_an_axiom_outside_the_trusted_base_makes_the_proofs_tests() -> None:
    manifest = json.loads(from_outside("spark", "mydb"))
    manifest["header"] |= {"generated_proofs": True}
    evidence = {}
    for name, axioms in {
        "ours": ["propext"],
        "theirs": ["propext", "Mine.axiom"],
        "unsaid": None,
    }.items():
        manifest["header"] |= {"engine": name, "axioms": axioms}
        load, options = served(
            ("--load-manifests", json.dumps([sealed(manifest)])), ("--options", "")
        )
        assert "seal" in json.loads(load[1])["manifests"][0], load[1]
        rows = json.loads(options[1])["choices"][name]
        evidence[name] = "proved" in {row.get("evidence") for row in rows}
    assert evidence == {"ours": True, "theirs": False, "unsaid": False}


@pytest.mark.parametrize("engine", ENGINES)
def test_the_manifest_refuses_what_the_record_does(engine: str) -> None:
    """A record states why its engine refuses a function (`EnginePlugin.refuses`); the
    manifest refuses the same ones, with the same reason and the same link."""
    record = _plugins.plugins()[engine]
    refused = {r["name"] for r in printed(engine)["functions"]["refused"]}
    assert refused == {n for n in record.refuses if isinstance(n, str)}
    entry = _checker.engine_entry(record)
    assert {n: (r.reason, _support._tracker(r, engine)) for n, r in entry.refused.items()} == dict(
        record.refuses
    )


@needs_repo
def test_the_facts_a_manifest_names_are_the_engines() -> None:
    root = Path(__file__).resolve().parents[2]
    for engine in ENGINES:
        manifest = printed(engine)
        profile = manifest["profile"]
        shown = [i for r in manifest["functions"]["refused"] for i in r["ids"] or ()]
        for fact in [*(profile["sameLibm"] or []), *profile["context"].values(), *shown]:
            assert (root / "engines" / engine / "facts" / f"{fact}.json").exists(), fact


def test_the_tables_hold_the_functions_and_settings() -> None:
    tables = json.loads(run("--options").stdout)
    for engine in ENGINES:
        manifest = printed(engine)
        assert tables["functions"][engine] == manifest["functions"]
        assert tables["profiles"][engine]["settings"] == manifest["settings"]
        assert tables["profiles"][engine]["context"] == manifest["profile"]["context"]


def test_a_verdict_for_its_own_run_is_refused_from_outside() -> None:
    manifest = json.loads(from_outside("duckdb", "mydb"))
    manifest["lift"]["ownVerdict"] = True
    [load] = served(("--load-manifests", json.dumps([sealed(manifest)])))
    [answer] = json.loads(load[1])["manifests"]
    assert answer["refused"].startswith(
        "lift.ownVerdict: true, and only an engine of sverify's own"
    )


def test_an_engine_that_lacks_a_function_refuses_it_in_its_lowering() -> None:
    """`profile.missing` and the lowering give one answer (`LoweringTable.missing?`)."""
    manifest = printed("polars")
    assert "md5" in {name for name, _ in manifest["profile"]["missing"]}
    entries = {json.dumps(f): form for f, form in manifest["lowering"]["un"]}
    reason = entries['"md5"']["refused"]["reason"]
    assert "polars-string-functions-missing" in reason


def test_an_own_verdict_needs_a_proof_of_every_row(tmp_path: Path) -> None:
    """DuckDB's verdict under its own semantics stands for its run, so each row of its own lift
    is proved or refused (#5014). Spark's says nothing of its run, and Polars has no SQL."""
    stated = {e: printed(e).get("lift", {}).get("ownVerdict") for e in ENGINES}
    assert stated == {"duckdb": True, "polars": None, "spark": False}
    manifest = printed("duckdb")
    row = manifest["lift"]["own"]["scalars"][0]
    assert row["proved"] == "liftDuckDB.divInt"
    row["proved"] = None
    done = checked(tmp_path, json.dumps(manifest))
    assert done.returncode == 1 and done.stderr.startswith("error: manifest: header.seal: ")
    # Sealed anew, as whoever writes a file can.
    manifest["header"]["seal"] = re.findall(r"[0-9a-f]{64}", done.stderr)[1]
    done = checked(tmp_path, json.dumps(manifest))
    assert done.returncode == 1
    assert done.stderr.startswith(f"error: manifest: lift.ownVerdict: {row['construct']} has no")


def test_a_manifest_without_one_of_its_sections_is_refused(tmp_path: Path) -> None:
    manifest = printed("polars")
    del manifest["rows"]
    done = checked(tmp_path, json.dumps(manifest))
    assert done.returncode == 1 and done.stderr.startswith("error: manifest: ")


def test_a_manifest_cut_short_is_refused(tmp_path: Path) -> None:
    text = json.dumps(printed("polars"))
    done = checked(tmp_path, text[: len(text) // 2])
    assert done.returncode == 1
    assert done.stderr.startswith("error: manifest: not JSON, or cut short")


def test_an_engine_without_a_manifest_is_refused_naming_the_others() -> None:
    done = run("--manifest", "nope")
    assert done.returncode == 2 and done.stdout == ""
    assert "nope" in done.stderr and all(e in done.stderr for e in ENGINES)
    assert run("--manifest").returncode == 2


def served(*requests: tuple[str, str]) -> list[tuple[int, str, str]]:
    """The answers of one `--serve` process to `(flag, input)` requests, in order."""
    frames = b"".join(
        b"%s %d\n" % (flag.encode(), len(text.encode())) + text.encode() for flag, text in requests
    )
    done = subprocess.run(
        [str(checker_path()), "--serve"], input=frames, capture_output=True, timeout=60, check=True
    )
    rest, answers = done.stdout, []
    while rest:
        status, _, rest = rest.partition(b"\n")
        code, out, err = (int(n) for n in status.split())
        answers.append((code, rest[:out].decode(), rest[out : out + err].decode()))
        rest = rest[out + err :]
    return answers


def test_a_running_checker_reads_a_manifest() -> None:
    """`--check-manifest` is a mode, so `--serve` answers it without a new process."""
    [(code, out, err)] = served(("--check-manifest", run("--manifest", "duckdb").stdout))
    assert (code, err) == (0, "")
    assert json.loads(out)["engine"] == "duckdb"


def test_a_tested_row_from_outside_owes_no_issue_of_sverify_s() -> None:
    """An engine package has no number in sverify's tracker to give (ruling 586): its rows and
    its verdicts are those of the same manifest with one. The facts settle the label, and an
    issue of a row that has them isn't listed (ruling 576 F)."""
    named = from_outside("polars", "mydb")
    manifest = json.loads(named)
    entries = [
        e for _, (_, row) in manifest["rows"] for e in (row["evidence"], row["rerunEvidence"])
    ]
    entries += [e for _, (_, (_, e)) in manifest["profile"]["reruns"]]
    tested = [e[k] for e in entries if isinstance(e, dict) for k in ("tested", "probed") if k in e]
    assert any(t["issue"] for t in tested)
    for t in tested:
        t["issue"] = None
    asked = request("SELECT x, COUNT(*) AS c FROM t GROUP BY x", requires=BOUNDED)
    [(code, plain)], [(code1, bare)] = under([named], asked), under([sealed(manifest)], asked)
    assert code == code1
    mine, theirs = bare["engines"]["mydb"], plain["engines"]["mydb"]
    assert mine["facts"] and mine["issues"] == []
    assert mine == theirs
    assert without(bare, "mydb") == without(plain, "mydb")


def test_the_author_is_told_where_no_rerun_is_stated(tmp_path: Path) -> None:
    """An option that chooses a member without a rerun is information: the answer stays."""
    manifest = json.loads(from_outside("spark", "mydb"))
    for _, (_, row) in manifest["rows"]:
        row["rerun"] = None
    manifest["profile"]["reruns"] = []
    done = checked(tmp_path, sealed(manifest))
    assert done.returncode == 0 and json.loads(done.stdout)["engine"] == "mydb", done.stderr
    notes = done.stderr.splitlines()
    options = [n.split(" at ")[1].split(" ")[0] for n in notes]
    # A row at `round_zero_sign` with facts is read as the same on every run (`withReruns`).
    assert options == ["zero_sign"]
    assert all(n.startswith("note: profile.reruns: ") and "refused on mydb" in n for n in notes)


def test_a_pick_reads_the_engines_own_statement(tmp_path: Path) -> None:
    """A manifest from before picks read `zero_sign` states it for all groups and not for
    `agg.first`: a pick of a list is open there, and the author is told (#6996)."""
    stated = from_outside("duckdb", "mydb")
    manifest = json.loads(stated)
    reruns = manifest["profile"]["reruns"]
    [pick] = [r for r in reruns if r[0] == "agg.first" and r[1][0] == "zero_sign"]
    reruns.remove(pick)
    silent = sealed(manifest)
    done = checked(tmp_path, silent)
    assert done.returncode == 0 and "zero_sign (agg.first)" in done.stderr
    asked = request(
        "SELECT g, first([x, x] ORDER BY n) AS f FROM t GROUP BY g", ensures=[sv.equivalent()]
    )
    codes = []
    for text in (stated, silent):
        [(_, report)] = under([text], asked)
        found = report["engines"]["mydb"]["open_members"]
        codes.append([p["code"] for p in found if p["group"] == "agg.first"])
    assert codes[1] == ["rerun_unknown"] and codes[0] != codes[1]


def from_outside(engine: str, name: str, **choices: str) -> str:
    """The built-in `engine`'s manifest as one for `name`, sealed again, with `choices` in its
    table. It claims no verdict for its own run."""
    manifest = printed(engine)
    manifest["header"]["engine"] = name
    if "lift" in manifest:
        manifest["lift"]["ownVerdict"] = False
    for _, choice in manifest["table"]["choices"]:
        choice[1] = choices.get(choice[0], choice[1])
    return sealed(manifest)


def dividing_by_the_reciprocal(name: str) -> str:
    """Polars's manifest as one for `name`, which no shim makes divide doubles exactly."""
    manifest = json.loads(from_outside("polars", name))
    [row] = [
        row
        for group, (option, row) in manifest["rows"]
        if (group, option) == ("fp.div", "rounding")
    ]
    row |= {"cls": "approx", "shim": None, "shimText": ""}
    row["q"]["floats"] = {"within": {"bound": "plan"}}
    shims = manifest["profile"]["shims"]
    shims.remove(["exact_division", "expression"])
    return sealed(manifest)


def sealed(manifest: dict[str, Any]) -> str:
    """The manifest's text, with the seal of its contents."""
    header = {k: v for k, v in manifest["header"].items() if k != "seal"}
    text = json.dumps(
        manifest | {"header": header}, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    )
    seal = hashlib.sha256(text.encode()).hexdigest()
    return json.dumps(manifest | {"header": header | {"seal": seal}})


def test_a_running_checker_loads_engines_from_their_manifests() -> None:
    """Each text is answered for alone, and the tables then hold the loaded engines beside
    sverify's own (#5012)."""
    good, twice = from_outside("polars", "mydb"), from_outside("spark", "twice")
    texts = [good, "{", run("--manifest", "duckdb").stdout, twice, twice]
    load, options, lowering, again = served(
        ("--load-manifests", json.dumps(texts)),
        ("--options", ""),
        ("--lowering-table", ""),
        ("--load-manifests", json.dumps([good])),
    )
    assert load[0] == 0, load[2]
    mine, broken, own, *both = json.loads(load[1])["manifests"]
    assert mine["seal"] == json.loads(good)["header"]["seal"]
    assert broken["engine"] is None and "not JSON" in broken["refused"]
    assert own["engine"] == "duckdb" and "sverify's own" in own["refused"]
    assert all("2 manifests are for it" in b["refused"] for b in both)
    choices = json.loads(options[1])["choices"]
    assert {*ENGINES, "mydb"} <= set(choices) and "twice" not in choices
    evidence = {e: {row.get("evidence") for row in choices[e]} for e in ("polars", "mydb")}
    # A proof from outside counts where the build that printed the manifest checked its own.
    checked_build = json.loads(good)["header"]["generated_proofs"]
    assert ("proved" in evidence["mydb"]) == checked_build
    if checked_build:
        assert choices["mydb"] == choices["polars"]
    templates = json.loads(lowering[1])
    assert templates["mydb"] == templates["polars"] and "twice" not in templates
    assert again[0] == 1 and "comes once" in again[2]


def request(query: str, **verify: Any) -> dict[str, Any]:
    """The `--contract` request `sv.verify` sends for `query`."""
    sent: list[str] = []

    def spy(flags: tuple[str, ...], stdin: str) -> tuple[int, str, str]:
        if flags == ("--contract",):
            sent.append(stdin)
        return run_checker(flags, stdin)

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(contracts, "run_checker", spy)
        sv.verify(query, tables=DOUBLES, counterexamples=0, on_inferred="warn", **verify)
    return json.loads(sent[0])


#: A double `x` in [-1, 1] and an integer `n` in [0, 1e7], a million rows at most.
DOUBLES = {"t": {"g": "int64", "x": "float64", "n": "int64"}}
BOUNDED = {
    "t": [
        "x IS NULL OR x BETWEEN -1 AND 1",
        "n IS NULL OR n BETWEEN 0 AND 10000000",
        sv.max_rows(1_000_000),
    ]
}
#: What nothing bounds: an engine of these fails whatever the checker asks of all engines at once.
UNBOUND = {"sum_order": "any", "window_sum_algo": "any", "stat_algo": "any"}


def under(manifests: list[str], *requests: dict[str, Any]) -> list[tuple[int, dict[str, Any]]]:
    """Each request's exit code and report, in a process that loaded `manifests`."""
    asked = [("--contract", json.dumps(r)) for r in requests]
    if manifests:
        load, *answers = served(("--load-manifests", json.dumps(manifests)), *asked)
        assert all("seal" in m for m in json.loads(load[1])["manifests"]), load[1]
    else:
        answers = served(*asked)
    return [(code, json.loads(out)) for code, out, _ in answers]


def without(value: Any, *engines: str) -> Any:
    if isinstance(value, dict):
        return {k: without(v, *engines) for k, v in value.items() if k not in engines}
    return [without(v, *engines) for v in value] if isinstance(value, list) else value


def own_part(report: dict[str, Any], *engines: str) -> dict[str, Any]:
    """The report without the loaded `engines`: their entries, and the margin checks that name
    none but them."""
    out = without(report, *engines)
    return out | {"margin_checks": [c for c in out["margin_checks"] if c["engines"]]}


FRAME = "OVER (PARTITION BY g ORDER BY n ROWS BETWEEN 2 PRECEDING AND CURRENT ROW)"


def bounded_window() -> dict[str, Any]:
    """A request whose postcondition holds on the doubles of every engine with a known window
    algorithm."""
    return request(
        f"SELECT g, AVG(x) {FRAME} AS s FROM t",
        requires={"t": ["x BETWEEN 1 AND 100", "n BETWEEN 0 AND 1000", sv.max_rows(1000)]},
        ensures=["s IS NULL OR s < 1e9"],
    )


def test_a_loaded_engine_changes_nothing_said_of_the_others() -> None:
    """The report without the loaded engines' entries is the same with none, one and two loaded,
    and an engine's own entry the same with and without a second (F409, ruling 547)."""
    queries = [
        "SELECT g, SUM(x) AS s FROM t GROUP BY g",
        "SELECT g, AVG(x) AS s FROM t GROUP BY g",
        "SELECT g, STDDEV_SAMP(x) AS s FROM t GROUP BY g",
        f"SELECT g, SUM(x) {FRAME} AS s FROM t",
        "SELECT g, SUM(x) AS s FROM t GROUP BY g HAVING SUM(x) > 0.5",
        "SELECT g, n FROM t WHERE n > 3",
    ]
    asked = [request(q, requires=BOUNDED, ensures=["g IS NULL OR g IS NOT NULL"]) for q in queries]
    asked.append(bounded_window())
    queries.append("the window average")
    loose = from_outside("polars", "mydb", **UNBOUND)
    other = from_outside("spark", "other", **UNBOUND)
    none, one, two = under([], *asked), under([loose], *asked), under([loose, other], *asked)
    for query, (code, plain), (code1, with1), (code2, with2) in zip(
        queries, none, one, two, strict=True
    ):
        assert code == code1 == code2, query
        assert json.dumps(own_part(with1, "mydb")) == json.dumps(plain), query
        assert json.dumps(own_part(with2, "mydb", "other")) == json.dumps(plain), query
        assert json.dumps(own_part(with2, "other")) == json.dumps(with1), query
        assert "mydb" in with1["engines"] and "other" in with2["engines"]


def test_a_loaded_engine_gets_the_answers_of_the_entry_its_manifest_was_printed_from() -> None:
    """Whether a plan is lowered exactly, takes the exact route and is on branch (i), read from the
    manifest's lowering (#5020). The reasons beside the branch are explanation and may differ, but
    a plan on branch (ii) always has one."""
    queries = [
        "SELECT g, n FROM t WHERE n > 3",
        "SELECT g, COUNT(*) AS c FROM t GROUP BY g",
        "SELECT g, SUM(x) AS s FROM t GROUP BY g",
        "SELECT g, n % 7 AS m FROM t",
        "SELECT g, x / 3.0 AS q FROM t",
        "SELECT g, ROUND(x, 2) AS r FROM t",
        "SELECT g, SQRT(ABS(x)) AS r FROM t",
        "SELECT g, CAST(x AS BIGINT) AS i FROM t",
    ]
    asked = [
        request(q, requires=BOUNDED, ensures=["g IS NULL OR g IS NOT NULL"])
        | {"exact_route": True, "d77_branch": True}
        for q in queries
    ]
    loaded = [from_outside(e, f"{e}_twin") for e in ENGINES]
    seen: dict[str, set[bool]] = {"exact": set(), "route": set(), "branch": set()}
    for query, (code, report) in zip(queries, under(loaded, *asked), strict=True):
        assert code in (0, 4), query
        for e in ENGINES:
            exact, route = report["exact_lowering"], report["exact_route"]
            own, twin = report["d77_branch"][e], report["d77_branch"][f"{e}_twin"]
            assert exact[e] == exact[f"{e}_twin"], (query, e)
            assert route[e] == route[f"{e}_twin"], (query, e)
            for key in ("branch", "native_run", "double_agg"):
                assert own[key] == twin[key], (query, e, key)
            assert (twin["branch"] == "i") == (twin["reasons"] == []), (query, e)
            seen["exact"].add(exact[e])
            seen["route"].add(route[e]["route"])
            seen["branch"].add(own["branch"] == "i")
    assert seen["route"] == seen["branch"] == {True, False}
    assert True in seen["exact"]


def test_a_loaded_engine_is_refused_what_the_report_says_and_it_does_not_meet() -> None:
    """The report says that a window average below 1e9 is so on every engine's doubles, and nothing
    bounds this engine's. Under the engine's own profile, the report doesn't say it."""
    ask = bounded_window()
    loose, bounded = from_outside("polars", "loose", **UNBOUND), from_outside("polars", "tight")
    [(_, report), (_, own)] = under([loose, bounded], ask, ask | {"profile": "loose"})
    codes = {
        e: [p["code"] for p in report["engines"][e]["problems"]]
        for e in ("loose", "tight", "duckdb")
    }
    assert report["robust"][0]["robust"]
    assert codes == {"loose": ["report_not_met"], "tight": [], "duckdb": []}
    assert report["engines"]["loose"]["class"] == "refused"
    assert not own["robust"][0]["robust"]
    assert "report_not_met" not in [p["code"] for p in own["engines"]["loose"]["problems"]]
    assert own["engines"]["duckdb"] == report["engines"]["duckdb"]


def test_a_loaded_engine_is_refused_a_decision_on_a_mean_it_may_make_otherwise() -> None:
    """DuckDB's mean of integers keeps a threshold that an engine dividing by the reciprocal may
    miss (D52): a source issue of the loaded engine alone."""
    # The mean is at most 1e13, the sum's bound over one row. DuckDB's error there is 0.019 and
    # this engine's 0.022: the threshold lies between the two.
    query = "SELECT g FROM t GROUP BY g HAVING AVG(n) < 10000000000000.03"
    ask = request(query, requires=BOUNDED, semantics="duckdb")
    [(code, report), (own_code, own)] = under(
        [dividing_by_the_reciprocal("mydb")], ask, ask | {"profile": "mydb"}
    )
    assert code == 0, report["issues"]
    [problem] = [p for p in report["engines"]["mydb"]["problems"] if p["code"] == "report_not_met"]
    assert problem["exprs"] and not problem["conditions"]
    assert own_code == 4 and any(i["kind"] == "source_threshold" for i in own["issues"])


def test_a_loaded_engines_rows_rest_on_a_check_that_names_it() -> None:
    """A threshold on a double sum is decided by a check before the run: an engine whose sums it
    covers is named by it, and one whose sums it doesn't cover has no exact rows."""
    ask = request("SELECT g, SUM(x) AS s FROM t GROUP BY g HAVING SUM(x) > 0.5", requires=BOUNDED)
    covered, loose = from_outside("polars", "covered"), from_outside("polars", "loose", **UNBOUND)
    [(_, report)] = under([covered, loose], ask)
    [check] = report["margin_checks"]
    assert set(check["engines"]) == {*ENGINES, "covered"}
    assert report["rows_exact"] == dict.fromkeys((*ENGINES, "covered"), True) | {"loose": False}


@pytest.mark.parametrize(
    "name",
    ["floor", "group", "tool", "polars_families", "x_asks", "duckdb-portable", "DuckDB", "", "x y"],
)
def test_a_name_the_tables_use_is_refused(name: str) -> None:
    """`floor` is a key of `--lowering-table`, `group` and `tool` of `--dependencies`' rows."""
    text = from_outside("spark", name)
    load, lowering, lift = served(
        ("--load-manifests", json.dumps([text])), ("--lowering-table", ""), ("--lift-table", "")
    )
    assert json.loads(load[1])["manifests"][0]["refused"].startswith("header.engine: ")
    assert json.loads(lowering[1]) == json.loads(run("--lowering-table").stdout)
    assert json.loads(lift[1]) == json.loads(run("--lift-table").stdout)


def test_a_request_for_a_refused_engine_names_the_reason() -> None:
    edited = json.loads(from_outside("polars", "mydb"))
    edited["header"]["generated_proofs"] = not edited["header"]["generated_proofs"]
    _, asked = served(
        ("--load-manifests", json.dumps([json.dumps(edited)])),
        ("--transfer", json.dumps({"from": "reference", "to": "mydb", "depends": []})),
    )
    assert asked[0] == 1 and asked[2].startswith("error: mydb: header.seal: ")


def test_the_tables_of_a_process_that_loaded_nothing_are_the_commands() -> None:
    flags = ["--options", "--realizability", "--lowering-table", "--lift-table"]
    for flag, (code, out, _) in zip(flags, served(*((f, "") for f in flags)), strict=True):
        assert code == 0 and json.loads(out) == json.loads(run(flag).stdout), flag


def derived(engine: str, name: str) -> str:
    done = run("--derive-manifest", engine, name)
    assert done.returncode == 0, done.stderr
    return done.stdout


@pytest.mark.parametrize("engine", ENGINES)
def test_an_engine_that_runs_on_another_has_its_manifest_derived(
    tmp_path: Path, engine: str
) -> None:
    """The base's manifest under the engine's name, without what is about the base alone (ruling
    683): the versions its facts were probed at, the build and the axioms stay."""
    text, base = derived(engine, "mydb"), printed(engine)
    assert checked(tmp_path, text).returncode == 0
    manifest = json.loads(text)
    for k in ("functions", "table", "rows", "settings"):
        assert manifest[k] == base[k], k
    unnamed = {"engine": None, "seal": None}
    assert manifest["header"] | unnamed == base["header"] | unnamed
    assert manifest["header"]["engine"] == "mydb"
    assert manifest["profile"] == base["profile"] | {"exactRuns": None, "exactKeys": None}
    assert manifest["lowering"] == base["lowering"] | {"decisions": []}
    theorems = manifest["theorems"]
    assert theorems["sound"] == "Engine.renamed_sound"
    assert theorems["guardFree"] is None and theorems["marks"] is None
    assert "lift" not in manifest
    edited = text.replace("mydb", "mydc", 1)
    done = checked(tmp_path, edited)
    assert done.returncode == 1 and "header.seal: " in done.stderr


@needs_repo
@pytest.mark.parametrize("engine", ENGINES)
def test_a_derived_engine_gets_its_bases_verdicts(engine: str) -> None:
    """On the checker's own requests, each judged under the base's profile and the derived one's."""
    name = f"{engine}_twin"
    requests = [
        json.loads(p.read_text(encoding="utf-8")) for p in sorted((ROOT / CONTRACTS).glob("*.json"))
    ]
    assert len(requests) > 10
    asked = [r | {"profile": e} for r in requests for e in (engine, name)]
    answers = under([derived(engine, name)], *asked)
    codes = set()
    for base, twin in zip(answers[::2], answers[1::2], strict=True):
        assert base[0] == twin[0]
        codes.add(base[0])
        for key in ("ensures", "keys", "rows", "unchecked", "deterministic"):
            assert base[1][key] == twin[1][key], key
        # DuckDB's lift makes an overflow to ±∞ a scalar's value (`Request.underReference`). A
        # derived engine has no lift, so its report keeps that issue.
        more = [i for i in twin[1]["issues"] if i not in base[1]["issues"]]
        assert [i for i in twin[1]["issues"] if i not in more] == base[1]["issues"]
        assert {i["kind"] for i in more} <= (
            {"overflow to infinity"} if engine == "duckdb" else set()
        ), more
    assert len(codes) > 1


@pytest.mark.parametrize(
    ("base", "name", "why"),
    [
        ("mydb", "other", "mydb: no engine of this checker's; it has duckdb, polars, spark"),
        ("duckdb", "spark", "an engine of sverify's own, which a manifest doesn't replace"),
        ("duckdb", "MyDB", "a name is lower-case letters, digits and _"),
        ("duckdb", "floor", "a name sverify keeps"),
    ],
)
def test_a_name_no_engine_from_outside_may_have_derives_nothing(
    base: str, name: str, why: str
) -> None:
    done = run("--derive-manifest", base, name)
    assert (done.returncode, done.stdout) == (1, "")
    assert why in done.stderr


def _written(engine: str, name: str) -> dict[str, Any]:
    """A manifest as an author writes one: tested rows, no theorem, nothing said of a build."""
    manifest = json.loads(from_outside(engine, name))

    def tested(evidence: Any) -> Any:
        if not (isinstance(evidence, dict) and "proved" in evidence):
            return evidence
        return {"tested": {"ids": evidence["proved"]["facts"] or ["a-fact"], "issue": 1}}

    for _, (_, row) in manifest["rows"]:
        for k in ("evidence", "rerunEvidence"):
            row[k] = tested(row[k])
    profile = manifest["profile"]
    profile |= {"exactRuns": None, "exactKeys": None}
    profile["reruns"] = json.loads(json.dumps(profile["reruns"]), object_hook=tested)
    manifest["lowering"]["decisions"] = []
    del manifest["theorems"], manifest["header"]["seal"]
    manifest.pop("lift", None)
    return manifest


def _seal(tmp_path: Path, manifest: dict[str, Any]) -> subprocess.CompletedProcess[str]:
    path = tmp_path / "written.json"
    path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return run("--seal-manifest", str(path))


def test_a_manifest_written_by_hand_is_sealed(tmp_path: Path) -> None:
    """No build speaks for it, and it loads whatever sverify's model is."""
    done = _seal(tmp_path, _written("spark", "mydb"))
    assert done.returncode == 0, done.stderr
    assert checked(tmp_path, done.stdout).returncode == 0
    header = json.loads(done.stdout)["header"]
    unbuilt = ("source", "toolchain", "model", "axioms")
    assert {k: header[k] for k in unbuilt} == dict.fromkeys(unbuilt)
    assert header["generated_proofs"] is False


def test_the_seal_names_a_function_only_the_lowering_refuses(tmp_path: Path) -> None:
    """The lowering says what sverify proved of a function, so an engine may run one that it
    refuses (688 F-3): the author is told both ways out, and the file is sealed. One that
    `functions.extra` lists is passed over: the author has said that the engine runs it."""
    manifest = _written("duckdb", "mydb")
    assert _seal(tmp_path, manifest).stderr == ""
    bin_ = manifest["lowering"]["bin"]
    at = next(i for i, (f, _) in enumerate(bin_) if f == "fatan2")
    bin_[at][1] = {"refused": {"reason": "MyDB has no ATAN2"}}
    done = _seal(tmp_path, manifest)
    assert done.returncode == 0 and "does not name atan2, which" in done.stderr
    assert "add it to functions.refused" in done.stderr
    assert "take its entry out of lowering" in done.stderr
    extra = _edit(json.loads(json.dumps(manifest)), "functions.extra", ["atan2"])
    done = _seal(tmp_path, extra)
    assert (done.returncode, done.stderr) == (0, "")
    row = {"name": "atan2", "reason": "MyDB has no ATAN2", "ids": None, "issue": None}
    manifest["functions"]["refused"] = [row]
    done = _seal(tmp_path, manifest)
    assert (done.returncode, done.stderr) == (0, "")


def test_a_manifest_of_schema_1_says_what_to_change(tmp_path: Path) -> None:
    """Its author has just run `seal`, so the message can't only say to seal it."""
    manifest = _edit(_written("polars", "mydb"), "header.schema", 1)
    manifest["functions"]["refused"] = [["md5", "no MD5"]]
    done = _seal(tmp_path, manifest)
    assert (done.returncode, done.stdout) == (1, "")
    assert "header.schema: 1, and this sverify reads schema 2" in done.stderr
    assert "set header.schema to 2, write each entry of functions.refused" in done.stderr


@pytest.mark.parametrize(
    ("row", "why"),
    [
        (["md5", "no MD5"], "error: manifest: "),
        ({"name": "md5", "reason": "no MD5"}, "functions.refused[0].ids: missing"),
        ({"name": "md5", "reason": "no MD5", "ids": [""], "issue": None}, "ids names no fact"),
        ({"name": "md5", "reason": "no MD5", "ids": None, "issue": 0}, "issue 0 is no issue"),
    ],
)
def test_a_refused_function_states_what_the_schema_asks(tmp_path: Path, row: Any, why: str) -> None:
    manifest = _written("polars", "mydb")
    manifest["functions"]["refused"] = [row]
    done = _seal(tmp_path, manifest)
    assert (done.returncode, done.stdout) == (1, "")
    assert why in done.stderr


def test_a_black_box_of_the_engines_own_is_sealed(tmp_path: Path) -> None:
    """What the checker does with one: `test_manifest_black_boxes.py`."""
    manifest = _written("duckdb", "mydb")
    manifest["black_boxes"] = {"scalars": [], "aggregates": []}
    assert _seal(tmp_path, manifest).returncode == 0
    manifest["black_boxes"]["scalars"] = [
        {
            "name": "mydb_soundex",
            "sql": "SOUNDEX({0})",
            "args": ["str"],
            "result": "str",
            "strict": True,
            "raises": "never",
            "laws": [["non_null"]],
            "sample": "A100",
            "evidence": {"tested": {"ids": ["mydb-soundex"], "issue": None}},
        }
    ]
    done = _seal(tmp_path, manifest)
    assert done.returncode == 0, done.stderr
    manifest["black_boxes"]["scalars"][0]["evidence"] = {
        "proved": {"thm": "a_theorem", "facts": []}
    }
    done = _seal(tmp_path, manifest)
    assert done.returncode == 1
    assert "black_boxes: mydb_soundex: evidence: a_theorem: no theorem" in done.stderr


def test_a_proof_is_not_sealed_by_hand(tmp_path: Path) -> None:
    manifest = _written("spark", "mydb")
    manifest["rows"][0][1][1]["evidence"] = {"proved": {"thm": "Rel.spark_sound", "facts": []}}
    done = _seal(tmp_path, manifest)
    assert (done.returncode, done.stdout) == (1, "")
    assert "rows[0].evidence: Rel.spark_sound: a manifest written by hand names no theorem" in (
        done.stderr
    )
    own = _written("spark", "mydb")
    own["header"]["engine"] = "spark"
    assert "an engine of sverify's own" in _seal(tmp_path, own).stderr


def test_the_command_writes_what_the_checker_prints(tmp_path: Path, capsys) -> None:
    assert main(["manifest", "derive", "spark", "mydb"]) == 0
    assert capsys.readouterr().out == derived("spark", "mydb")
    written = tmp_path / "mydb.json"
    written.write_text(json.dumps(_written("spark", "mydb")), encoding="utf-8")
    # Sealed in place.
    assert main(["manifest", "seal", str(written), "-o", str(written)]) == 0
    said = capsys.readouterr()
    assert said.out == "" and said.err.startswith(
        "note: functions.refused: does not name sverify_split_first, which the lowering refuses."
    )
    assert checked(tmp_path, written.read_text(encoding="utf-8")).returncode == 0


def test_a_refusal_goes_to_stderr_and_writes_no_file(tmp_path: Path, capsys) -> None:
    out = tmp_path / "out.json"
    unread = tmp_path / "unread.json"
    unread.write_text("{", encoding="utf-8")
    for args, why in [
        (["derive", "duckdb", "polars"], "an engine of sverify's own"),
        (["derive", "mydb", "other"], "no engine of this checker's"),
        (["seal", str(unread)], "not JSON"),
        (["seal", str(tmp_path / "none.json")], "none.json"),
    ]:
        assert main(["manifest", *args, "-o", str(out)]) == ExitCode.USAGE
        said = capsys.readouterr()
        assert said.out == "" and why in said.err, args
        assert not out.exists()


def test_the_command_asks_the_checker_sverify_ships(monkeypatch, capsys) -> None:
    """Not the one a package or `$SVERIFY_CHECKER` names."""
    monkeypatch.setenv("SVERIFY_CHECKER", "/no/such/checker")
    assert main(["manifest", "derive", "duckdb", "mydb"]) == 0
    assert json.loads(capsys.readouterr().out)["header"]["engine"] == "mydb"

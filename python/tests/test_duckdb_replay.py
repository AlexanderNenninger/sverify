"""The DuckDB replay's gate (`sverify_dev.duckdb_replay`, #242): which changes against the
ledgers fail it."""

from sverify_dev import duckdb_replay, slt


def test_regressions_and_new_disagreements_fail():
    before = {"a": "agree", "b": "refused", "c": "disagree", "d": "skipped", "e": "agree"}
    after = {"a": "disagree", "b": "disagree", "c": "agree", "d": "agree", "e": "agree"}
    worse, better = duckdb_replay.compare(before, after)
    assert worse == ["a: agree -> disagree", "b: refused -> disagree"]
    assert better == ["c: disagree -> agree", "d: skipped -> agree"]


def test_an_agreement_that_becomes_a_refusal_fails():
    worse, _ = duckdb_replay.compare({"q": "agree"}, {"q": "refused"})
    assert worse == ["q: agree -> refused"]


def test_a_query_the_replay_no_longer_gives_fails_if_it_agreed():
    before = {"a": "agree", "b": "refused", "c": "disagree"}
    worse, better = duckdb_replay.compare(before, {})
    assert worse == ["a: agree -> gone"]
    assert better == []


def test_queries_sharing_a_line_keep_their_own_class():
    one = {"file": "f.test", "line": 29, "sql": "select mad(r::tinyint)", "cls": "agree"}
    two = {"file": "f.test", "line": 29, "sql": "select mad(r::decimal(4,1))", "cls": "agree"}
    before = {duckdb_replay._key(r): duckdb_replay._state(r) for r in (one, two)}
    after = {duckdb_replay._key(one): "agree", duckdb_replay._key(two): "refused"}
    worse, _ = duckdb_replay.compare(before, after)
    assert worse == ["f.test:29: agree -> refused"]


def test_a_long_query_is_keyed_as_the_ledgers_clip_it():
    long = "select " + "x, " * 100
    fresh = {"file": "f.test", "line": 1, "sql": slt._clip(long, 1000), "cls": "agree"}
    stored = {"file": "f.test", "line": 1, "sql": slt._clip(long, 120), "cls": "agree"}
    assert duckdb_replay._key(fresh) == duckdb_replay._key(stored)


def test_an_agreement_whose_engine_run_is_now_refused_fails():
    ran = {"file": "f", "line": 1, "sql": "s", "cls": "agree", "engine": "[[1]]"}
    refused = {**ran, "engine": "refused: no writer"}
    worse, _ = duckdb_replay.compare(
        {"q": duckdb_replay._state(ran)}, {"q": duckdb_replay._state(refused)}
    )
    assert worse == ["q: agree -> agree (engine refused)"]
    assert duckdb_replay._state(refused) in duckdb_replay.DECIDED


def test_a_query_the_checker_timed_out_on_is_no_lost_agreement():
    """A slow query's time depends on the runner's load: it took 140 s in a batch run
    and was within the limit in the PR's (batch #4807)."""
    timed_out = {
        "cls": "skipped",
        "reason": f"harness: the checker took over {slt.CHECK_TIMEOUT} s",
    }
    assert duckdb_replay._state(timed_out) == duckdb_replay.TIMED_OUT
    assert duckdb_replay._state({"cls": "skipped", "reason": "harness: a crash"}) == "skipped"
    worse, _ = duckdb_replay.compare({"q": "agree"}, {"q": duckdb_replay.TIMED_OUT})
    assert worse == []
    worse, _ = duckdb_replay.compare({"q": "agree"}, {"q": "skipped"})
    assert worse == ["q: agree -> skipped"]


def test_benchmark_mismatches_fail():
    # The benchmarks' stages: a query that newly stops at the eval check disagrees.
    worse, better = duckdb_replay.compare(
        {"q1": "lift", "q2": "eval"}, {"q1": "eval", "q2": "agree"}
    )
    assert worse == ["q1: lift -> eval"]
    assert better == ["q2: eval -> agree"]


def test_the_sample_is_stable():
    known = {
        ("x.test", 1, "s"): "agree",
        ("y.test", 1, "s"): "refused",
        ("z.test", 2, "t"): "disagree",
    }
    # The order the ledger lists its queries in does not matter.
    reordered = dict(reversed(known.items()))
    assert list(reordered) != list(known)
    for n in (0, 1):
        assert duckdb_replay.sample(known, n) == duckdb_replay.sample(reordered, n)
    assert set(duckdb_replay.sample(known, 0)) == {"x.test", "z.test"}
    assert len(duckdb_replay.sample(known, 1)) == 1


def test_a_file_the_ledger_compared_and_this_run_skipped_fails():
    skips = {"a.test": "harness: the replay process crashed", "b.test": "require: tpch"}
    assert duckdb_replay.newly_skipped(skips, {"b.test": "require: tpch"}) == [
        "a.test: compared -> skipped (harness: the replay process crashed)"
    ]


def test_a_file_stopped_at_the_timeout_is_no_lost_agreement_but_shows():
    skips = {"a.test": "timeout: the file took over 300 s", "b.test": "harness: crashed"}
    assert duckdb_replay.newly_skipped(skips, {}) == [
        "b.test: compared -> skipped (harness: crashed)"
    ]
    assert duckdb_replay.timed_out(skips, {}, {}) == ["a.test: timeout: the file took over 300 s"]


def test_a_query_the_checker_timed_out_on_shows_as_a_warning():
    key = ("f.test", 3, "select 1")
    before = {key: "agree", ("g.test", 1, "s"): "agree"}
    now = {key: duckdb_replay.TIMED_OUT, ("g.test", 1, "s"): "agree"}
    assert duckdb_replay.timed_out({}, before, now) == ["f.test:3: agree -> timed out"]


def test_the_shards_cover_the_files_once():
    files = [f"{i}.test" for i in range(10)]
    shards = [duckdb_replay.shard(files, f"{i}/3") for i in (1, 2, 3)]
    assert sorted(sum(shards, [])) == sorted(files)
    assert duckdb_replay.shard(files, None) == files

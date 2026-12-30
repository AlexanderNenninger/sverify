"""Routes and determinism in `Node.refresh` (#444, D10 and D13): a refresh
with `route` takes each node's proof to the engine by a route, or refuses
before anything runs; a stored node whose result is not determined up to
row order is refused, since its sink commits each epoch once."""

import warnings
from typing import Literal

import pytest
from deltalake import DeltaTable
from ibis import _

import sverify as sv
from _pipelines import doubled, make_orders, paid
from sverify.errors import RouteError, UnverifiedRunError
from sverify.io import DeltaSink


@sv.transform(requires={"orders": [_.amount >= 0, _.amount < 1_000]})
def any_amount(orders):
    """One amount per customer, whichever row `first` picks."""
    return orders.group_by("customer").aggregate(amount=orders.amount.first())


def test_refresh_reports_the_route(tmp_path) -> None:
    orders = make_orders(tmp_path / "orders", [(1, "ada", 5), (2, "bob", 7)])
    node = doubled(paid(orders))
    for engine in ("duckdb", "polars"):
        out = node.refresh(engine=engine, route="auto")
        r = out["doubled"].route
        assert r is not None and r.taken == "translated" and r.engine == engine
        assert f"route on {engine}: {r.cls}" in str(out)
    # "auto" is the default.
    plain = doubled(paid(orders)).refresh(engine="polars")
    assert plain["doubled"].route is not None and plain["doubled"].route.taken == "translated"


def test_a_refused_route_refreshes_nothing(tmp_path) -> None:
    orders = make_orders(tmp_path / "orders", [(1, "ada", 5)])
    node = doubled(paid(orders)).write(DeltaSink(str(tmp_path / "out")))
    with pytest.raises(
        RouteError,
        match=r"refused on duckdb: doubled \(stored as out\): not verified under "
        r'semantics="duckdb"',
    ):
        node.refresh(route="native")
    with pytest.raises(Exception):  # noqa: B017 - nothing was written
        DeltaTable(str(tmp_path / "out"))
    node.refresh(route="translated")
    assert DeltaTable(str(tmp_path / "out")).to_pyarrow_table().num_rows == 1


def test_a_stored_node_needs_a_determined_result(tmp_path) -> None:
    """D10: an idempotent sink's epoch must give the same rows on a rerun."""
    orders = make_orders(tmp_path / "orders", [(1, "ada", 5), (2, "ada", 7)])
    open_pick = any_amount(orders)
    report = any_amount.report
    assert report is not None and not report.deterministic
    # Reported, not refused, where nothing is stored.
    route = open_pick.refresh(route="auto")["any_amount"].route
    assert route is not None and not route.deterministic and route.warnings
    stored = any_amount(orders).write(DeltaSink(str(tmp_path / "picked")))
    for how in ("auto", "translated"):
        # #655: the fix sentence is kept on every route.
        with pytest.raises(RouteError, match="rerun must give the same.*declare `unique"):
            stored.refresh(route=how)


def test_a_refused_version_refreshes_with_unverified(tmp_path, monkeypatch) -> None:
    """A Polars minor outside the profile's range is refused, and
    `refresh(unverified=True)` runs the proved plan anyway, as `Report.run`
    does (D70, ruling 211 C1)."""
    from sverify import routes

    orders = make_orders(tmp_path / "orders", [(1, "ada", 5)])
    node = doubled(paid(orders))
    monkeypatch.setattr(routes, "installed_version", lambda e: "2.3.0" if e == "polars" else None)
    with pytest.raises(routes.EngineVersionError, match="polars 2.3.0 is outside the range"):
        node.refresh(engine="polars")
    with pytest.warns(routes.UnverifiedRunWarning, match="polars 2.3.0 is outside the range"):
        out = node.refresh(engine="polars", unverified=True)
    r = out["doubled"].route
    assert r is not None and r.taken == "unverified"


# Ruling 492 (#4878): a refresh checks every report of a stage, the reports of
# the contracted nodes fused into it included, so storing a node or not changes
# no refusal.


@sv.transform()
def plain(t):
    """A consumer with no contract, whose own report is proved."""
    return t.select(*t.columns)


@sv.transform(requires={"orders": [_.amount >= 0, _.amount < 1_000]})
def mean_amount(orders):
    return orders.group_by("customer").aggregate(mean=orders.amount.cast("float64").mean())


@pytest.mark.polars_uninspectable
def test_a_fused_report_is_taken_to_the_engine(tmp_path) -> None:
    """A5: a proved mean, refused on Polars for a sink that asks exact
    values, is refused too where a plain consumer reads it fused. Before,
    only the consumer's report was routed, and the run claimed "exact"."""
    orders = make_orders(tmp_path / "orders", [(1, "ada", 5), (2, "ada", 7)])
    exact = sv.equivalent()
    alone = mean_amount(orders).write(DeltaSink(str(tmp_path / "alone"), reproducible=exact))
    fused = plain(mean_amount(orders)).write(DeltaSink(str(tmp_path / "fused"), reproducible=exact))
    with pytest.raises(RouteError, match=r"mean_amount \(stored as alone\): a rerun must give"):
        alone.refresh(engine="polars")
    with pytest.raises(
        RouteError,
        match=r"mean_amount \(fused into plain \(stored as fused\)\): a rerun must give",
    ):
        fused.refresh(engine="polars")
    with pytest.raises(Exception):  # noqa: B017 - nothing was written
        DeltaTable(str(tmp_path / "fused"))


def _unproved(on_unproved: Literal["error", "warn"] = "error"):
    """The issue's `paid`: it states more than its filter gives."""

    @sv.transform(ensures=[_.amount > 20], on_unproved=on_unproved)
    def paid(orders):
        return orders.filter(orders.amount > 10)

    return paid


@sv.transform()
def later(paid):
    return paid.select(paid.id, paid.amount)


def _issue_pipeline(tmp_path, *, store: bool, on_unproved: Literal["error", "warn"] = "error"):
    from sverify._hooks import collecting

    orders = make_orders(tmp_path / "orders", [(1, "ada", 15), (2, "bob", 30)])
    with warnings.catch_warnings(), collecting():
        warnings.simplefilter("ignore")
        p = orders.pipe(_unproved(on_unproved))
    if store:
        p = p.write(DeltaSink(str(tmp_path / "paid")))
    return p.pipe(later).write(DeltaSink(str(tmp_path / "later")))


@pytest.mark.parametrize("store", [False, True])
def test_an_unproved_node_refuses_the_refresh_stored_or_fused(tmp_path, store) -> None:
    """#4878: `paid` does not prove its ensures; the refresh is refused
    whether `paid` is written or fused into `later`, and nothing is written."""
    node = _issue_pipeline(tmp_path, store=store)
    where = r"paid" if store else r"paid \(fused into later\)"
    with pytest.raises(UnverifiedRunError, match=where + r": not verified: ensures amount > 20"):
        node.refresh()
    with pytest.raises(Exception):  # noqa: B017 - nothing was written
        DeltaTable(str(tmp_path / "later"))


@pytest.mark.parametrize("store", [False, True])
def test_an_unproved_fused_node_runs_unverified_when_asked(tmp_path, store) -> None:
    """With `unverified=True`, or `on_unproved="warn"` on `paid`, the refresh
    runs, warns naming `paid`, and the stage that computes it runs by the
    route "unverified", whose reason names `paid`."""
    from sverify.routes import UnverifiedRunWarning

    for how in ("unverified", "warn"):
        path = tmp_path / how
        node = _issue_pipeline(path, store=store, on_unproved="warn" if how == "warn" else "error")
        with pytest.warns(UnverifiedRunWarning, match=r"refreshing paid .*unverified"):
            out = node.refresh(unverified=how == "unverified")
        stage = out["paid"] if store else out["later"]
        assert stage.route is not None and stage.route.taken == "unverified"
        assert "ensures amount > 20" in stage.route.why
        if not store:
            assert stage.route.why.startswith("paid (fused into later): not verified")
        assert DeltaTable(str(path / "later")).to_pyarrow_table().num_rows == 2


def test_an_unproved_link_is_refused_as_not_proved(tmp_path) -> None:
    """A precondition on a derived input that is not proved stays a refusal
    under `on_unproved="warn"`, now as not proved (ruling 492 A9)."""
    from sverify._hooks import collecting

    @sv.transform(requires={"paid": [_.amount > 20]}, on_unproved="warn")
    def needs(paid):
        return paid.select(paid.id)

    orders = make_orders(tmp_path / "orders", [(1, "ada", 15)])
    with warnings.catch_warnings(), collecting():
        warnings.simplefilter("ignore")
        node = orders.pipe(_unproved("warn")).pipe(needs)
    with (
        warnings.catch_warnings(),
        pytest.raises(UnverifiedRunError, match="conditions on derived inputs were not proved"),
    ):
        warnings.simplefilter("ignore")
        node.refresh()


# Ruling 492 amendment A: where a stage is stored, a report fused into it is
# reproduced exactly, as the stage's proof reads it as one fixed table (B3).


@sv.transform(requires={"orders": [_.amount >= 0, _.amount < 1_000]})
def total(orders):
    return orders.group_by("customer").aggregate(s=orders.amount.cast("float64").sum())


@sv.transform()
def scaled(t):
    return t.select(t.customer, s=t.s * 1e12)


@pytest.mark.polars_uninspectable
def test_a_fused_double_sum_into_a_stored_stage_is_refused(tmp_path) -> None:
    """B10: `total`'s sum varies between runs on Polars; fused into a stored
    `scaled`, which reads it as one fixed table, it is refused, naming
    `total` and the way out, `unverified=True` included. Stored, it runs."""
    orders = make_orders(tmp_path / "orders", [(1, "ada", 5), (2, "ada", 7)])
    fused = scaled(total(orders)).write(DeltaSink(str(tmp_path / "fused")))
    why = (
        r"total \(fused into scaled \(stored as fused\)\): a rerun must give the same total, "
        r"exactly.*write total to a sink of its own"
    )
    with pytest.raises(RouteError, match=why):
        fused.refresh(engine="polars")
    with pytest.raises(RouteError, match=why):
        fused.refresh(engine="polars", unverified=True)
    with pytest.raises(Exception):  # noqa: B017 - nothing was written
        DeltaTable(str(tmp_path / "fused"))
    stored = total(orders).write(DeltaSink(str(tmp_path / "total")))
    out = scaled(stored).write(DeltaSink(str(tmp_path / "scaled"))).refresh(engine="polars")
    assert out["scaled"].write is not None


@sv.transform()
def minus_one(t):
    return t.select(t.id, x=t.doubled - 1)


@pytest.mark.polars_uninspectable
def test_a_fused_observed_report_makes_the_stage_observed(tmp_path) -> None:
    """D8: a stage that stores nothing asks nothing of its fused reports'
    reruns (B4), and its class is the worst over its chain (amendment B):
    `total`'s sum is within its own plan's bound on Polars, so `scaled`
    records "observed", with no bound, and a warning naming `total`."""
    orders = make_orders(tmp_path / "orders", [(1, "ada", 5), (2, "ada", 7)])
    alone = scaled(total(orders).write(DeltaSink(str(tmp_path / "total"))))
    assert alone.refresh(engine="polars")["scaled"].route.cls == "exact"  # type: ignore[union-attr]
    r = scaled(total(orders)).refresh(engine="polars")["scaled"].route
    assert r is not None and r.taken == "translated" and r.cls == "observed", r
    assert r.lenses is not None and r.lenses.bound is None
    assert any(
        w.startswith("total (fused into scaled) is within its own plan's bound") for w in r.warnings
    ), r.warnings


def test_a_fused_transform_without_doubles_runs_fused(tmp_path) -> None:
    """B10: `paid` holds no double; fused into a stored `doubled`, it is
    reproduced exactly, and the stage's rerun evidence stands."""
    orders = make_orders(tmp_path / "orders", [(1, "ada", 5), (2, "bob", 7)])
    for engine in ("duckdb", "polars"):
        node = doubled(paid(orders)).write(DeltaSink(str(tmp_path / engine)))
        r = node.refresh(engine=engine)[engine].route
        assert r is not None and r.taken == "translated", r
        assert r.cls == "exact", r
        # A chain whose reports are all exact and proved stays so (D8).
        out = minus_one(doubled(orders)).refresh(engine=engine)["minus_one"].route
        assert out is not None and (out.cls, out.evidence) == ("exact", "proved"), out
        assert DeltaTable(str(tmp_path / engine)).to_pyarrow_table().num_rows == 2


@sv.transform(requires={"orders": [_.amount >= 0, _.amount < 1_000]})
def top(orders):
    return orders.group_by("customer").aggregate(m=orders.amount.max())


@sv.transform(requires={"orders": [_.amount >= 0, _.amount < 1_000]})
def top_double(orders):
    return orders.group_by("customer").aggregate(m=orders.amount.cast("float64").max())


@sv.transform(requires={"orders": [_.amount >= 0, _.amount < 1_000]})
def spread(orders):
    x = orders.amount.cast("float64")
    return orders.group_by("customer").aggregate(s=x.sum(), m=x.max())


@sv.transform()
def named(t):
    return t.select(t.customer, total=t.s, top=t.m)


@pytest.mark.polars_uninspectable
def test_a_fused_shimmed_step_passes_its_tolerance_on(tmp_path) -> None:
    """`spread` runs with a shim on Polars, for its `MAX`, and its sum is within a bound. The
    stage keeps both. With the `MAX` alone nothing is within a bound, and no warning says so."""
    orders = make_orders(tmp_path / "orders", [(1, "ada", 5), (2, "ada", 7)])
    r = named(spread(orders)).refresh(engine="polars")["named"].route
    assert r is not None and r.cls == "shim" and r.shims, r
    assert r.lenses is not None and r.lenses.floats != "exact" and r.lenses.bound is None, r
    note = "is within its own plan's bound"
    assert any(w.startswith("spread (fused into named)") and note in w for w in r.warnings), r
    alone = scaled_top(top_double(orders)).refresh(engine="polars")["scaled_top"].route
    assert alone is not None and alone.cls == "shim", alone
    assert not any(note in w for w in alone.warnings), alone


@sv.transform()
def scaled_top(t):
    return t.select(t.customer, m=t.m * 2.0)


def test_a_stages_evidence_is_its_chains_as_one_plan(tmp_path) -> None:
    """E7 (ruling 492 amendment C): the evidence is the checker's rule over
    the chain as one plan: "proved" where every report of the chain is, also
    where one reads no option (`paid`) or a row that rests on recorded facts
    (DuckDB's `max` over doubles)."""
    orders = make_orders(tmp_path / "orders", [(1, "ada", 5), (2, "bob", 7)])
    r = doubled(paid(orders)).refresh(engine="duckdb")["doubled"].route
    assert r is not None and (r.cls, r.evidence) == ("exact", "proved"), r
    r = plain(top_double(orders)).refresh(engine="duckdb")["plain"].route
    assert r is not None and r.evidence == "proved", r
    r = plain(top(orders)).refresh(engine="duckdb")["plain"].route
    assert r is not None and (r.cls, r.evidence) == ("exact", "proved"), r
    r = plain(paid(orders)).refresh(engine="duckdb")["plain"].route
    assert r is not None and r.evidence == "proved", r

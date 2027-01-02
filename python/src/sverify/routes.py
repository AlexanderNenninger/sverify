"""How a verified plan reaches an engine: determinism, choosing the route
and engine versions, as `docs/core-semantics.md` states them.

A plan runs on the engine `E` by one of three routes, tried in this order:

1. `"native"`: it was verified under `Profile.E` (`verify(semantics=E)`).
2. `"translated"`: it was verified under the portable semantics, and runs through
   the translation from the portable profile to `E` (`_engines.translations()`).
3. `"transfer"`: it was verified under another profile `P`, and at every
   option the plan reads, `E`'s choices are within `P`'s: the proof holds
   under `Profile.E` as it is. The checker decides it (`transferB`, proved
   sound by `Rel.transfer_of_transferB`) in its verdict on `E`.

Otherwise the plan is refused on `E`, with the reason. A function `E` does
not run (`sverify._support`) refuses the plan on every route.
`choose` picks the route; `sv.Report.run(con, engine, route="auto")` runs
by it, checks the preconditions on the data first (`Report.check_inputs`),
and records the route in `Report.routes`. An explicit route
(`route="transfer"`) is taken or refused, never replaced by another.

Each route carries the plan's class on `E`: `exact` (every result
`E`'s model gives is one the portable semantics allows), `observed` (equal to one up to an
observation, `Route.lenses`: rows as a multiset, a tolerance on
doubles, …), `shim` or `refused`, the worst over the options the proof
depends on. The checker gives it, with its evidence, in its verdict on `E`
(`"engines"`, `SubstraitLean/Realize.lean`), from the class, observation and
shim columns of `E`'s choices. An option `E` realizes only up to its
observation needs a postcondition whose observation it refines
(`sv.equivalent`), or the row's shim; otherwise the plan is refused
there (`realization`).

A routed run also reads the engine's settings (DuckDB's
`current_setting`, Polars's engine affinity) and compares them with those
the profile's facts were probed under (`check_settings`): a setting a
choice-table row the plan depends on reads refuses the run
(`EngineSettingsError`), unless the plan states the behaviour (a sort's
NULLS LAST); another warns (`EngineSettingsWarning`).

Each engine profile records the engine versions its facts were probed at
(the checker's `--options`, "profiles"), and one range around them (D70):
the minor releases that hold a probed version. A run on an unprobed version
in the range warns (`EngineVersionWarning`) and records the version on its
route (`Route.unprobed_version`); outside the range it is refused
(`EngineVersionError`) until the probes are re-run, unless the caller runs
it with `unverified=True`.

A plan whose result is not determined up to row order
(`Report.deterministic`) runs natively, with the engine's own order of the
ties: the portable semantics allows every order, and the proofs hold for each.
Where a rerun must give the same result (`choose(..., reproducible=...)`,
an incremental refresh or a sink's `reproducible=`), determinism is a
certificate (D24, D48): such a plan is refused, and the refusal names each
place where ties stay open. A plan that only picks a member of a class of
doubles is determined, and is refused only under an observation that reads
the members.
"""

from __future__ import annotations

import functools
import json
import math
import warnings
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from decimal import Decimal
from typing import TYPE_CHECKING, Any, Literal, NamedTuple

from sverify import _plan_read, _reply
from sverify._checker import checker_build, lean_table
from sverify._engines import translations
from sverify._lean_tables import checker_engines, semantics_engine
from sverify._meta import release as _release
from sverify._unsupported import SverifyError, SverifyWarning, UnsupportedError
from sverify.observation import Lenses, Within, rounded_up

if TYPE_CHECKING:
    from sverify.report import Report

RouteKind = Literal["native", "translated", "transfer"]
#: How an engine reads an input table (`Route.read_routes`): `"native"` with its
#: own reader where the table is (Parquet files, a table it holds),
#: `"arrow"` as an Arrow table sverify hands it, `"refused"` not at all.
ReadRoute = Literal["native", "arrow", "refused"]
#: A route taken, or `"unverified"`: a plan that is not proved, run with
#: `unverified=True`.
Taken = Literal["native", "translated", "transfer", "unverified"]
#: Which routes run the checker's plan to run (`Report._plan_to_run`, #1787,
#: ruling 129): the translated and transfer routes rest on the reference
#: report, whose rewrite the checker proved to refine the plan as written. A
#: native run rests on a check under the engine's profile, and an unverified
#: run runs what the user wrote: they run the plan as written.
RUNS_REWRITE: dict[str, bool] = {
    "translated": True,
    "transfer": True,
    "native": False,
    "unverified": False,
}


def runs_rewrite(kind: str | None) -> bool:
    """Does a run on the route `kind` take the checker's plan to run?"""
    return RUNS_REWRITE.get(kind or "", False)


Class = Literal["exact", "observed", "shim", "refused"]
Evidence = Literal["proved", "tested"]
#: The classes, best first (#568): a plan takes the worst of its options'.
CLASSES: tuple[Class, ...] = ("exact", "observed", "shim", "refused")


#: The routes, in the order `choose` tries them.
ROUTES: tuple[RouteKind, ...] = ("native", "translated", "transfer")


@dataclass(frozen=True)
class EngineProfile:
    """An engine's profile, as far as routes need it."""

    engine: str
    versions: tuple[str, ...]
    """The engine versions the profile's facts were probed at
    (`engines/<engine>/facts/`)."""
    version_range: tuple[str, str] | None = None
    """The versions the profile covers, where it states them itself
    (`sverify.engines.Profile.version_range`)."""


#: How a route line names a route without a class (#687).
_KIND_TEXT: Mapping[str, str] = {
    "translated": "verified under portable semantics",
    "native": "verified under the engine's own semantics",
    "transfer": "verified under another engine's semantics, which carries over",
    "unverified": "unverified",
}

#: How a route line names what an observation ignores (#687).
_IGNORES: Mapping[str, str] = {
    "zeros": "-0.0 as 0.0",
    "elements": "list elements in any order",
}


def observed_text(obs: Lenses) -> str:
    """What an observed route's results agree with the portable semantics up to, in
    words: "doubles within abs=2e-07, rows in any order"."""
    parts = []
    # Rows are compared as a multiset unless the plan sorts them, for every
    # class: a route line leaves them out.
    for name in [n for n in obs.ignored() if n != "rows"]:
        v = getattr(obs, name)
        if name == "floats":
            if isinstance(v, Within):
                bounds = ", ".join(
                    f"{k}={b if k == 'ulps' else f'{rounded_up(b, 2):g}'}"
                    for k in ("abs", "rel", "ulps")
                    if (b := getattr(v, k)) is not None
                )
                parts.append(f"doubles within {bounds}")
            else:
                parts.append("doubles within the plan's bound")
        else:
            parts.append(_IGNORES.get(name, f"{name} {v}"))
    return ", ".join(parts) or "equal"


class UnverifiedRunWarning(SverifyWarning):
    """A plan runs unverified, because the caller passed `unverified=True`
    for a plan that is not proved or an engine version outside its
    profile's range, or the transform says `on_unproved="warn"`: nothing
    the report says holds of its result."""


class EngineVersionWarning(SverifyWarning):
    """The engine's version is not one its profile's facts were probed at,
    but in the profile's range (D70): the run assumes it computes what the
    probed version does."""


class EngineVersionError(SverifyError, RuntimeError):
    """The engine's version is outside its profile's range, the minor
    releases its facts were probed at (D70): install a version in the range,
    re-run the probes (`engines/<engine>/facts/`) first, or run with
    `unverified=True`."""

    code = "engine_version"


class EngineSettingsWarning(SverifyWarning):
    """An engine setting differs from its profile's, where only behaviour
    sverify does not rely on changes."""


class EngineSettingsError(SverifyError, RuntimeError):
    """An engine setting a profile's choices depend on differs from the
    value its facts were probed under, and the plan relies on it: restore it
    (the message says how), or re-run the probes under it."""

    code = "engine_settings"


class RouteError(SverifyError, ValueError):
    """No route takes the plan to the engine; `route` says why.

    Attributes:
        route: The refused route; `route.why` says why.
    """

    code = "route_refused"

    def __init__(self, route: Route):
        super().__init__(f"refused on {route.engine}: {route.why}")
        self.route = route


@dataclass(frozen=True)
class Route:
    """How a plan reaches an engine (`choose`), or why it does not."""

    engine: str
    """The engine, by name."""
    taken: Taken | None
    """The route taken; `"unverified"` for a plan that is not proved, run
    with `unverified=True`; None when the plan is refused."""
    semantics: str
    """The profile the run is evaluated under: the engine's own for
    `"native"` and `"transfer"`, `"portable"` for
    `"translated"`; for a refusal, the profile the plan was verified under.
    A transfer's proof is under the profile it transfers from, the plan's
    own `semantics`."""
    why: str
    """Why this route, or why none, in words: `Postcondition.reason` is a code, `why` is words."""
    deterministic: bool = True
    """Whether the plan's result is determined up to row order
    (`Report.deterministic`)."""
    warnings: tuple[str, ...] = ()
    """What the run should know: a setting that differs, an open choice in
    the output."""
    failures: tuple[dict, ...] = field(default=(), compare=False)
    """For a failed transfer check: the options where the engine's choices
    are not within the profile's, as `{"group", "option", "from", "to",
    "facts"}`."""
    cls: Class | None = None
    """The plan's class on the engine ("Classes of an engine's functions" in
    `docs/core-semantics.md`): `"exact"`, `"observed"` (equal
    to a result the portable semantics allows up to `observation`), `"shim"`, or
    `"refused"` for a refusal; the worst over the options the proof depends
    on; `"exact"` where the tables give no class for those options. On a `"native"` or
    `"transfer"` route `"exact"` says that the proof covers every outcome of the engine;
    doubles an aggregate adds up are still only within the engine's bound. None only for a
    run with `unverified=True`, which no proof reaches."""
    evidence: Evidence | None = None
    """How well the engine's result is known to agree with the one the plan was
    verified on: `"proved"` where the agreement follows from what the engine's profile
    states, else `"tested"`, with the reason in `why`. The profile, which rests on
    recorded and measured facts, is taken as given, and sverify's own translation as
    correct (`docs/trusted-base.md`, "What a proved engine run covers"). It says
    nothing of the plan's guarantees: `Report.verdict` does. None where no class applies
    (a refusal, an unverified run), and for a `"native"` or `"transfer"` route, which
    records none; but a native route is `"tested"` where a function with a domain, such as
    `sqrt`, reads a double the engine rounds, and no theorem says that its argument stays
    inside."""
    shims: tuple[str, ...] = ()
    """The shims the translation writes for this plan, by option."""
    shim_texts: tuple[str, ...] = ()
    """What each of `shims` does, as the checker's verdict says it (the
    `ObsRow` of its option in Lean's engine tables)."""
    reproducible: Lenses | None = None
    """What a rerun had to reproduce, where the caller
    required one; the route was refused unless the engine's run-to-run
    variation refines it."""
    rerun_evidence: Evidence | None = None
    """`"proved"` where the tables state every option's run-to-run variation,
    on recorded facts or a theorem, `"tested"` where a bound the rerun must meet has no
    theorem; None without `reproducible`. An option without a statement
    refuses the route (`rerun_unknown`)."""
    read_routes: dict[str, tuple[ReadRoute, str]] = field(default_factory=dict)
    """How the engine reads each input table, by name: its `ReadRoute` and
    why, recorded by `Report.run` (F53, N11). A table read through Arrow
    says why it leaves the engine's own reader; a refused one, what refuses
    it."""
    fallbacks: tuple[str, ...] = ()
    """On Polars, the nodes of the plan's streaming plan that run on the
    in-memory engine (`sverify_polars.engine.fallback_nodes`), recorded by
    `Report.run`: the in-memory engine's facts hold for those."""
    lenses: Lenses | None = None
    """The observation up to which the engine's result equals one the
    portable semantics allows, the coarsest over the options the proof
    depends on (rows as a multiset, a tolerance on doubles from the plan's
    bound, …). Set for an `"observed"` route, and for a `"shim"` route where
    another option leaves such a difference; None where no option does."""
    bound_proved: bool | None = None
    """Whether the tolerance in `observation` rests on a bound Lean proves
    (`Report._epsilon`); False where it rests on a test; None without one."""
    suggested: dict[str, list[str]] = field(default_factory=dict, compare=False)
    """For a refusal, what to declare to make the plan verify, as condition
    labels per input table: an `sv.unique(...)` that determines a result
    with ties, an `sv.max_rows(n)` under which the plan's bound meets a
    tolerance."""
    engine_facts: tuple[str, ...] = ()
    """The engine facts behind the choices the class rests on
    (`engines/<engine>/facts/`)."""
    theorems: tuple[str, ...] = ()
    """The Lean theorems that prove those choices, where they are proved."""
    exact_run: tuple[str, ...] = ()
    """The theorems that cover this run end to end, for a plan on the engine's
    exact route (`with_exact_run`); also among `theorems`."""
    probed_version: str | None = None
    """The engine version the facts were probed at."""
    unprobed_version: str | None = None
    """The engine version the run is on where it is in the profile's range
    but not probed (D70): the proof stands, and the engine step assumes this
    version computes what the probed one does. None on a probed version."""
    issues: tuple[int, ...] = ()
    """The issues that track the choices a route is tested for."""
    theorem_facts: tuple[str, ...] = ()
    """The facts that say what the engine does, which a proof takes as given."""
    settings: tuple[tuple[str, Any], ...] = ()
    """The engine settings the route was checked under, by name, as read
    from the session the run uses (`check_settings`): the settings its
    profile's facts assume. Empty where the engine has none to read, and on
    Spark before sverify's own session starts, which is read back when it
    does (`sverify_spark.engine.check_pinned`)."""
    kept_checks: tuple[str, ...] = ()
    """The checks the run may stop on at a limit of the engine, where the
    portable semantics has a value, each by its kind, its operation and what it
    needs of the data ("overflow to infinity (avg): every partial sum of a group stays
    within the largest double"). The verdict stands (#5230, #6141, rulings 521
    T1 and 578)."""

    @property
    def refused(self) -> bool:
        """Whether no route takes the plan to the engine (`kind` is None)."""
        return self.taken is None

    def __str__(self) -> str:
        """The class first, then what it means for this plan and the
        evidence: "shim (integer division …); evidence tested". The
        long form is `reason`."""
        if self.taken is None:
            return f"refused: {self.why}"
        if self.taken == "unverified":
            return f"unverified: {self.why}"
        out = self.cls or _KIND_TEXT.get(self.taken, self.taken)
        if self.cls == "shim" and self.shim_texts:
            out += f" ({'; '.join(dict.fromkeys(self.shim_texts))})"
        if self.lenses is not None:
            seen = observed_text(self.lenses)
            if self.cls == "observed":
                out += f": {seen}"
            elif seen != "equal":
                out += f"; {seen}"
        if self.evidence:
            out += "; evidence " + evidence_text(self, self.engine)
        if self.exact_run:
            out += "; " + exact_run_text(self.engine, self.exact_run)
        if self.kept_checks:
            out += "; checks at run time: " + ", ".join(self.kept_checks)
        if self.cls and self.taken != "translated":
            # How the proof reaches the engine, where it is not the
            # translation from the reference.
            out += f"; {self.taken}: {self.why}"
        if not self.deterministic:
            out += "; the result is not determined up to row order"
        return out

    def read_lines(self) -> list[str]:
        """Each input table's read route, one line each: "t: native (…)"."""
        lines = []
        for table, (route, why) in self.read_routes.items():
            lines.append(f"{table}: {route} ({why})" if why else f"{table}: {route}")
        return lines


# -- engine versions (D14) ----------------------------------------------------


def installed_version(engine: str) -> str | None:
    """The version of `engine` this process runs, None if it has no profile
    or is not installed."""
    from sverify import _plugins as plugged

    return plugged._installed_version(engine)


def run_version(engine: Any) -> str | None:
    """The version of the engine a run on `engine` (a name or a caller's
    session) reaches, read on the connection the run uses
    (`Runner.run_version`), for `choose` to check before the run; None
    where the runner reads none that way. Writing SQL reads none: it opens
    no connection.

    Raises:
        EngineVersionError: No version can be known for an engine whose
            profile states the versions its facts were probed at: the runner
            reads none on the connection, the session has none and none is
            installed. D70's check would be skipped (#4992)."""
    from sverify import _plugins as plugged

    p = plugged.find(engine)
    if p is None or p.runner is None:
        return None
    rt = p.runner
    found = (
        None
        if rt.run_version is None
        else rt.run_version(None if isinstance(engine, str) else engine)
    )
    if found is not None:
        return found
    e = engine_name(engine)
    prof = profiles().get(e)
    if prof is not None and prof.versions and not (session_version(engine) or installed_version(e)):
        raise EngineVersionError(
            f"{e}'s version is unknown before the run, so it cannot be checked against "
            f'semantics="{e}", whose facts were probed at {", ".join(prof.versions)}: '
            f"its runner reads no version on the run's connection (`Runner.run_version`); "
            "upgrade the engine's package, or run with `unverified=True`"
        )
    return None


def session_version(engine: Any) -> str | None:
    """The engine version of a session of the caller's (a Spark session's
    `version`), None for an engine given by name: that one is installed
    (`installed_version`)."""
    from sverify import _plugins as plugged

    return plugged._session_version(engine)


def probed_version(engine: str) -> str | None:
    """The engine version `engine`'s facts were probed at (its profile's
    first), None for an engine without a profile."""
    prof = profiles().get(engine)
    return prof.versions[0] if prof is not None and prof.versions else None


def evidence_text(x: Route | Realized, engine: str) -> str:
    """The evidence of a route's class (or a realization's) in words: for a proof the
    theorems, and the facts that say what the engine does; for a test the engine version,
    the facts, the issues that track them, and why it is no proof. The numbers are of
    sverify's own tracker, so they are printed for its own engines only (ruling 586)."""
    from sverify._engines import _engine_extras

    if x.evidence == "proved":  # of the engine's agreement, never of the plan
        # An exact run's theorems have their own words (`exact_run_text`).
        names = [t for t in x.theorems if t not in getattr(x, "exact_run", ())]
        out = "proved" + (f" by {', '.join(names)}" if names else "")
        if x.theorem_facts:
            out += f" on {engine}'s model (facts {', '.join(x.theorem_facts)})"
    else:
        out = "tested"
        if x.probed_version:
            out += f" at {x.probed_version}"
        cited = [f"facts {', '.join(x.engine_facts)}"] if x.engine_facts else []
        if x.issues and engine in _engine_extras():
            cited += [f"#{i}" for i in x.issues]
        if cited:
            out += f" ({'; '.join(cited)})"
        if because := getattr(x, "tested_because", ()):
            out += f": {'; '.join(because)}"
    if unprobed := getattr(x, "unprobed_version", None):
        # D70: the engine step assumes this version computes what the probed one does.
        out += f"; this run is on {unprobed}, unprobed"
    return out


def _version_ranges(versions: Sequence[str]) -> list[tuple[str, str]]:
    """The ranges of engine versions a profile probed at `versions` covers
    (D70), one per minor release that holds a probed version: from its lowest
    probed patch up, as the bounds `(">=", "<")` of the engine package's
    dependency, `[("2.0.0", "2.1")]` for `("2.0.0",)`. A minor between two
    probed ones is in none (`_in_range`)."""
    floors: dict[tuple[int, int], tuple[int, int, int]] = {}
    for r in sorted(r for v in versions if (r := _release(v)) is not None):
        floors.setdefault(r[:2], r)
    return [(".".join(map(str, r)), f"{r[0]}.{r[1] + 1}") for r in floors.values()]


def _in_range(version: str, versions: Sequence[str], stated: tuple[str, str] | None = None) -> bool:
    """Whether `version` is in the range of a profile probed at `versions`:
    the range the profile states (`stated`), else `_version_ranges`, a minor
    release that holds a probed version, at or above that minor's lowest
    probed patch."""
    r = _release(version)
    if r is None:
        return False
    if stated is not None:
        lo, hi = map(_release, stated)
        return lo is not None and hi is not None and lo <= r < hi
    floors = [p for v in versions if (p := _release(v)) is not None and p[:2] == r[:2]]
    return bool(floors) and r >= min(floors)


def check_version(engine: str, version: str | None = None) -> str | None:
    """Check `engine`'s version (the installed one by default) against its
    profile's (D70).

    Returns:
        None on a version the facts were probed at, or for an engine without
        a profile. On an unprobed version in the profile's range (the one it
        states, else `_version_ranges`), what the run assumes, also issued as an
        `EngineVersionWarning`; `warnings.simplefilter("error",
        EngineVersionWarning)` makes it a refusal.

    Raises:
        EngineVersionError: The version is outside the range.
    """
    from sverify import _plugins

    prof = profiles().get(engine)
    if prof is None or not prof.versions:
        return None
    version = version or installed_version(engine)
    if version is None or version in prof.versions:
        return None
    probed = ", ".join(prof.versions)
    stated = prof.version_range
    ranges = [stated] if stated else _version_ranges(prof.versions) or [(prof.versions[0], "")]
    if not _in_range(version, prof.versions, stated):
        # Nobody installs the version of a service, whose profile states its range.
        fix = f"needs a version of {engine}" if stated else f"install a version of {engine}"
        if not stated and engine not in _plugins._engine_extras():
            # An engine from outside may run on another and report that one's version (ruling 683).
            fix = f"needs the version that {engine}'s runner reports to be"
        raise EngineVersionError(
            f'{engine} {version} is outside the range of semantics="{engine}", '
            f"whose facts were probed at {probed}: {fix} in "
            f"{' or '.join(f'>={floor},<{ceiling}' for floor, ceiling in ranges)}, "
            f"or run(..., unverified=True) to run it anyway; running {version} verified "
            f"needs its facts probed again ({_plugins.facts_of(engine)})"
        )
    # A stated range reaches past the last probed version: that one is the nearest known.
    known = (
        max(prof.versions, key=lambda v: _release(v) or (0, 0, 0)) if stated else prof.versions[0]
    )
    msg = (
        f'{engine} {version} is not a version the facts of semantics="{engine}" were '
        f"probed at ({probed}): the run assumes it computes what {known} does, "
        f"and an unproved run relies on {version}'s own errors"
    )
    warnings.warn(msg, EngineVersionWarning, stacklevel=3)
    return msg


def check_settings(
    engine: str,
    values: Mapping[str, Any] | None = None,
    depends: Sequence[Mapping[str, Any]] | None = None,
) -> list[str]:
    """Check the settings of `engine` the next run will see (or `values`)
    against those its profile's facts were probed under
    (`sverify._engine_settings`).

    Args:
        engine: The engine's name.
        values: The settings to check; the engine's current ones by default.
        depends: The options the plan depends on (`Report._depends`); None
            when unknown, which relies on every setting.

    Returns:
        A warning per setting that differs where the plan relies on nothing
        it changes, also issued as an `EngineSettingsWarning`. A setting the
        runner reported no value for counts as one that differs.

    Raises:
        EngineSettingsError: A setting differs that a choice-table row the
            plan depends on reads, or that every run needs; the message says
            how to restore it.
        PluginConflictError: The engine's runner reads no settings.
    """
    from sverify import _engine_settings as es

    found = es.differences(engine, values)
    deps = None if depends is None else [dict(d) for d in depends]
    refused = [(s, v) for s, v in found if s.action == "refuse" and es.relies(s, deps)]
    if refused:
        raise EngineSettingsError(
            "; ".join(
                f"{es.describe(engine, s, v)}, "
                + ("which this plan relies on" if s.options else "and sverify refuses every run")
                + f": {es.fix(engine, s, v)}"
                for s, v in refused
            )
        )
    notes = [
        es.describe(engine, s, v)
        + ("" if s.action == "warn" else "; this plan does not rely on it")
        for s, v in found
    ]
    for n in notes:
        warnings.warn(n, EngineSettingsWarning, stacklevel=3)
    return notes


# -- the choices tables -------------------------------------------------------


def _options_json() -> dict:
    from sverify.engine import options_table

    return options_table()


def _functions_json() -> list[dict]:
    return lean_table("functions")


def profiles() -> dict[str, EngineProfile]:
    """The engine profiles: the checker's (`--options`, "profiles"), whose
    versions are those its facts were probed at, over those of the installed
    profiles from outside sverify."""
    from sverify import _plugins as plugged

    out: dict[str, EngineProfile] = {}
    for e, p in plugged.plugins().items():
        if p.profile is not None and p.profile.versions:
            # A profile from outside; sverify's own are the checker's.
            out[e] = EngineProfile(e, p.profile.versions, p.profile.version_range)
    # `_checker._options` refused an engine profile without versions (#4993).
    for name, p in (_options_json().get("profiles") or {}).items():
        if p.get("engine"):
            # A package's own checker lists its profile too, and there the record states the
            # range; a manifest states its own (#6842).
            stated = tuple(p["version_range"]) if p.get("version_range") else None
            if stated is None and name in out:
                stated = out[name].version_range
            out[name] = EngineProfile(p["engine"], tuple(p["versions"]), stated)
    return out


def _failure_text(f: Mapping[str, Any], source: str, target: str) -> str:
    where = f"{f['group']}'s {f['option']}" if f.get("group") else f["option"]
    to = "any behaviour" if f["to"] is None else ", ".join(f["to"])
    facts = f" ({', '.join(f['facts'])})" if f.get("facts") else ""
    return f"{where}: {source} gives {', '.join(f['from'])}, {target} gives {to}{facts}"


def lean_transfer(source: str, target: str, depends: Sequence[Mapping[str, Any]]) -> dict | None:
    """The checker's own transfer check (`substrait-check --transfer`), which
    is authoritative: `{"ok": bool, "failures": [...]}`; None where the
    checker has none. A route reads the same check from the checker's
    verdict on the engine (`"transfer"`).

    Raises:
        CheckerVersionError: The answer is malformed (`_reply.transfer`).
    """
    from sverify.engine import checker_path

    request = json.dumps({"from": source, "to": target, "depends": list(depends)}, sort_keys=True)
    out = _transfer(str(checker_path()), request)
    return None if out is None else _reply.transfer(out)


def _transfer(checker: str, request: str) -> str | None:
    """The checker's answer to a transfer request, or None where the checker
    fails. Answers are kept per process (`_answer`); a failure is not, so a
    timeout does not stick."""
    import subprocess

    from sverify import _manifests
    from sverify._checker import run_checker

    if _manifests.installed():  # the process that loaded them has their tables
        code, out, _ = run_checker(("--transfer",), request)
        return out if code == 0 else None
    try:
        return _answer(checker, checker_build(), request)
    except (OSError, subprocess.SubprocessError):
        return None


@functools.lru_cache(maxsize=512)
def _answer(checker: str, build: Any, request: str) -> str:
    """The checker's answer: a function of the request and the checker's
    build alone, so each is asked once per process (an export asks it per
    `shims` mode, #862), and again of a checker rebuilt in place (#3640).
    Raises where the checker fails, which keeps it uncached."""
    import subprocess

    return subprocess.run(
        [checker, "--transfer"],
        input=request,
        capture_output=True,
        text=True,
        check=True,
        timeout=60,
    ).stdout


def row(profile: str, group: str | None, option: str) -> dict | None:
    """A profile's row of the choices table at (group, option), the
    group's row over the one for every group; None where it has neither."""
    rows = (_options_json().get("choices") or {}).get(profile) or []
    by_key = {(r.get("group"), r.get("option")): r for r in rows}
    return by_key.get((group, option)) or by_key.get((None, option))


def _where(group: str | None, option: str) -> str:
    return f"{group}'s {option}" if group else option


_KINDS = ("abs", "rel", "ulps")


class Printed(float):
    """A number as the checker printed it: the nearest double, and the text it came from
    (`json.loads(..., parse_float=Printed)`)."""

    text: str

    def __new__(cls, text: str) -> Printed:
        self = super().__new__(cls, text)
        self.text = text
        return self


def _up(value: float) -> float:
    """The least double at or above a printed bound. Each bound is an upper bound on an
    error, printed rounded up; its nearest double may lie below it, and a double `s` is
    at least the bound exactly when it is at least this one."""
    d = Decimal(getattr(value, "text", None) or repr(float(value)))
    f = float(d)
    return math.nextafter(f, math.inf) if Decimal(f) < d else f


def _bounds(eps: Mapping[str, Any]) -> dict[str, tuple[float, bool]]:
    """A column's `ε` as `{kind: (value, proved)}`, as the checker normalises
    it (`Realize.epsBounds`: `"epsilon_bounds"`, or an engine's
    `"epsilon"`, where `proved` is that engine's)."""
    return {k: (_up(b["value"]), bool(b["proved"])) for k, b in eps["bounds"].items()}


def _shown_bounds(bounds: Mapping[str, tuple[float, bool]]) -> str:
    """A column's `ε` in words, rounded up to six digits, with what is not proved
    marked."""
    return ", ".join(
        f"{k}={rounded_up(v, 6):g}" + ("" if ok else " (tested)") for k, (v, ok) in bounds.items()
    )


def _smallest(bounds: Mapping[str, tuple[float, bool]]) -> str:
    """The smallest round tolerance a column's `ε` meets, as code."""
    kind = "rel" if "rel" in bounds else next(iter(bounds))
    return f"sv.within({kind}={rounded_up(bounds[kind][0], 1):g})"


#: Why #568's threshold rule refuses a plan, as `realization` words it; ruling 275
#: extends it to a projection that rounds, casts or compares a double.
_THRESHOLD = (
    "a filter, grouping key or sort on a double, or a projection that rounds, casts or "
    "compares one, may keep other rows or give other values on {engine} than the "
    "portable semantics: its threshold lies within the doubles' bound of their range; "
    "for a constant threshold, state a precondition that keeps the values away from it; "
    "for a threshold computed from the data (a mean, a sum), compare exact columns: "
    "for a mean of integers, `x * COUNT(y) > SUM(y)`, another query: it compares the exact "
    "mean, not the rounded one, and its product must fit BIGINT: a bound on y and a row "
    "cap (`sv.max_rows`) prove it"
)


#: Why a route is tested (the checker's `"tested_because"`): a function with a domain reads a
#: double the engine rounds, kept inside by a step no theorem covers.
BY_RULE = "domain_by_rule"

#: The reasons for a tested route, in words.
_BECAUSE = {
    BY_RULE: (
        "a function with a domain reads a rounded double, and no theorem says that its "
        "argument stays inside"
    ),
    "robust_by_facts": "a guarantee reads a rounded double by a step without a theorem",
    "bound": "a column's error bound has no theorem",
    "row_without_facts": "a row of the engine's profile has no evidence that covers it",
    "no_profile": "sverify has no profile of the engine",
    "unvouched": (
        "nothing vouches for the proofs of the engine's manifest: the build that printed it "
        "didn't check them, or they rest on an axiom that sverify doesn't trust"
    ),
}


def _tested_because(v: Mapping[str, Any]) -> tuple[str, ...]:
    """Why a translated route by the checker's verdict `v` is tested, in words; the checker
    gives the codes (`"tested_because"`)."""
    codes = [*(v.get("tested_because") or ()), *(v.get("realized") or {}).get("tested_because", ())]
    unknown = ", ".join(_where(d["group"], d["option"]) for d in v.get("without_row", ()))
    words = {**_BECAUSE, "without_row": f"no recorded fact says what the engine does at {unknown}"}
    return tuple(dict.fromkeys(words[c] for c in codes))


#: The functions with a domain an engine's rounding may leave (`DoubleUse.partialIn` in
#: `SubstraitLean/Epsilon.lean`), by their Substrait names, as the message writes them.
_WITH_DOMAIN = {
    "sqrt": "sqrt",
    "ln": "ln",
    "log10": "log10",
    "log2": "log2",
    "logb": "log",
    "asin": "asin",
    "acos": "acos",
    "exp": "exp",
    "power": "pow",
}

#: The threshold rule's other causes (#5204): a function with a domain over an aggregate, and
#: arithmetic over one where the plan has nothing else the rule refuses.
_DOMAIN = (
    "{calls} of a value computed from a sum, mean or statistic of doubles may fail on {engine}: "
    "{engine} rounds such a value in its own way, which may take the argument out of the "
    "function's domain or the result past the largest double, although the exact value stays "
    "inside; state bounds in `requires` that keep the argument clear of the edge, or clamp it, "
    "as in `greatest(0.1 - m, 0)` under a sqrt"
)
#: What the refusal adds to `_DOMAIN`: the checker's code doesn't say which cause it was.
_OR_DECIDES = (
    ". If the plan also filters, groups, sorts, rounds, casts or compares by such a double, that "
    "may be the cause: do it on exact columns, such as a sum of decimals or integers"
)
_OVERFLOW = (
    "arithmetic on a sum, mean or statistic of doubles may overflow on {engine}: {engine} rounds "
    "such a value in its own way, which may take the result past the largest double, about "
    "1.8e308, although the exact result stays below; state tighter bounds on the columns in "
    "`requires`"
)
_DIVISOR = (
    "a division by a sum, mean or statistic of doubles, or by a value computed from one, may "
    "fail on {engine}: {engine} rounds such a value in its own way, which may take the divisor "
    "to 0 or the quotient past the largest double, about 1.8e308, although the exact divisor "
    "isn't 0 and the exact quotient stays below; state bounds in `requires` that keep the "
    "divisor away from 0 and the quotient below that"
)

#: What every other operation may raise under an engine's own verdict, by the checker's kind of
#: issue (`Issue.name`, ruling 527, R6).
_MAY_RAISE = {
    "cast out of range": "a cast",
    "overflow": "an operation or cast whose result may leave its type",
    "SUM overflow": "a sum that may leave its type",
}
_ROUNDED = (
    "{what} may fail on {engine}: it reads a value made from a sum, mean or statistic of doubles, "
    "which {engine} rounds in its own way, or a cast that {engine} rounds otherwise, although the "
    "exact value stays in range; clamp the double before it is cast or compared, as in "
    "`least(m, 100)`, or state bounds in `requires` that keep it clear of the edge, with a row "
    "cap (`sv.max_rows`) where a sum or mean reads a table of any size"
)


#: DD-3: `Epsilon.ownStatistics` lists such a variance under the engine's own semantics.
_ONE_NONFINITE = (
    "`var_pop` and `stddev_pop` of a single NaN or infinity are 0 on {engine}, where the "
    "portable semantics gives NaN: state in `requires` that the values are finite, or, for a "
    "variance of rounded values such as averages, verify under the portable semantics"
)

#: `Epsilon.ownCorrelations` lists every `corr` under the engine's own semantics (ruling 665).
_CORRELATION = (
    "{engine}'s own `corr` is NaN for one pair and for a side whose values are all equal, where "
    "the portable semantics gives NULL, and for a side whose values lie so close together that "
    "their squared differences are 0, where it gives a number: verify under the portable semantics"
)

#: `Epsilon.ownStatistics` lists a statistic that may read an infinity only the engine's own
#: arithmetic makes (ruling 665).
_OF_INFINITY = (
    "a variance or covariance reads a value made from a sum, mean or statistic of doubles, which "
    "may overflow to infinity on {engine}, although the exact value stays finite; its result is "
    "then NaN: state bounds in `requires` that keep each such sum or mean below about 1e38, with "
    "a row cap (`sv.max_rows`) where a sum reads a table of any size, or verify under the "
    "portable semantics"
)


def own_raise_text(engine: str, row: Mapping[str, Any]) -> str:
    """What `engine`'s own values may raise at one call, in the words of the refusal on the
    translated route: `row` is one of the checker's `meaning["raises"]` (ruling 527)."""
    if row["kind"] == "degenerate variance":
        return _ONE_NONFINITE.format(engine=engine)
    if row["kind"] == "degenerate correlation":
        return _CORRELATION.format(engine=engine)
    if row["kind"] == "statistic of an infinity":
        return _OF_INFINITY.format(engine=engine)
    if row["kind"] == "division by zero":
        return _DIVISOR.format(engine=engine)
    if row["kind"] == "overflow to infinity":
        return _OVERFLOW.format(engine=engine)
    calls = _WITH_DOMAIN.get(row.get("function") or "")
    if row["kind"] == "domain error" and calls:
        return _DOMAIN.format(engine=engine, calls=calls)
    return _ROUNDED.format(engine=engine, what=_MAY_RAISE.get(row["kind"], "an operation"))


def _over_aggregates(plan: Mapping[str, Any]) -> tuple[set[str], set[str]]:
    """The relations above an aggregate or a window function of `plan`, by kind, and what their
    expressions call: base names, with `cast` for a cast to another type than a double and
    `window` for a window function, which may rank by one."""
    fns = _plan_read.function_names(plan)
    kinds: set[str] = set()
    calls: set[str] = set()

    def walk(node: Mapping[str, Any]) -> bool:
        ((kind, rel),) = node.items()
        inputs = [rel[k] for k in ("input", "left", "right") if k in rel] + rel.get("inputs", [])
        above = any([walk(n) for n in inputs])
        own = {k: v for k, v in rel.items() if k not in ("input", "left", "right", "inputs")}
        found = _plan_read.objects(own)
        if above:
            kinds.add(kind)
            for o in found:
                if "scalarFunction" in o:
                    f = o["scalarFunction"].get("functionReference", 0)
                    calls.add(_plan_read.base_name(fns.get(f, "?")))
                elif "cast" in o and "fp64" not in o["cast"].get("type", {}):
                    calls.add("cast")
                elif "windowFunction" in o:
                    calls.add("window")
        return above or kind == "aggregate" or any("windowFunction" in o for o in found)

    for r in plan["relations"]:
        walk(r["root"]["input"])
    return kinds, calls


def _threshold(engine: str, report: Report) -> str:
    """Why the threshold rule refuses the plan on `engine`. The checker gives one code for all
    its causes, so what the plan calls over an aggregate picks the words."""
    if report.internal_plan is not None:
        kinds, calls = _over_aggregates(json.loads(report.internal_plan))
        if partial := [shown for name, shown in _WITH_DOMAIN.items() if name in calls]:
            return _DOMAIN.format(engine=engine, calls=" and ".join(partial)) + _OR_DECIDES
        if kinds == {"project"} and calls and calls <= {"add", "subtract", "multiply", "divide"}:
            return (_DIVISOR if "divide" in calls else _OVERFLOW).format(engine=engine)
    return _THRESHOLD.format(engine=engine)


#: Why a sort key that may hold a list is refused on an engine that orders a NULL in one
#: otherwise than the reference (`rel.sort`'s `list_null_order`).
_LIST_KEY = (
    "{engine} sorts a NULL inside a list or a struct below every value, where the portable "
    "semantics sorts it above: sort keys with lists or structs are not supported on {engine} "
    "(#3004, #3098)"
)

#: Why a `%` or `//` of doubles is refused on an engine that divides by a constant through
#: its reciprocal (ruling 441): the floor of that quotient may land one below the
#: reference's.
_SCALAR_DIVISOR = (
    "a % or // of doubles divides by a value {engine} may hold as one value (a literal, a "
    "table's column, a context value, or a value made from them), and {engine} divides by "
    "one value through its reciprocal, so the floor of the quotient may be one below the "
    "reference's (polars-scalar-divisor, polars-materialized-divisor). A grouping key "
    "divides exactly, and so does every divisor over a relation of at most one row. Run the "
    "plan on DuckDB or Spark, or with unverified=True"
)


def _cited(facts: Sequence[str] | None) -> str:
    return f" ({', '.join(facts)})" if facts else ""


def verdict(report: Report, engine: str) -> Mapping[str, Any] | None:
    """The checker's verdict on the report's plan on `engine` (`"engines"`,
    `SubstraitLean/Realize.lean`); None where it gives none. An engine
    without a profile in the checker has one too (`"profile": false`): the
    plan is tested there, where its doubles are not in
    play; a held double the plan computes, or rows that depend on one, are
    its problems (`no_profile_doubles`, #4171)."""
    return (report._engines or {}).get(engine)


def outdated(report: Report, engine: str) -> str | None:
    """Why the report's answers on `engine` no longer count (ruling 689), or None: they
    come from the manifest the report names by its seal, and another one is loaded now,
    or one where there was none, or none where there was one. The portable verdict and the
    other engines' answers stand."""
    from sverify import _checker, _plugins

    made: Mapping[str, Any] = (report._checker.get("manifests") or {}).get(engine) or {}
    if not made and engine not in _plugins.manifests():
        return None  # an engine the checker holds itself
    was = made.get("seal")
    now = _checker._loaded_manifests().get(engine, {}).get("seal")
    if was == now:
        return None
    then = f"the manifest of {engine} with seal {was}" if was else f"no manifest of {engine}"
    loaded = f"the one loaded now has seal {now}" if now else "none is loaded now"
    return f"the report was made with {then}, and {loaded}: run `sv.verify` on the plan again"


def epsilon_on(report: Report, engine: str) -> Mapping[str, Mapping[str, Any]]:
    """The bounds on the plan's doubles on `engine`: its own entry's, else the
    report's (`Report._epsilon`), which speak for sverify's own engines.

    Raises:
        UnsupportedError: The engine is loaded from a manifest and the report
            has no entry for it, so nothing bounds its doubles (ruling 547): the
            plan was verified before the engine was installed.
    """
    from sverify import _plugins as plugged

    own = (verdict(report, engine) or {}).get("epsilon")
    if own is None and report._epsilon and engine in plugged.manifests():
        raise UnsupportedError(
            f"the report bounds no doubles on {engine}, which was not installed when the plan "
            "was verified; run `sv.verify` on it again"
        )
    return own or report._epsilon or {}


def realization(engine: str, verdict: Mapping[str, Any] | None, report: Report) -> Realized:
    """How `engine` realizes the plan, from the checker's verdict (`verdict`,
    `SubstraitLean/Realize.lean`): its class over the options the proof
    depends on, the evidence, the shims and what refuses it, met against the
    observation the postcondition names (`"realized"`). Where the options'
    observation does not refine the postcondition's, the row's shim makes it
    canonical (class `shim`), or the plan is refused there; a row that bounds
    the doubles per plan (Polars's `sum_order`) is met against the plan's `ε`.
    The checker gives the problems as data, and this words them.

    Returns:
        The class, the evidence, the shims written, the problems that refuse
        the plan, and, for an observed plan, the observation and whether its
        tolerance is proved; with the theorems, facts, version and issues the
        evidence cites.
    """
    from sverify.observation import from_json

    if verdict is None:
        return Realized(
            "refused",
            None,
            (),
            [f"the checker gave no verdict on {engine} for this plan: verify it again"],
        )
    got = verdict.get("realized") or verdict
    worst: Class = got["class"]
    if worst not in CLASSES:
        raise ValueError(f"the checker gave an unknown class {worst!r} on {engine}")
    shims = [f"{_where(x['group'], x['option'])}: {x['shim']}" for x in got.get("shims", ())]
    texts = [x["text"] for x in got.get("shims", ())]
    problems = [_problem(engine, p, report) for p in got.get("problems", ())]
    seen = got.get("observation")
    return Realized(
        worst,
        "proved" if got.get("evidence") == "proved" else "tested",
        tuple(shims),
        problems,
        None if seen is None else from_json(seen),
        got.get("bound_proved"),
        tuple(verdict.get("facts", ())),
        tuple(verdict.get("theorems", ())),
        verdict.get("version") or probed_version(engine),
        tuple(verdict.get("issues", ())),
        tuple(verdict.get("proved_facts", ())),
        tuple(texts),
        _tested_because(verdict),
    )


def picks_read(engine: str, report: Report) -> str | None:
    """Why no route carries the plan to `engine` under any postcondition, or None: the plan reads
    the value a `first` or `last` picks in a way that may tell -0.0 from 0.0, and nothing says the
    engine gives a row's own value there (`"picks_read"`, `Realize.picksRead`)."""
    if not (verdict(report, engine) or {}).get("picks_read"):
        return None
    return (
        f"the plan reads a list, a struct or a FLOAT that first or last picks, and {engine} may "
        "give another zero or NaN there than the row's own: the filter, join, LIMIT or "
        "expression above may then decide otherwise; pick the value the plan reads, such as "
        "first(l[1]) for first(l)[1], or a DOUBLE, such as first(f::DOUBLE) for a FLOAT f, "
        "or read the pick only in the result"
    )


def open_members(engine: str, report: Report) -> str | None:
    """Why no route carries the plan to `engine` under a postcondition that reads the members
    of a class of doubles (`Lenses.reads_members`), or None: the engine leaves open which one
    it returns, as the rerun check finds too (`"open_members"`, `Realize.openMembers`)."""
    found = (verdict(report, engine) or {}).get("open_members") or ()
    if not found:
        return None
    options = [p for p in found if p["code"] != "class_picks"]
    silent = [_where(p.get("group"), p["option"]) for p in found if p["code"] == "rerun_unknown"]
    places = [t for t in report._tie_places if t.kind in ("class", "zero")]
    at = [_where(p.get("group"), p["option"]) for p in options]
    if not at:
        at = [f"the {t.op} at relation {t.relation}" for t in places] or ["a place of the plan"]
    way = 'state sv.equivalent(zeros="canon") in ensures, which reads them as one'
    # A key, a product, and a MIN or MAX beside a LIMIT stay open whatever stands above them.
    if all(p["tie_down"] for p in found):
        way += f", or fix the member in an outer query: {TIE_DOWN}, with c the column"
    if any(p.get("group") == "agg.first" for p in options):
        way += ", or pick a DOUBLE, such as first(f::DOUBLE ORDER BY i) for a FLOAT f"
    if silent:
        way += (
            f". Nothing says which one {engine} returns at {', '.join(silent)}: state it in the "
            "engine's entry (`RerunTable`)"
        )
    return (
        f"{engine} leaves open which zero or NaN it returns ({', '.join(at)}), and the "
        f"postcondition tells -0.0 from 0.0 ({seen_by(report)}); {way}"
    )


def _value_of(report: Report) -> str:
    """The value a stated tolerance is measured from: the one the report's semantics gives."""
    return "the portable profile's value" if report.semantics == "portable" else "the plan's value"


def _problem(engine: str, p: Mapping[str, Any], report: Report) -> str:
    """A problem of the checker's realization (`Realize.lean`) in words."""
    from sverify.observation import Within, from_json

    code = p.get("code")
    if code == "no_profile_doubles":
        lead = f"sverify has no profile of {engine}, so nothing bounds its doubles"
        if p.get("reason") == "held":
            label = report.ensures[p["condition"]].label
            return (
                f"{lead}: the postcondition {label} reads {p['column']}, which the plan "
                f"computes; write it as sv.approx({label}), or run on an engine with a profile"
            )
        if p.get("reason") == "stated":
            stated = seen_by(report)
            asks = stated.floats if isinstance(stated.floats, Within) else "exact doubles"
            return (
                f"{lead}: the postcondition asks {asks} of {p['column']}, which the plan "
                'computes; state sv.equivalent(floats="plan"), or run on an engine with a profile'
            )
        return (
            f"{lead}: the plan's rows depend on a double it computes (a filter, grouping key "
            "or sort on it, or a projection that rounds, casts or compares it); run it on an "
            "engine with a profile, such as engine='duckdb'"
        )
    if code == "option_refused":
        where, cited = _where(p.get("group"), p["option"]), _cited(p.get("facts"))
        if (p.get("group"), p["option"]) == ("rel.sort", "list_null_order"):
            return _LIST_KEY.format(engine=engine) + cited
        return f"{where} is refused on {engine}{cited}"
    if code == "option_unstated":
        where = _where(p.get("group"), p["option"])
        return f"{engine}'s profile doesn't state what {where} does, and the plan reads it"
    if code == "threshold":
        return _threshold(engine, report)
    if code == "scalar_divisor":
        return _SCALAR_DIVISOR.format(engine=engine)
    if code == "report_not_met":
        held = [report.ensures[i].label for i in p["conditions"]] + list(p["exprs"])
        return (
            f"the report speaks for sverify's own engines, and on {engine}'s doubles nothing shows "
            f"{', '.join(held)}; run it on another engine, or verify with semantics={engine!r}, "
            "where the report speaks for that engine too"
        )
    if code not in ("observation_missed", "unbounded", "held", "held_unbounded", "not_met"):
        return f"{code} on {engine}"
    where, cited, stated = _where(p["group"], p["option"]), _cited(p.get("facts")), seen_by(report)
    if code == "observation_missed":
        missed = ", ".join(p["components"])
        return (
            f"{where}: {engine} agrees with the portable semantics only up to "
            f"{from_json(p['observed'])}, "
            f"and the postcondition observes its {missed} ({stated}); state "
            f"{missed} in sv.equivalent(...) or shim it{cited}"
        )
    col = p["column"]
    if code == "unbounded":
        why = f" ({p['why']})" if p.get("why") else ""
        asks = stated.floats if isinstance(stated.floats, Within) else "exact doubles"
        kind = report.output.get(col)
        cap = (
            ""
            if getattr(kind, "is_nested", bool)()
            else "bound the column with sv.max_rows(n) in requires, "
        )
        text = (
            f"{col} has no bound on its distance to {_value_of(report)}{why}, and the "
            f'postcondition asks {asks}: state sv.equivalent(floats="plan"), {cap}'
            "or run with unverified=True"
        )
        return f"{where}: {text}{cited}"
    if code == "held_unbounded":
        label = report.ensures[p["condition"]].label
        why = f" ({p['why']})" if p.get("why") else ""
        text = (
            f"the postcondition {label} reads {col}, which has no bound on its distance to "
            f"the portable profile's value{why}: write it as sv.approx({label}), or bound the "
            "column with sv.max_rows(n) in requires and state "
            "sv.equivalent(floats=sv.within(...)) in ensures"
        )
        return f"{where}: {text}{cited}"
    bounds = {b["kind"]: (_up(b["value"]), bool(b["proved"])) for b in p["bounds"]}
    if code == "held":
        label = report.ensures[p["condition"]].label
        shown = _shown_bounds({k: (v, True) for k, (v, _) in bounds.items()})
        text = (
            f"the postcondition {label} reads {col}, which is within {shown} of the "
            f"portable profile's value: write it as sv.approx({label}), or state "
            f"sv.equivalent(floats={_smallest(bounds)}) in ensures"
        )
        return f"{where}: {text}{cited}"
    shown = _shown_bounds(bounds)
    want = str(stated.floats) if isinstance(stated.floats, Within) else "exact doubles"
    text = (
        f"{col} is within {shown} of {_value_of(report)}, and the postcondition "
        f"asks {want}: "
        f"state sv.equivalent(floats={_smallest(bounds)}) or looser in ensures, "
        'or sv.equivalent(floats="plan") for the plan\'s own bound'
    )
    return f"{where}: {text}{cited}"


class Realized(NamedTuple):
    """How an engine realizes a plan's options (`realization`)."""

    cls: Class
    evidence: Evidence | None
    shims: tuple[str, ...]
    problems: list[str]
    observation: Lenses | None = None
    bound_proved: bool | None = None
    engine_facts: tuple[str, ...] = ()
    """The facts behind the rows of the options the plan depends on."""
    theorems: tuple[str, ...] = ()
    """The theorems that prove those rows (`"theorem"` of a proved row)."""
    probed_version: str | None = None
    """The engine version the rows' facts were probed at (`"version"`)."""
    issues: tuple[int, ...] = ()
    """The issues that track the rows a proof doesn't take as given (`"issues"`)."""
    theorem_facts: tuple[str, ...] = ()
    """The facts of the rows a proof takes as given (`"proved_facts"`)."""
    shim_texts: tuple[str, ...] = ()
    """What each of `shims` does (`"text"`)."""
    tested_because: tuple[str, ...] = ()
    """Why a translated run is tested, in words (`_tested_because`)."""


def plan_bound(epsilon: Mapping[str, Mapping[str, Any]] | None) -> Within | None:
    """The plan's bound on its doubles as one tolerance: per kind every
    column has, the largest of the columns' `ε` (`Report._epsilon`). None
    where no double column has a bound above zero, or one has none."""
    if not epsilon or any(e["unbounded"] for e in epsilon.values()):
        return None
    found = [b for b in (_bounds(e) for e in epsilon.values()) if any(v for v, _ in b.values())]
    kinds = [k for k in _KINDS if found and all(k in b for b in found)]
    if not kinds:
        return None
    most = {k: max(b[k][0] for b in found) for k in kinds}
    return Within(
        most.get("abs"), most.get("rel"), None if "ulps" not in most else int(most["ulps"])
    )


def _judged(report: Report) -> tuple[str, ...]:
    """The engines whose doubles decide whether a stated `floats` is met: under an engine's own
    semantics that engine alone, else each one the checker's own tables profile, of which one
    is enough."""
    own = semantics_engine(report.semantics)
    return checker_engines() if own is None else (own,)


def floats_unmet_by(report: Report) -> str:
    """Who doesn't meet the stated `floats` of a report with `floats_unmet`, with its verb."""
    from sverify import _engines

    own = semantics_engine(report.semantics)
    return "no engine meets" if own is None else f"{_engines.title(own)} doesn't meet"


def floats_on(report: Report) -> dict[str, list[str]]:
    """For an observation that states its doubles (`floats="exact"` or a
    tolerance), per engine it is judged on (`_judged`), the problems that
    observation meets on the engine's doubles and the plan's bound
    (`epsilon`) does not: empty where the engine meets it (the checker's
    `"floats_added"`). Empty for a plan without doubles.

    An engine's own semantics is judged like the portable one, on that
    engine (#6654, ruling 667): its scalar operations are exact, and doubles
    an aggregate adds up are within the engine's bound, where it has one.

    The engines are the checker's, never the installed ones: a portable
    verdict is a function of the plan, its observation and the checker's
    answer, and installing an engine package changes where a plan runs, not
    whether it is verified (#3652, ruling 409). An out-of-tree engine's
    doubles are judged on its own route, or under its own semantics.

    Fails closed (#3099): an engine the request named that the checker's
    answer has no verdict for (a pass that failed leaves the section empty)
    has that as its problem, and with no engine judged at all the
    observation is unmet."""
    if not _states_floats(report):
        return {}
    judged = [e for e in _judged(report) if (verdict(report, e) or {}).get("profile") is not False]
    return {e: _floats_missed(report, e) for e in judged} or {
        "any engine": ["no engine has a table of choices for the plan's doubles"]
    }


def _states_floats(report: Report) -> bool:
    """Whether the report's observation states its doubles, and its output has one, also inside
    a list. The checker bounds no list as a whole, so one that isn't exact on the engine is a
    miss (`Epsilon.openNested`, #6668)."""
    from sverify._enums import holds

    return report.lenses.floats != "plan" and any(
        hasattr(t, "is_floating") and holds(t, lambda x: x.is_floating())
        for t in report.output.values()
    )


def _floats_missed(report: Report, engine: str) -> list[str]:
    """What the stated `floats` meets on `engine`'s doubles and the plan's bound does not, as the
    checker says; that it says nothing is a problem too."""
    v = verdict(report, engine)
    if v is None:
        return [f"the checker gave no verdict on {engine}"]
    if (added := v.get("floats_added")) is None:
        return [f"the checker gave no verdict on {engine}'s doubles"]
    return [_problem(engine, p, report) for p in added]


def evidence_on(report: Report) -> dict[str, Realized]:
    """Per engine the portable semantics translates to and has a choices table for,
    how it realizes a verified plan (`realization`), with the evidence a
    translated route would carry (`translated_evidence`): what a run
    rests on, known before it. Empty for a plan that is not verified, or
    verified under another profile."""
    if report.semantics != "portable" or not verified(report):
        return {}
    out: dict[str, Realized] = {}
    for e in translations():
        if (v := verdict(report, e)) is None or v.get("profile") is False:
            continue
        got = realization(e, v, report)
        out[e] = got._replace(evidence=translated_evidence(v, got))
    return out


def translated_evidence(v: Mapping[str, Any], got: Realized) -> Evidence | None:
    """The evidence of a translated route: `got`'s, and tested where the
    checker says a translated run rests on a test (`"tested_because"`)."""
    return "tested" if got.evidence == "proved" and v.get("tested_because") else got.evidence


def no_route(report: Report, engine: str) -> str | None:
    """Why no route reaches `engine` whatever the plan, for a report under the portable
    semantics; None where one may."""
    from sverify import _plugins as plugged

    if report.semantics != "portable" or engine in translations():
        return None
    out = f"no translation from portable semantics to {engine}"
    plugin = plugged.find(engine)
    if plugin is None or not plugged.unstated(plugin):
        return out
    return (
        f"{out}: its package names no manifest (`Profile.manifest`), so nothing says which "
        f"functions {engine} runs (docs/build-an-engine-plugin.md shows how to make one); "
        "run(..., unverified=True) runs it anyway"
    )


def _exact_runs(engine: str) -> tuple[str, str | None] | None:
    """The theorems that cover `engine`'s run on its exact route end to end, as its entry
    in the checker in use names them, a loaded manifest's included (#6849): the
    postconditions' and the reported keys', which may be missing (`EngineProfile.exactRuns`
    and `exactKeys`; ruling 478 amendment H, R2). None where no theorem covers it, or where
    a manifest's proofs count as tests."""
    got = (_options_json()["profiles"].get(engine) or {}).get("exact_runs")
    return (got["posts"], got["keys"]) if got else None


def exact_run_text(engine: str, theorems: Sequence[str]) -> str:
    """What an exact run's theorems mean, in words (ruling 478 F1, amendment H R2)."""
    return (
        f"exact run: covered end to end by {', '.join(theorems)}, on the reference's "
        f"verdict, for a plan whose result {engine}'s table cannot change; it trusts that {engine} "
        "runs the plan the checker writes, lowered (Engine.RunsWritten, docs/trusted-base.md)"
    )


def exact_route(report: Report, engine: str) -> bool:
    """Is the plan on `engine`'s exact route with every postcondition column
    carried? The checker decides it (`Request.exactRoute`, the hypothesis of
    the engine's exact-run theorems), asked once per report and engine; only
    an explicit `true` is a yes (ruling 478 amendment H, R5)."""
    if report._contract is None:
        return False
    contract = json.dumps(report._contract, sort_keys=True)
    got = _exact_request(contract, checker_build()).get(engine)
    if not isinstance(got, dict) or got.get("route") is not True:
        return False
    cols = got.get("columns")
    return isinstance(cols, list) and all(c is True for c in cols)


@functools.lru_cache(maxsize=64)
def _exact_request(contract: str, build: Any) -> Mapping[str, Any]:
    """The checker's `"exact_route"` answer for a report's contract, once per plan and
    checker build.
    The run goes on where the call fails: no answer is a no, with a warning."""
    from sverify.engine import run_checker

    request = {**json.loads(contract), "exact_route": True}
    try:
        code, stdout, stderr = run_checker(("--contract",), json.dumps(request))
        got = json.loads(stdout).get("exact_route") if code in (0, 4) else None
    except (OSError, ValueError) as err:
        stderr, got = str(err), None
    if not isinstance(got, dict):
        warnings.warn(
            "the theorem that covers an exact run could not be looked up, so the route names "
            f"none: {stderr.strip()[:200] or 'the checker gave no exact_route answer'}",
            SverifyWarning,
            stacklevel=2,
        )
        return {}
    return got


def with_exact_run(report: Report, route: Route, plan: str, *, checked: bool) -> Route:
    """`route` with the theorems that cover its run end to end, where they do
    (ruling 478 amendment H): a run by `"translated"` on an engine whose entry
    states `exact_runs`, of a proved plan (every postcondition proved, which
    the theorem's `Verified` needs: not one only checked on the output data,
    `on_unproved="check"`) on its exact route (`exact_route`), whose
    preconditions were checked on the data (`checked`), and where the plan
    that runs (`plan`) is the transformation the decision was made for, the
    plan as written. Nothing else about the route changes: its kind, the plan
    it runs, its class and its evidence word."""
    from sverify import _engine_settings
    from sverify.engine import written_plan

    e = route.engine
    theorems = _exact_runs(e)
    if route.taken != "translated" or theorems is None:
        return route
    if report.verdict == "unproved" or not all(report._holds(c) for c in report.ensures):
        return route
    # A shimmed or observed run is not the lowered plan the theorem trusts; where the
    # checker's verdict on the engine and its exact route disagree, the route names
    # nothing until the theory advisor rules (ruling 478 amendment G).
    if route.cls != "exact":
        return route
    # A theorem is about the engine under its profile's settings: where the session differs
    # from them, also in a setting the plan does not rely on, it names nothing (#5021).
    if _engine_settings.differences(e, dict(route.settings)):
        return route
    # Asked whenever the run is on such an engine, once per report (R5).
    if not exact_route(report, e) or not checked or report.internal_plan is None:
        return route
    if json.loads(plan) != json.loads(written_plan(report.internal_plan)):
        return route
    post, keys = theorems
    names: tuple[str, ...] = (post,)
    if (report._contract or {}).get("ensures_keys"):
        if keys is None:
            return route
        names = (post, keys)
    return replace(route, theorems=(*route.theorems, *names), exact_run=names)


def seen_by(report: Report) -> Lenses:
    """What a run checks the engine's result against: the report's
    observation (`ensures`'s, or else rows and list elements as multisets,
    one zero and one NaN, doubles within the plan's bound and other values
    exact, `PLAN_BOUND`), without the
    bound the report prints. Under the plan's bound (`floats="plan"`), the
    checker holds the double columns a postcondition reads to their exact
    value (`"held"`): a condition proved of the portable profile's value need not
    hold of a value near it."""
    return replace(report.lenses, bound=None)


# -- choosing the route (D13) -------------------------------------------------


class CapFix(NamedTuple):
    """The row cap `max_rows_fix` estimates for one input table."""

    table: str
    n: int
    """The cap; below 1 where no cap of one row or more meets the tolerance."""

    @property
    def suggested(self) -> dict[str, list[str]]:
        """`Route.suggested`'s entry: `max_rows(n)` on the table, or nothing
        where no cap meets the tolerance, since `max_rows(0)` is a condition
        of its own (#4951)."""
        return {self.table: [f"max_rows({self.n})"]} if self.n >= 1 else {}

    @property
    def text(self) -> str:
        """The sentence a refusal adds for the cap."""
        if self.n < 1:
            return f"; no row cap on {self.table} makes the plan's bound meet the tolerance"
        cap = f"sv.max_rows({self.n:_})"
        return f"; or declare {cap} on {self.table}, under which the bound meets it"


def max_rows_fix(
    report: Report, engine: str, required: Lenses | None, between_runs: bool = False
) -> CapFix | None:
    """The `sv.max_rows(N)` under which the plan's bound on its doubles
    (`epsilon_on`) meets the tolerance `required` states, by the input
    table that has a row cap now: the bound grows linearly with the rows,
    so `N` is the cap scaled by the tightest ratio of tolerance to bound.
    None where there is no stated tolerance, no single capped input, or
    the bound already meets it; `N` below 1 where no cap does. With
    `between_runs`, for a rerun, the absolute bound counts twice: two runs
    are within twice each run's distance to the portable profile's value
    (`Realize.rerunBound`)."""
    from sverify.conditions import MaxRows

    if required is None or not isinstance(required.floats, Within):
        return None
    caps = {t: c.n for t, cs in report._conditions.items() for c in cs if isinstance(c, MaxRows)}
    if len(caps) != 1:
        return None
    ((table, n0),) = caps.items()
    ratio = None
    for eps in epsilon_on(report, engine).values():
        bounds = _bounds(eps)
        met = False
        best = 0.0
        for k, (v, _p) in bounds.items():
            v = 2 * v if between_runs and k == "abs" else v
            tol = getattr(required.floats, k)
            if tol is None or not v:
                continue
            if v <= tol:
                met = True
            best = max(best, tol / v)
        if met or not bounds or not any(v for v, _ in bounds.values()):
            continue
        ratio = best if ratio is None else min(ratio, best)
    return None if ratio is None else CapFix(table, int(n0 * ratio))


def _joined(*found: Mapping[str, list[str]]) -> dict[str, list[str]]:
    """Several fixes' suggestions by table, each table's in order: a table
    two of them name keeps both lists."""
    out: dict[str, list[str]] = {}
    for f in found:
        for t, labs in f.items():
            out.setdefault(t, []).extend(labs)
    return out


def ties_fix(report: Report) -> str:
    """How to make the report's result determined up to row order: an
    `ORDER BY` for a `LIMIT` without one, the `sv.unique(...)` it needs
    (`Report.ties`), or `TIES`."""
    unordered = any(p.op == "fetch" and "no ORDER BY" in p.what for p in report._class_places)
    if unordered and not report.ties and all(p.op == "fetch" for p in report._class_places):
        return UNORDERED_FETCH
    fix = _unique_fix(report)
    return f"{UNORDERED_FETCH}; {fix}" if unordered else fix


def _unique_fix(report: Report) -> str:
    """The `sv.unique(...)` the report's ties need (`Report.ties`), or `TIES`."""
    if not report.ties:
        return TIES

    def code(lab: str) -> str:
        cols = lab.removeprefix("unique(").removesuffix(")").split(", ")
        return f"sv.unique({', '.join(repr(c) for c in cols)})"

    parts = [f"{', '.join(map(code, labs))} on {t}" for t, labs in report.ties.items()]
    return "declare " + " and ".join(parts) + " in requires, so no rows tie in the ORDER BY"


#: How to fix the rows a LIMIT without an ORDER BY takes (#928): the
#: reference allows any of them, so a rerun may take others.
UNORDERED_FETCH = (
    "order the rows before the LIMIT, with order_by(...) on columns that sv.unique(...) "
    "makes a key, so a rerun takes the same rows"
)

#: The two ways out of a class pick under an observation that reads the
#: members (D48).
CLASS_PICKS = (
    "pass lenses that read one zero and one NaN, such as the default "
    "sv.equivalent(floats='plan') or sv.equivalent(zeros='canon'), or change the plan so "
    "it picks no double"
)

#: The projection that gives a column one zero and one NaN (`ContractCheck.tieDownSql`).
TIE_DOWN = "CASE WHEN c = 0.0 THEN 0.0 WHEN isnan(c) THEN CAST('NaN' AS DOUBLE) ELSE c END"

#: How to make a result determined up to row order.
TIES = (
    "declare `unique(...)` on the partition (or grouping) and order columns of the input, "
    "or give first(), last() and windows a total order"
)


def engine_name(engine: Any) -> str:
    """An engine's name: a string as given, lower case; a session, the
    engine's that recognises it (`Runner.session`: a Spark session).

    Raises:
        ValueError: No installed engine recognises the session.
    """
    if isinstance(engine, str):
        return engine.lower()
    from sverify import _plugins as plugged

    if (p := plugged.find(engine)) is None:
        raise ValueError(f"no installed engine takes {type(engine).__name__} as a session")
    return p.engine


def reproducibility(report: Report, engine: str, required: Lenses) -> tuple[list[str], Evidence]:
    """Whether a rerun of the plan on `engine` reproduces its result up to
    `required` (what a rerun must reproduce), as the checker decides it
    (`Realize.rerunCheck`, ruling 281): the result must be determined up to
    row order and the member of each class of doubles (D48); a place that
    picks a member of a class (`-0.0` or `0.0`, a NaN) fails lenses that read
    the members (`Lenses.reads_members`); and on each option the plan depends
    on, the engine's run-to-run variation must refine `required`, its
    doubles within the plan's `ε` where they vary per plan. The evidence is
    "proved" only where every option's variation is.

    The report keeps the checker's answer for the sinks' default
    (`PLAN_BOUND`). Other lenses ask the checker again with the report's
    contract (`_rerun`), once per plan and lenses in a process.

    Returns:
        The problems (empty: reproduced), and the evidence.
    """
    got = _rerun(report, engine, required)
    if isinstance(got, str):
        return [got], "tested"
    problems = [_rerun_problem(engine, p, report, required) for p in got.get("problems", ())]
    return problems, "proved" if got.get("evidence") == "proved" else "tested"


def _rerun(report: Report, engine: str, required: Lenses) -> Mapping[str, Any] | str:
    """The checker's rerun answer on `engine` for `required`: the report's
    own for the default lenses, else that of a request with `"rerun_lenses"`;
    or why there is none."""
    from sverify.observation import PLAN_BOUND

    if replace(required, bound=None) == PLAN_BOUND:
        got = (verdict(report, engine) or {}).get("rerun")
    elif report._contract is None:
        return "the report keeps no contract to check a rerun against: verify the plan again"
    else:
        out = _rerun_request(
            json.dumps(report._contract, sort_keys=True),
            json.dumps(required._checker_json(), sort_keys=True),
            checker_build(),
        )
        got = ((out.get("engines") or {}).get(engine) or {}).get("rerun")
    if got is None:
        return f"the checker gave no rerun answer on {engine} for this plan: verify it again"
    return got


@functools.lru_cache(maxsize=64)
def _rerun_request(contract: str, lenses: str, build: Any) -> Mapping[str, Any]:
    """The checker's response to a report's contract with `lenses` as what a
    rerun must reproduce (`"rerun_lenses"`), once per plan, lenses and checker
    build."""
    from sverify.engine import checker_failed, run_checker

    request = {**json.loads(contract), "rerun_lenses": json.loads(lenses)}
    code, stdout, stderr = run_checker(("--contract",), json.dumps(request))
    if code not in (0, 4):
        raise checker_failed("--contract", stderr)
    return _reply.contract(request, json.loads(stdout, parse_float=Printed))


def _rerun_problem(engine: str, p: Mapping[str, Any], report: Report, required: Lenses) -> str:
    """A problem of the checker's rerun check (`Realize.rerunCheck`) in words."""
    from sverify.observation import from_json

    code = p.get("code")
    if code == "not_determined":
        return (
            "the result is not determined up to row order: the plan leaves open "
            + ("; ".join(map(str, report._class_places)) or "a place the report does not name")
            + ", so no rerun is sure to reproduce it"
        )
    if code == "class_picks":
        picks = [t for t in report._tie_places if t.kind in ("class", "zero")]
        return (
            f"{required} reads the members of a class of doubles, and the plan picks one at "
            + ("; ".join(map(str, picks)) or "a place the report does not name")
            + f", which the portable semantics leaves open: {CLASS_PICKS}"
        )
    if code == "threshold":
        return (
            f"the plan decides rows, their order or a rounding on a double that {engine} "
            "computes within a bound, so a rerun may keep, order or number other rows; "
            "decide on exact columns, such as a sum of decimals or integers"
        )
    if code == "rerun_unknown" and p.get("profile") is False:
        return (
            f"sverify has no profile of {engine}, so nothing states what two runs on it give; "
            "run on an engine with a profile"
        )
    where = _where(p.get("group"), p["option"])
    if code == "rerun_missed":
        return (
            f"{where}: two runs on {engine} agree only up to {from_json(p['observed'])}, and a "
            f"rerun must reproduce its {', '.join(p['components'])} ({required})"
        )
    if code == "rerun_open":
        return (
            f"{where}: a rerun on {engine} may give another kind of value (NULL or NaN against "
            f"a number), which no lens absorbs{_cited(p.get('facts'))}; rule the case out with "
            "a precondition, or run on another engine"
        )
    if code == "rerun_unknown":
        return (
            f"{where}: {engine}'s engine table says nothing about what two runs give there, so "
            "no lens is sure to be met; run on another engine, or add the statement to the "
            "engine's entry (`RerunTable`)"
        )
    want = str(required.floats) if isinstance(required.floats, Within) else "exact doubles"
    if code == "unbounded":
        why = f" ({p['why']})" if p.get("why") else ""
        need = (
            f"exact doubles on a rerun need doubles that are exact on {engine}"
            if want == "exact doubles"
            else f"{want} needs a bound on the column"
        )
        return (
            f"{where}: {p['column']} has no bound on its distance to the portable profile's "
            f"value{why}, and "
            f"a rerun must reproduce {want}: {need}; pass "
            'reproducible=sv.equivalent(floats="plan") (the sinks\' default), or bound the '
            "column with sv.max_rows(n) in requires and state a tolerance, "
            "reproducible=sv.equivalent(floats=sv.within(...))"
        )
    if code == "not_met":
        bounds = {b["kind"]: (_up(b["value"]), bool(b["proved"])) for b in p["bounds"]}
        shown = _shown_bounds(bounds)
        return (
            f"{where}: two runs on {engine} are within {shown} of each other on "
            f"{p['column']}, and a rerun must reproduce {want}: pass "
            f"reproducible=sv.equivalent(floats={_smallest(bounds)}) or looser, or "
            "sv.equivalent(floats=\"plan\") (the sinks' default) for the plan's own bound"
        )
    return f"{where}: {code} on {engine}"


def verified(report: Report) -> bool:
    """Whether a run may take the plan: it is proved (`Report.verdict`), or
    its only unproved postconditions are checked on the output data
    (`on_unproved="check"`)."""
    return report._verified


def decides_on_rounded(report: Report, engine: str) -> bool:
    """Whether the checker refuses the plan on `engine` by the threshold rule
    (#568): a filter, key, sort, join or rounding reads a double that the
    engine rounds, so it may keep other rows. True too where the checker gives
    no answer for `engine`."""
    of = (report._engines or {}).get(engine)
    if of is None:
        return True
    return any(p.get("code") in ("threshold", "scalar_divisor") for p in of.get("problems") or ())


def not_verified(report: Report) -> str:
    """Why a plan is not verified, in the user's terms: each runtime error
    that may happen and each postcondition that is not proved, with where
    the report keeps them, and how to run it anyway."""
    from sverify._user_text import plain

    parts = [f"may fail: {i}" for i in report.errors]
    see = ["report.errors"] if report.errors else []
    for c in report._unmet_ensures():
        # The checker's own fact picks the words; both are in `report.unproved`.
        if not c.proved:
            parts.append(f"ensures {plain(c.label)} is not proved: {c.why}")
        else:
            from sverify import observation as _observation

            parts.append(f"ensures {plain(c.label)} {_observation.why(c.ignores)}")
        if "report.unproved" not in see:
            see.append("report.unproved")
    parts += [f"needs {n}" for n in report._needs_lines()]
    if report.floats_unmet:
        first = next(ps[0] for ps in report._floats_on.values() if ps)
        want = "exact doubles" if report.lenses.floats == "exact" else "tolerance on doubles"
        parts.append(f"{floats_unmet_by(report)} the lenses' {want}: {first}")
        see.append("report.details()")
    if report.needs:
        see.append("report.needs")
    if report._transfer:
        parts.append(report._transfer_text)
        if "report.details()" not in see:
            see.append("report.details()")
    where = f" (see {', '.join(see)})" if see else ""
    return (
        "not verified: "
        + "; ".join(parts or ["the report is not proved"])
        + where
        + "; run(..., unverified=True) runs it anyway"
    )


def refuse_unreproducible(
    report: Report,
    engine: str,
    needed: Lenses | None,
    where: str = "",
    *,
    checks_margins: bool,
) -> Evidence | None:
    """Raise `RouteError` where a rerun of the plan on `engine` need not
    reproduce what `needed` asks: an unverified run keeps the ask (#4502
    Z16), and a stored node meets a refresh's beside its sink's (ruling
    499). A run without a proof makes no margin check (`checks_margins`
    False), so a plan that has one is refused too. Else the rerun evidence,
    None where nothing is asked."""
    if needed is None:
        return None
    problems, evidence = reproducibility(report, engine, needed)
    if not checks_margins and report._margins_on(engine):
        problems.append(
            "a filter compares a double sum or mean with a threshold, and an unverified run "
            "does not check that every group is away from it, so a rerun may keep other groups"
        )
    if problems:
        hint = "" if report.deterministic else f"; {ties_fix(report)}"
        why = f"{where}a rerun must give the same result: " + "; ".join(problems) + hint
        raise RouteError(
            Route(
                engine,
                None,
                report.semantics,
                why,
                report._engine_deterministic,
                cls="refused",
                reproducible=needed,
            )
        )
    return evidence


def unverified(report: Report, engine: Any, reason: str | None = None) -> Route:
    """The route of a plan run with `unverified=True`: no proof reaches the
    engine, and the reason says what was not proved, or (`reason`) why the
    engine's version was refused (D70)."""
    e = engine_name(engine)
    if reason is None:
        why = not_verified(report) if not verified(report) else no_route(report, e) or ""
        reason = why.removesuffix("; run(..., unverified=True) runs it anyway")
    return Route(e, "unverified", report.semantics, reason, report._engine_deterministic)


def _cited_profile(kind: RouteKind, engine: str, source: str) -> str:
    """The profile whose verdict a run on `engine` by route `kind` cites: the
    one the route realizes (ruling 375 S3), as the checker labels it
    (`Report._profile`). `translated` realizes the portable semantics, with the
    engine's realization; `native` the engine's own profile; `transfer` its
    source's, `source`."""
    if kind == "translated":
        return "reference"
    if kind == "native":
        return engine
    return "reference" if source == "portable" else source


def written_by(report: Report, target: Any, *, rewrite: bool) -> str | None:
    """Why `target` (a `Dialect` or an `EnginePlugin`) can't write or run
    `report`'s plan, or None (`sverify.engine.writer_refusal`, #4359). The
    plan is the one a run takes: with `rewrite`, the checker's plan to run,
    and where `target` refuses that, or without it, the plan as written
    (`Report._plan_to_run`, `Report._with_plan`)."""
    from sverify.engine import writer_refusal, written_plan

    if not report.internal_plan:
        return None
    if (
        rewrite
        and report._run_plan is not None
        and writer_refusal(json.dumps(report._run_plan), target) is None
    ):
        return None
    try:
        return writer_refusal(written_plan(report.internal_plan), target)
    except ValueError as e:
        return str(e)


def choose(
    report: Report,
    engine: Any,
    route: RouteKind | Literal["auto"] = "auto",
    *,
    version: str | None = None,
    reproducible: Lenses | None = None,
) -> Route:
    """The route by which the plan `report` checked reaches `engine`.

    Args:
        report: A report of `sv.verify` (or a transform's `report`).
        engine: The engine's name, or a Spark session.
        route: `"auto"` (the default) tries `"native"`, `"translated"`
            and `"transfer"` in turn; a route by name is taken or
            refused.
        reproducible: What a rerun must reproduce, as an
            idempotent sink needs: the engine's run-to-run variation must
            refine it (`reproducibility`), or the route is refused. None
            (the default) reports determinism and checks nothing.
        version: The engine's version; the installed one by default.

    Returns:
        The `Route`, with the plan's class on the engine; refused
        (`Route.refused`) with the reason when no route applies.

    Raises:
        EngineVersionError: The engine's version is outside its profile's
            range (D70).
        EngineSettingsError: A setting the engine's profile depends on
            differs from its facts' (`check_settings`).
        EngineMissingError: `engine`'s package is not installed.
        ValueError: `route` is unknown.
    """
    from sverify import _support

    if route != "auto" and route not in ROUTES:
        raise ValueError(f"route must be 'auto' or one of {', '.join(ROUTES)}, not {route!r}")
    from sverify import _plugins

    e = engine_name(engine)
    _plugins.need(e)
    notes: list[str] = []
    version = version or session_version(engine) or installed_version(e)
    unprobed = version if check_version(e, version) else None
    plan = json.loads(report.internal_plan) if report.internal_plan else {}
    depends = report._depends
    from sverify import _engine_settings

    # Read once, on a caller's session (Spark's) or the one the run uses, and
    # recorded on the route (#1130). An engine named without a version has no session to
    # read: it isn't installed, or nothing has connected to it. A run connects and has the
    # version before it asks (`run_version`).
    p = _plugins.find(e)
    values: dict[str, Any] = {}
    session = None if isinstance(engine, str) else engine
    connected = session is not None or version is not None or probed_version(e) is None
    if p is not None and p.runner and connected:
        values = _engine_settings.current(e, session)
        notes += check_settings(e, values, depends=depends)
    read = tuple(sorted(values.items()))
    source = report.semantics
    # The reference's determinism stands for the engine's own profile only
    # where that profile leaves no option open (ruling 375 S5).
    det = report._engine_deterministic

    def refuse(reason: str, failures: Sequence[dict] = ()) -> Route:
        return Route(
            e,
            None,
            source,
            reason,
            det,
            tuple(notes),
            tuple(failures),
            "refused",
            unprobed_version=unprobed,
            settings=read,
        )

    if not verified(report):
        if report.floats_unmet:
            cap = max_rows_fix(report, e, report.lenses)
            return replace(
                refuse(not_verified(report) + (cap.text if cap else "")),
                suggested=cap.suggested if cap else {},
            )
        return refuse(not_verified(report))
    if (changed := outdated(report, e)) is not None:
        return refuse(changed)
    rerun_evidence: Evidence | None = None
    if reproducible is not None:
        problems, rerun_evidence = reproducibility(report, e, reproducible)
        if problems:
            ties = "" if det else f"; {ties_fix(report)}"
            cap = max_rows_fix(report, e, reproducible, between_runs=True)
            return replace(
                refuse(
                    "a rerun must give the same result: "
                    + "; ".join(problems)
                    + ties
                    + (cap.text if cap else "")
                ),
                suggested=_joined(report.ties, cap.suggested if cap else {}),
                reproducible=reproducible,
                rerun_evidence=rerun_evidence,
            )
    if not det:
        notes.append(
            "ties stay open: the engine picks their order, every proof holds for any "
            "pick, and a rerun may pick another"
        )
    if report.lenses.rows == "sequence" and not report._sequence_determined:
        return refuse(
            "the postcondition observes the rows as a sequence, and the plan does not fix their "
            "order: its result is not sorted on a key of its input; sort the result with "
            'order_by on a key, or state sv.equivalent(rows="multiset")'
        )
    try:
        _support.check(plan, e, for_good=False)
    except ValueError as err:
        return refuse(str(err))

    def taken(kind: RouteKind, profile: str, reason: str) -> Route:
        """The route `kind`, refused where the engine refuses a function for
        good, after the checker's own reason, which names the option; or where
        it can't write or run the plan (`written_by`), which is asked last: it
        costs a write."""
        r = claimed(kind, profile, reason)
        p = _plugins.find(e)
        if r.taken is None or p is None:
            return r
        try:
            _support.check(plan, e)
        except ValueError as err:
            return refuse(str(err))
        why = written_by(report, p, rewrite=runs_rewrite(kind))
        return r if why is None else refuse(why)

    def claimed(kind: RouteKind, profile: str, reason: str) -> Route:
        cited = _cited_profile(kind, e, source)
        if report._profile is None:
            return refuse("the checker's answer names no profile its verdict is under")
        if report._profile != cited:
            return refuse(
                f"the {kind} route cites the verdict under {cited}'s profile, and the "
                f"report's verdict is under {report._profile}'s"
            )
        # A rerun statement is a fact of the engine, whichever profile the verdict is under.
        if (members := picks_read(e, report) or open_members(e, report)) is not None:
            return refuse(members)
        if kind != "translated":
            # The report is proved where one engine meets the stated doubles; this run is on `e`.
            if _states_floats(report) and (missed := _floats_missed(report, e)):
                return refuse("; ".join(missed))
            # Verified under the engine's own profile, or transferred to it by
            # monotonicity, and the verdict cited is that profile's: every
            # outcome is one the proof covers. A function kept inside its domain by a
            # step no theorem covers is tested (ruling 527, R7).
            because = (verdict(report, e) or {}).get("tested_because", ())
            tested = kind == "native" and BY_RULE in because
            return Route(
                e,
                kind,
                profile,
                reason,
                det,
                tuple(notes),
                cls="exact",
                evidence="tested" if tested else None,
                reproducible=reproducible,
                rerun_evidence=rerun_evidence,
                unprobed_version=unprobed,
                settings=read,
                kept_checks=report._kept_checks(e, own=True),
            )
        seen = seen_by(report)
        v = verdict(report, e)
        got = realization(e, v, report)
        if got.problems:
            cap = max_rows_fix(report, e, seen)
            return replace(
                refuse("; ".join(got.problems) + (cap.text if cap else "")),
                suggested=cap.suggested if cap else {},
            )
        gives = got.observation
        if gives is not None and gives.rows == "sequence" and not report._sequence_determined:
            # The reference leaves open the order of an unsorted result and of tied sort keys.
            gives = replace(gives, rows="multiset")
        evidence = translated_evidence(v or {}, got)
        if evidence == "tested" and got.tested_because:
            reason += f"; tested: {'; '.join(got.tested_because)}"
        return Route(
            e,
            kind,
            profile,
            reason,
            det,
            tuple(notes),
            (),
            got.cls,
            evidence,
            got.shims,
            got.shim_texts,
            reproducible,
            rerun_evidence,
            lenses=gives,
            bound_proved=got.bound_proved,
            engine_facts=got.engine_facts,
            theorems=got.theorems,
            probed_version=got.probed_version or probed_version(e),
            unprobed_version=unprobed,
            issues=got.issues,
            theorem_facts=got.theorem_facts,
            settings=read,
            kept_checks=report._kept_checks(e),
        )

    translated = translations()
    if unreached := no_route(report, e):
        return refuse(unreached)
    tried = ROUTES if route == "auto" else (route,)
    why_not: list[str] = []
    failures: list[dict] = []
    for kind in tried:
        if kind == "native":
            if source == e:
                return taken("native", e, f'verified under semantics="{e}"')
            why_not.append(f'not verified under semantics="{e}"')
        elif kind == "translated":
            if source == "portable" and e in translated:
                return taken(
                    "translated",
                    "portable",
                    'verified under semantics="portable"; '
                    f"the translation to {e} is {translated[e]}",
                )
            why_not.append('not verified under semantics="portable"')
        elif kind == "transfer":
            if source in ("portable", e):
                why_not.append(f'no transfer from semantics="{source}" needed')
                continue
            # The checker's transfer check (`transferB`, proved sound by
            # `Rel.transfer_of_transferB`), over every option the plan reads.
            checked = ((verdict(report, e) or {}).get("transfer") or {}).get(source)
            found = None if checked is None else list(checked.get("failures") or ())
            if found is None:
                why_not.append(
                    f'the checker gave no transfer check from semantics="{source}" to {e}'
                )
            elif not found:
                return taken(
                    "transfer",
                    e,
                    f'verified under semantics="{source}"; {e}\'s choices are within its '
                    "choices on every option the plan reads",
                )
            else:
                failures = found
                why_not.append(
                    "the transfer check fails on "
                    + "; ".join(_failure_text(f, source, e) for f in found)
                )
    if route == "auto" and source not in ("portable", e) and e in translated:
        # Lead with what the user can do: the reference reaches every engine.
        lead = (
            f"verify with semantics='portable' to run on {e} (the plan was verified with "
            f"semantics={source!r}, whose proof does not carry over to {e})"
        )
        return refuse(f"{lead}; details: " + "; ".join(why_not), failures)
    reason = "; ".join(why_not)
    if route != "auto":
        # An explicit route is taken or refused, never replaced: say how to reach `e`.
        if source != "portable" and e in translated:
            reason += f"; verify with semantics='portable' to run on {e}, or pass route=\"auto\""
        else:
            reason += '; route="auto" tries every route'
    return refuse(reason, failures)

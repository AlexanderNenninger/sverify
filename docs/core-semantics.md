# Loose core design

All of sverify's semantics share one loose core in Lean. Substrait's
semantics, the reference's and each engine's are refinements of it
([#444](https://github.com/AlexanderNenninger/sverify/issues/444)).
Sverify proves plans under the strict reference profile
([Terminology](#terminology)).

The design began as step 3 of epic
[#544](https://github.com/AlexanderNenninger/sverify/issues/544), and
both epics have closed. The design does four things:

- It lists, per function, the points where profiles differ.
- It gives the tables that hold each profile's choices.
- It says which values the core needs.
- It states when a translation between two profiles is sound.

The approach applies CASL's loose semantics and WebAssembly's profiles to
Substrait, with refinement as CompCert and Alive2 state it
([Prior work](prior-work.md#the-loose-cores-design)). Wave 3 of #544 built
the function tables in this shape. Each engine's profile and shims are in
[Engine profiles](engine-profiles.md).

The design's review decided the choices it left open
([Decisions](decisions.md#decisions)). Everything else follows decisions
already made on #185, #202, #209, #257, #336, #427 and #444, which
[Reference semantics](portable-semantics.md) records.

## Terminology

Sverify has one core that does a superset of operations, and profiles refine
it (the maintainer, 2026-11-08). This section states the layering and its
terms once, and the other pages link here.

```text
core       every value, every behaviour of every option
   │       a profile picks a refinement: one choice per option
   ▼
profiles   reference · Substrait · DuckDB · Polars · Spark
   │       an engine runs its profile; Engine.Refines, Engine.Sound per plan
   ▼
engines    DuckDB · Polars · Spark
```

Snowflake support is out of tree ([the engines](stability.md#engines)).

- The core is the loosest semantics, a specification layer. It admits every
  engine's behaviour ([D3](decisions.md#d3-behaviours-outside-the-yaml)),
  and every profile refines it. Profiles are stated and related in the core:
  a profile is the core with its choices narrowed. A translation from the
  reference to an engine is a refinement between two profiles
  ([Translations](#translations-between-profiles)).

  Every point where engines or Substrait differ is an open option. An open
  option holds all of its behaviours
  ([The option catalogue](#the-option-catalogue)).

  The core computes on the full value space, at least as fine as
  Substrait's (`fp32` later). A double is an IEEE 754 binary64 code, `-0.0`
  and the negative NaN included ([The value domain](#the-value-domain)).
  The operations `+ − × ÷` give the exact result rounded once
  ([D31](decisions.md#d31-double-arithmetic-is-exact-rounded-once)). So do
  double sums and statistical moments
  ([D25](decisions.md#d25-float-aggregates-are-correctly-rounded-exact-sums),
  [D30](decisions.md#d30-statistical-aggregates-are-correctly-rounded-exact-moments)).
  One evaluator, `Rel.evalK`, serves every weight type, bags and Z-sets
  among them ([#905](https://github.com/AlexanderNenninger/sverify/issues/905)).

  Sverify runs no plan under the core. A proof under the core would hold
  under every profile, but few plans verify there: the core allows every
  engine's raises and NaNs at once.
- A profile is a refinement of the core. For each option, a profile picks
  the behaviours it allows. Examples of options are `zero_sign`, `nan_kind`,
  `nan_equality`, `nan_order`, `stat_algo` and `sum_order`
  ([The options table](#the-options-table)). `Rel.AllowedP_mono` proves
  that the core allows every result a profile allows.
- Sverify proves plans under the reference profile (`Profile.reference`,
  "the reference"). The reference is strict, stricter than every engine in
  most options. It makes the usual SQL choices: `ONE_ZERO`, `ONE_NAN`,
  `NAN_IS_NAN` and NaN `GREATEST`.

  Where engines disagree on an edge case, the reference raises
  ([the raise set](rejections.md)). These edge cases are integer overflow,
  NaN creation, double overflow to `±∞` (#575), domain errors, division by
  zero, and out-of-range casts and dates.

  Where the reference picks a value, it picks one that every 1.0 engine has
  natively or reaches with a cheap shim in the writers, such as a stated
  `NULLS LAST` ([principle 3](portable-semantics.md#principles)). The
  reference may choose a behaviour that some engine needs a shim for, where
  that keeps the profile practical for users (the NULL order, rounding
  ties). Each such choice costs a shim on every engine that differs, so
  these choices are few and deliberate. The reference prefers to raise,
  which a proved plan is proved never to do, or to take a choice every
  engine gives natively.
- Engine profiles say what each engine does, from
  `engines/<engine>/facts/`, and refine the core. They are siblings: no
  engine profile refines another engine's profile or the reference.
  `Profile.substrait` is a sibling of the same kind. It states the YAMLs'
  own looseness over IEEE values and comparisons: two zeros, signed NaNs,
  and NaN unequal to itself. The reference overrides Substrait in places
  ([Overrides](portable-semantics.md#overrides)), so neither of the two
  refines the other.
- An engine runs its profile. A plan proved under the reference reaches
  the engine through the engine's translation, which is shimmed only on the
  reference's value choices. Two Lean definitions cover each plan
  ([#1132](https://github.com/AlexanderNenninger/sverify/pull/1132),
  [#1134](https://github.com/AlexanderNenninger/sverify/pull/1134),
  [Which plans run on an engine](#which-plans-run-on-an-engine)):

  - `Engine.Refines` names the observation rows the run relies on.
  - `Engine.Sound` proves that the rows the engine's model computes are a
    result the reference allows.

  Where an engine gives a value and its profile raises, the profile keeps
  the raise. The engine's functions (`Engine.impl`) record the engine's own
  value there, citing the engine fact that records it. `Polars.impl` does
  this for a wrapped integer ([ruling 255](ledger.md#f255),
  [`engines/polars/Sverify/Polars/Engine.lean`](../engines/polars/Sverify/Polars/Engine.lean)).

  Some engines choose an option differently from the reference
  (`sum_order`, `stat_algo`). There, the engine's result is within the
  plan's tolerance of one the reference allows (`Relation.Near`,
  [#929](https://github.com/AlexanderNenninger/sverify/issues/929)).
  DuckDB is the default oracle. No test takes another engine as a
  reference or an oracle
  ([#1139](https://github.com/AlexanderNenninger/sverify/pull/1139)).

A plan is verified when two things hold. Its verdict is one of the proved
values, and it is determined up to its profile's observation `o`. Determined
means that every result the reference allows is equal, up to `o`, to
`Rel.eval`'s result (`Rel.DeterminedUpTo`). A sound engine's model then
gives that one observed answer (`Engine.Sound.equiv_eval`), and two sound
engines agree on it (`Engine.sound_agree`). A report has the proof outcome
(`Report.verdict`) and the determinism (`Report.deterministic`) as two
attributes, and "verified" is read off both
([#1285](https://github.com/AlexanderNenninger/sverify/issues/1285)).

A black box is a row of a black-box catalogue (`Boxes`,
`core/Sverify/Core/BlackBox.lean`), which engine packages supply. DuckDB's
catalogue is `Boxes.duckdb` (`engines/duckdb/Sverify/DuckDB/Boxes.lean`).
An engine from outside states its rows in its manifest
(`Manifest.BlackBoxes.read`, `engines/Sverify/Engines/Manifest.lean`).
The core holds the mechanism and no rows, and the reference is parametric
in the catalogue (`Rel.Allowed B cat`).

A proof uses only a row's laws, and these laws hold by construction. The
model's value is the row's function where that keeps the laws, and the
row's sample elsewhere. The engine package proves the catalogue's
well-formedness (`Boxes.WF`: each sample keeps its laws). Under the
reference, a black box's value is any value that keeps its row's laws. The
catalogue's evaluator is one such value. That an engine's function keeps the
laws is a fact of that engine, with evidence in its package.

The checker gives no value for a call that Lean can't evaluate: it refuses to
print rows, and a row without an evaluator is always refused so. A row can't
have the name of a function that sverify knows (`Parse.knowsName`).

A report and its routes use these terms:

- A profile's raise set is where the profile may raise. The reference's
  raise set is `verify`'s error issues (`Rel.mayIssues`). It is a short list
  of cases, and a precondition or a change to the plan rules out each one.
  [The raise set](rejections.md) lists each case and what rules it out.
  The reference doesn't fix where a filter runs, so the raise set reads each
  condition on every row an engine may evaluate it on (`Rel.loose`). A filter
  or a join's condition doesn't guard what runs above it. For a left join
  those rows are every pair of rows of its two sides, and every left row
  padded with NULLs.
- A refusal is sverify declining an input or a step it cannot vouch for,
  before the plan meets any data. Sverify refuses in three situations:

  - The SQL lift, the Ibis producer, the checker or a writer cannot read or
    write a construct (`UnsupportedError`).
  - No route reaches the run (`RouteError`).
  - The engine version or setting is not one its profile was probed at.

  The refusal's message names what sverify declined and why. A refusal is
  different from a raise, which is the plan's evaluation failing on data at
  a point in the profile's raise set.
- A shim is a compensation a writer adds where an engine's value differs
  from the reference's value choice. For example, a writer rewrites integer
  division to truncate on Polars. Each shim has a lemma proving that, under
  the engine's profile, it gives the reference's value
  ([Translations](#translations-between-profiles)).
- A guard is a check the written plan runs on the data, for a precondition
  that is only checked there, such as a `SUM`'s overflow bound. The guard
  raises (`raised by a guard`) where the precondition fails. Guard
  elimination (#83) drops each guard whose failure the inferred bounds rule
  out.
- A route says how a proof reaches the engine that runs the plan. The routes
  are `native`, `translated` and `transfer`, each with its class
  ([Routes, classes and profiles](how-to-engines-and-sql.md#routes-classes-and-profiles)).
- Portable (`semantics="portable"`) verifies a plan under the reference
  profile and reaches each engine through that engine's translation
  ([Verifying](verifying.md)). It is the default where neither the call nor
  its SQL steps name another semantics.
- A lens is one component of an observation, such as `rows`, `floats` or
  `zeros` ([The default observation](#the-default-observation)). Lens is
  the name in the Python API and the user docs (`Report.lenses`,
  [#1288](https://github.com/AlexanderNenninger/sverify/issues/1288)).
  Observation stays the term in the core and its theory (`Obs`, `ObsCtx`,
  `core/Sverify/Core/ObsEquiv.lean`).

### What strictness buys

A plan proved under the reference never raises. Its preconditions, stated
or inferred, are proved to exclude the reference's
[raise set](rejections.md), or are checked on the data. The inputs where
engines disagree on errors are in that raise set, so a proved plan never
reaches them. A proved plan also creates no new NaN, since `nan_creation`
raises in the reference.

In the classes of
[#568](https://github.com/AlexanderNenninger/sverify/issues/568), each call
of such a plan is `exact` on every engine on the domain `D`. Here `D` is
the reference's non-raising domain at that call, and the proof keeps the
plan's inputs inside `D`.

The options split into three kinds, and a proved plan needs a shim only for
the value side:

| Kind | Reference | Options | A proved plan on an engine |
|---|---|---|---|
| Error side | raises | `overflow` (`ERROR`), `on_division_by_zero`, `on_domain_error`, `on_log_zero`, `nan_creation`, double overflow to `±∞` (#575), `shift_range`, `substring_range`, `date_range`, `cast_failure` (`UNSPECIFIED`), `stat_degenerate` for `±∞` | no shim: the engine's behaviour there (a wrap, NULL, NaN, `±∞`, a panic) is never reached |
| Value side | picks one value | `null_order`, `rounding` of `round`, `division_type`, floor or truncating division of negatives, `float_to_int`, `decimal_rescale`, `avg_int_result`, an empty `SUM`, string and list positions, `zero_sign`, `nan_kind`, `nan_order`, `list_null_order`, `stat_degenerate` for `CORR`, result types | native where the engine picks the same value; a shim otherwise |
| Open | allows several | `quantile_interp`, `tie_pick`, `tie_order` | native where the engine's pick is one the reference allows; `observed` within the plan's tolerance `ε` (#568, D22) otherwise |

`sum_order` and `stat_algo` are options of the core and choices of the
engines. The reference's value for both is `EXACT`
([D25](decisions.md#d25-float-aggregates-are-correctly-rounded-exact-sums),
[D30](decisions.md#d30-statistical-aggregates-are-correctly-rounded-exact-moments)),
so a double `SUM` or a variance is one value. An engine's result is
`observed` within the plan's tolerance `ε` of that value.

An option the plan states itself (`overflow: SILENT`) is a value choice too.
A precondition that is only checked on the data, such as a `SUM`'s overflow
bound (#316), needs its run-time check, the guard, on every engine. Guard
elimination (#83) drops the guards that the inferred bounds rule out.
[The Polars example](engine-profiles.md#the-polars-example) counts the
shims for one engine.

## Principles the code follows

Four rules shape how the core states its guarantees
([#1017](https://github.com/AlexanderNenninger/sverify/issues/1017)).
The decisions below apply them and add no semantics of their own.

- A side condition on a top-level theorem is a decidable predicate of the
  plan, which the checker proves on each plan. The Python side trusts no
  hypothesis. Three examples:

  - `Rel.closedB` is the side condition of `contract_sound_allowed_closed`
    ([#899](https://github.com/AlexanderNenninger/sverify/issues/899),
    [#1010](https://github.com/AlexanderNenninger/sverify/pull/1010)).
  - `Expr.robustB` is the side condition of `contract_sound_allowed`.
  - `Rel.FloatOpenSafe` comes with a sufficient condition
    (`Rel.floatOpenSafe_of_closed`), as the kind checker's
    `Rel.kinds_sound` carries the kinds (D28).
- Work across epics goes interface first. A change that several epics build
  on lands as its interface before the epics change the definitions behind
  it. For example, the helpers of `Value` by kind
  ([#1005](https://github.com/AlexanderNenninger/sverify/pull/1005))
  came before `Value`'s constructor per kind
  ([D29](decisions.md#d29-a-value-has-its-kind), #923).
- The reference states a value, and a profile states a distance from it.
  Where engines compute a result in different ways, the reference fixes one
  value. Each engine's profile bounds how far the engine may be from that
  value. The correctly rounded sums and moments of
  [D25](decisions.md#d25-float-aggregates-are-correctly-rounded-exact-sums)
  and
  [D30](decisions.md#d30-statistical-aggregates-are-correctly-rounded-exact-moments)
  follow this rule, with each engine within the plan's bound
  (`Relation.Near`).
- Engines meet the reference through the `AllowedP` profile tables. A new
  engine is a profile and a facts table, with no change to `Rel.eval` or
  `Rel.Allowed` ([Translations between profiles](#translations-between-profiles)).
  A package can add an engine without changing sverify
  ([engine profiles from outside](engine-profiles.md#engine-profiles-from-outside)).

## Choice points and profiles

The reference is already a relation. `Rel.Allowed`
(`core/Sverify/Core/Allowed.lean`,
[#427](https://github.com/AlexanderNenninger/sverify/pull/427)) allows a
set of results per input, and `Rel.eval` computes one of them
(`Rel.eval_allowed`). The core generalises this in one direction. Every
place where `Rel.Allowed` makes a choice for the reference becomes a choice
point, and a profile is the set of choices it allows at each point.

- A choice point is an option: a name and a finite set of behaviours.
  Substrait's own options (`overflow`, `on_division_by_zero`, `rounding`, …)
  have the values of their YAML. Substrait leaves some points unnamed: the
  sign of zero, NaN's order, the order of a double `SUM`, and the row
  `FIRST` takes. These are sverify's own options, with the behaviours the
  profiles have.
- A profile gives, for each option, the subset of its behaviours it
  allows: `Choice := List Behaviour`, read as "any of these". The core
  allows every behaviour of every option. The reference, Substrait and each
  engine allow fewer.
- `Rel.AllowedP P` is `Rel.Allowed` with every choice taken from `P`. It is
  monotone: if each of `P`'s choices is a subset of `Q`'s, then `Q` allows
  every result `P` allows. So `Allowed_P ⊆ Allowed_core` is one theorem,
  proved once. Each profile discharges its premise by `decide` on its
  table.

A plan's own option narrows the choice point before the profile does.
Substrait says that a consumer "must deliver" the first preference it can.
An omitted option leaves the consumer "free to choose any supported
behavior"
([scalar functions, Options](https://substrait.io/expressions/scalar_functions/#options)).
So the core allows any preference the plan lists, or any behaviour of the
option where the plan lists none. A profile takes its first supported
preference, and refuses the plan where it supports none, as
`Parse.checkOptions` does today.

### Errors

The core, as a specification, allows raising anywhere. A profile states
where it may raise, its raise set, as a constraint like any other. The
reference's raise set is `verify`'s error issues (`Rel.mayIssues`,
`analysis/Sverify/Analysis/Safety.lean`; [the list](rejections.md)). A
theorem that a plan cannot raise is then a theorem about one profile's raise
set. It holds on every profile whose raise set is smaller.

This design keeps principle 4: an error means "may raise", so rewrites stay
refinements. It also keeps DuckDB's extra raises (`MIN % -1`, `<<` of a
negative number) inside the core without new options. Decided
([D2](decisions.md#d2-raises-in-the-core)).

An engine runs a plan correctly when it returns an allowed result, or
raises only where the reference may raise. Resource errors, such as running
out of memory, are outside this definition
([D16](decisions.md#d16-engine-correctness)). This is the raise-set half of
[Soundness](#soundness).

Today a Lean theorem, `Rel.duckdb_shim_sound`, proves partial correctness
for every lowered plan: an allowed result or an error. For a plan proved to
never raise, the two agree, and the engine raises nowhere
(`Rel.duckdb_sound`,
[Profiles and shims in Lean](engine-profiles.md#profiles-and-shims-in-lean)).

### Values of an option the YAML does not list

An engine sometimes does something that none of the YAML's values describe.
DuckDB gives `0` for `x >> 64`
([`duckdb-R15-shift-right`](../engines/duckdb/facts/duckdb-R15-shift-right.json)),
where Substrait's `shift_right` has no option. DuckDB's `-∞` for `ln(0)` is
the YAML's `on_log_zero: MINUS_INFINITY`, and needs nothing new.

The core needs every profile's native behaviour. So an option's behaviours
are the YAML's values plus the behaviours an engine fact records, and each
extra behaviour is tagged with its fact. Decided
([D3](decisions.md#d3-behaviours-outside-the-yaml)).

## Options per function

### The option catalogue

The user-facing [Options](portable-semantics.md#options) table of
portable-semantics.md is the catalogue of options. It gives each option's
behaviours in the core, in Substrait, in the reference and in DuckDB. The
tables below use its ids as names.

### Function groups

Functions with the same options share a row, and every function of an area
is in exactly one group. Wave 3's tables give each function its group
(`core/Sverify/Core/Functions.lean`). That file has one row per
constructor, so `add` has a row in `int.arith`, `fp.arith`, `dec.arith` and
`time.arith`.

| Area | Group | Functions | Options |
|---|---|---|---|
| core | `int.arith` | `add`, `subtract`, `multiply`, `negate` on integers | `overflow` |
| core | `int.pow` | `power` on integers | `overflow` (`ERROR` only), `on_domain_error` (none occurs) |
| core | `int.abs` | `abs` on integers | `overflow` |
| core | `int.div` | `divide` on integers | `overflow` (`MIN / -1`), `on_division_by_zero`, `on_domain_error` (none occurs), `division_type` |
| core | `int.mod` | `modulus` on integers | `overflow`, `on_division_by_zero`, `division_type`, `min_mod_neg_one` |
| core | `int.bit` | `bitwise_and`, `bitwise_or`, `bitwise_xor` | none |
| core | `int.shift` | `bitwise_shift_left`, `bitwise_shift_right` | `shift_range` |
| core | `dec.arith` | `add`, `subtract`, `multiply`, `negate`, `abs` on decimals | `overflow` (`ERROR` only), `decimal_rescale` |
| core | `dec.div` | `divide` on decimals, `sverify_decimal_div`, `sverify_decimal_avg` | `divide` refused in every profile until [#27](https://github.com/AlexanderNenninger/sverify/issues/27); `sverify_decimal_div`, a decimal by an integer rounded once to the declared scale (how a windowed `AVG` is written), is read; `sverify_decimal_avg`, a `SUM` by its `COUNT` at four more places in the steps that keep a product within 128 bits, is only in the plan the checker writes for an engine whose manifest selects `decimal_avg_divided_first` ([Reference semantics, Decimals](portable-semantics.md#decimals)) |
| core | `dec.mod` | `modulus` on decimals | `division_type` (`FLOOR` on Polars), `on_division_by_zero` ([D62](decisions.md#d62--of-decimals-is-the-truncated-remainder-at-the-common-scale)) |
| core | `fp.arith` | `add`, `subtract`, `multiply` on doubles | `rounding`, `nan_creation`, `zero_sign`, `float_overflow` |
| core | `fp.neg` | `negate` on doubles (exact) | `zero_sign` |
| core | `fp.div` | `divide` on doubles | `rounding`, `on_division_by_zero`, `on_domain_error`, `nan_creation`, `zero_sign`, `float_overflow` |
| core | `fp.mod` | `modulus` on doubles, `sverify_fmod` (C's `fmod`, exact) | `division_type`, `on_division_by_zero` (`ERROR`, `NULL`), `nan_creation`, `zero_sign` |
| core | `fp.pow` | `power` on doubles | `rounding`, `on_domain_error`, `pow_one_inf`, `zero_sign` |
| core | `fp.atan2` | `atan2` | `rounding`, `on_domain_error`, `zero_sign` (`atan2` of `-0.0`), `round_zero_sign` (which zero `atan2` of a zero gives) |
| core | `fp.elem` | `sqrt`, `exp`, `sin`, `cos`, `tan`, `asin`, `acos`, `atan` | `rounding`, `on_domain_error`, `zero_sign` |
| core | `fp.log` | `ln`, `log10`, `log2`, `logb` | `rounding`, `on_domain_error`, `on_log_zero` |
| core | `fp.round` | `round` | `rounding`, `round_zero_sign`, `float_to_int` (where `round` returns a `BIGINT`) |
| core | `fp.floor` | `floor`, `ceil` | `round_zero_sign` (`ceil` of a negative value above `-1`), `float_to_int` (where they return a `BIGINT`) |
| core | `cmp` | `equal`, `lt`, `greatest`, `least`, `nanvl`, `is_null`, `not`, `and`, `or` | `nan_equality`, `nan_order`, `zero_sign` (doubles only) |
| core | `sverify` | `sverify_raise`, `sverify_is_number` (a shim's guards, #185), `sverify_pair` (a two-argument aggregate's argument), `sverify_approx` (a source mark, D52), `sverify_split_first` (the prefix before the first match, which Polars's `strpos` template writes and no frontend produces, ruling 286) | none |
| strings | `str.sub` | `substring` | `negative_start`, `zero_start`, `substring_range`, `string_positions` |
| strings | `str.match` | `like`, `strpos`, `starts_with`, `ends_with`, `replace` | `case_sensitivity`, `string_positions` |
| strings | `str.case` | `upper`, `lower` | `char_set`, `case_mapping` |
| strings | `str.ascii` | `reverse`, `ascii`, `levenshtein`, `ilike`, `regexp_match`, `regexp_extract`, `regexp_replace` | `non_ascii_text` |
| strings | `str.concat` | `str_concat` | `null_handling` |
| strings | `str.plain` | `character_length`, `repeat`, `btrim`, `ltrim`, `rtrim` | none (the size hypothesis bounds their results) |
| strings | `str.opaque` | `md5`, `sha256` | none |
| temporal | `time.arith` | date and timestamp `±` intervals, `date_diff`, `date_bin` | `date_range`, `time_interval_months` |
| temporal | `time.part` | `date_part`, `date_trunc`, `strftime` | none (their range is the reference's timestamps, D32) |
| nested | `list.order` | `list_lt`: `<`, `GREATEST` and `LEAST` of lists, by the arguments' types | `list_null_order` |
| nested | `list.plain` | `array_length`, `cardinality`, `any_match`, `all_match`, `transform`, `filter`, `list_prepend`, `list_concat`, `list_contains`, `list_position`, `flatten` | none (the size hypothesis bounds a length and a position) |
| aggregates | `agg.isum` | `sum`, `avg` of integers and decimals | `overflow`, `avg_int_result`, `empty_group_aggregates` |
| aggregates | `agg.fsum` | `sum`, `avg` of doubles | `sum_order`, `rounding`, `nan_creation`, `empty_group_aggregates` (`sum` only, ruling 414), `float_overflow` |
| aggregates | `agg.var` | `variance`, `std_dev` | `distribution` (Substrait's: the sample's or the population's), `rounding`, `stat_algo`, `nan_creation`, `stat_degenerate`, `float_overflow` |
| aggregates | `agg.stat` | `covar_samp`, `covar_pop`, `corr` | `stat_algo`, `nan_creation`, `stat_degenerate`, `float_overflow` |
| aggregates | `agg.order` | `min`, `max`, `quantile_disc`, `median` of non-numbers | `nan_order`, `zero_sign`, `list_null_order` (of lists only, [#2439](https://github.com/AlexanderNenninger/sverify/issues/2439)) |
| aggregates | `agg.quant` | `quantile_cont`, `median` | `quantile_interp`, `nan_creation`, `nan_order` |
| aggregates | `agg.pick` | `arg_min`, `arg_max`, `mode` | `tie_pick` |
| aggregates | `agg.first` | `first`, `last` | `tie_pick`, `agg_nulls` ([D78](decisions.md#d78-a-null-among-an-aggregates-values-agg_nulls)) |
| aggregates | `agg.list` | `array_agg` | `tie_order`, `empty_group_aggregates` (`ZERO` is `[]`), `agg_nulls` |
| aggregates | `agg.seq` | `string_agg` | `tie_order`, `empty_group_aggregates` (`ZERO` is the empty string) |
| aggregates | `agg.plain` | `count`, `bit_and`, `bit_or`, `bit_xor` | none (`count`'s `overflow` is out of reach by the size hypothesis) |
| windows | `win.rank` | `row_number`, `rank`, `dense_rank`, `percent_rank`, `cume_dist` | `tie_order` |
| windows | `win.ntile` | `ntile` | `tie_order` |
| windows | `win.value` | `lag`, `lead`, `first_value`, `last_value`, `nth_value` | `tie_order` |
| windows | `win.agg` | aggregates over a frame | the aggregate's group's, and `window_sum_algo` (how the frame's sum is kept) |
| casts | `cast.num` | double or decimal to integer (`CAST`, `TRY_CAST`) | `float_to_int` |
| casts | `cast.dec` | a decimal to a smaller scale, a double to a decimal | `decimal_rescale` |
| relations | `rel.sort` | `orderBy`, a window's order, a measure's order (`string_agg`, `first`, … with `ORDER BY`) | `null_order`, `clustered` (ties in any order: one behaviour, read by none); by the key's type `nan_order` and `zero_sign` (a double) and `list_null_order` (a list or a struct) |
| relations | `rel.keys` | `aggregate`'s keys, `distinct`, joins, `UNION DISTINCT`, `INTERSECT`, `EXCEPT`, a window's partition, a measure's `DISTINCT` and `MODE` | `nan_equality`, `zero_sign` |

`tests/test_functions.py` checks this table against `Functions.groups`.

`cast.num` holds `ftoi`, `ftoiOrNull` and `dtrunc` (`Functions.casts`).
Substrait leaves the rounding of these casts open
([ST-6](upstream/bugs/ST-6.json)), and the reference truncates. Integer
narrowing (`narrow`, `narrowOrNull`) reads no option, because a value that
fits is exact. Where a cast fails, `CAST` raises and `TRY_CAST` gives NULL.
These are two constructors, so neither reads `cast_failure`, and the writer
states the cast's `failureBehavior`
([#2438](https://github.com/AlexanderNenninger/sverify/issues/2438)).

`cast.dec` holds two casts:

- `dround` brings a decimal to a smaller scale. The reference rounds it half
  away from zero, and Substrait leaves that rounding open
  ([ST-8](upstream/bugs/ST-8.json), ruling 273).
- `ftod` casts a double to a `DECIMAL(p, s)`. The reference rounds the
  double product `x · 10ˢ` half away from zero, and raises where the result
  isn't below `10ᵖ` in magnitude, both as a number and as a double. At 38 digits
  the double nearest `10³⁸` is smaller than `10³⁸`, so a product equal to it
  raises too (ruling 546). Substrait leaves open both
  which value is rounded and how (ST-8, ruling 278).

Each engine's profile states its own rounding for these casts. For `ftod`,
Polars rounds the product half to even. Spark's native cast rounds the
double's shortest decimal text half up, and its profile states no bound
against the product's rounding (ruling 414).
For `dround`, Polars rounds half to even too, and DuckDB and Spark round
half away from zero, as the reference does (ruling 278's addendum,
[#2566](https://github.com/AlexanderNenninger/sverify/issues/2566)).

A lowering writes a function natively only where its engine's table gives
the reference's behaviour at each option the function reads
(`nativeOffReference`). The other decimal casts have no row yet. Casts to a
larger scale and from an integer are exact, and a decimal to a double
(`dtof`) is correctly rounded.

`fp32` adds no group. Once
[#417](https://github.com/AlexanderNenninger/sverify/issues/417) lands,
each `fp.*` group covers both formats, and the options apply per format.

## How a profile states its constraints

A profile states its constraints in three tables. Every profile shares the
first two:

1. Options (`core/Sverify/Core/Options.lean`, new): one row per option of the
   catalogue above.
2. Functions (wave 3: the per-area tables of
   [#269](https://github.com/AlexanderNenninger/sverify/issues/269) in
   Lean, the scalar table in Python): one row per function, with its group.
3. Choices (one per profile): one row per option, or per group and option
   where a profile chooses differently by group.

### The options table

```lean
/-- A behaviour, by its Substrait name (`ERROR`, `TIE_TO_EVEN`) or sverify's
(`ONE_ZERO`). -/
abbrev Behaviour := String

structure OptionSpec where
  id : String                     -- `overflow`, `zero_sign`, …
  substrait : Option String       -- its name in the YAML; `none` for sverify's own
  core : List Behaviour           -- what the core allows
  yaml : List Behaviour           -- what the YAML lists (`[]` for sverify's own)
  extra : List (Behaviour × String)  -- behaviours outside the YAML, with their fact id

def options : List OptionSpec := [
  { id := "overflow", substrait := some "overflow",
    core := ["ERROR", "SILENT", "SATURATE"], yaml := ["ERROR", "SILENT", "SATURATE"],
    extra := [] },
  { id := "zero_sign", substrait := none, core := ["IEEE", "ONE_ZERO"], yaml := [],
    extra := [("IEEE", "spark-zero-sign")] },
  … ]
```

Checks by `decide` (`core/Sverify/Core/Options.lean`) reject a repeated id
or behaviour. They also reject a `yaml` value or `extra` behaviour outside
`core`. The rest of `core` is sverify's own (`ONE_ZERO`, `DROP_BITS`).
`tests/test_functions.py` checks that every fact id names a file of
`engines/*/facts/`.

### Functions table

Wave 3's rows gain one column, the group:

```lean
structure FnRow where
  name : String          -- Substrait's name
  anchor : Nat           -- `Write.lean`'s anchor, in the area's range
  group : String         -- `fp.div`, …
  -- wave 3's own columns: the constructor for Parse, Write and Pretty, …

def groups : List (String × List String) := [
  ("int.arith", ["overflow"]),
  ("fp.div", ["rounding", "on_division_by_zero", "on_domain_error", "nan_creation",
    "zero_sign", "float_overflow"]),
  … ]
```

A function's options are its group's. `optionAccepts` (`Parse.lean`) is a
lookup in three parts:

- `optionGroup` gives a call's group, by its name and whether it is of
  doubles.
- An option is known for the call when its group lists it.
- A known option is accepted when the reference's choice meets the plan's
  preferences (`ProfileTable.accepts`).

One answer of the reference isn't for plans. IEEE division (`divide` with
`on_division_by_zero` = `IEEE`) is a constructor of its own, whose value is
IEEE 754's quotient on every input. It asks each table for that value at
`on_division_by_zero`, `on_domain_error`, `nan_creation` and `float_overflow`
(`Ctor.asks`), and the reference answers at `fp.div`. A plan that states
`on_domain_error` = `NAN` on a `divide` is still refused.

A `#guard` checks the lookup against the hand-written function it replaced,
on every name and option.

### Choices table

```lean
inductive Choice where
  /-- Any of these behaviours. -/
  | oneOf (bs : List Behaviour)
  /-- The plan's first preference among these; any of them where it states none. -/
  | asked (bs : List Behaviour) (dflt : List Behaviour)
  /-- The option never applies to the group's inputs (`on_domain_error` of
  integers): every preference is accepted. -/
  | any

structure ProfileTable where
  name : String
  /-- Per option, or per group and option (the more specific row wins). -/
  choices : List (Option String × String × Choice)
  facts : List (String × List String)   -- option ↦ fact ids

def Profile.reference.table : ProfileTable := {
  name := "reference",
  choices := [
    (none, "overflow", .asked ["ERROR", "SILENT", "SATURATE"] ["ERROR"]),
    (some "int.abs", "overflow", .asked ["ERROR"] ["ERROR"]),
    (none, "zero_sign", .oneOf ["ONE_ZERO"]),
    (none, "sum_order", .oneOf ["EXACT"]),
    … ] }
```

`.asked supported dflt` reads Substrait's rule. It takes the first of the
plan's preferences in `supported`, or `dflt` where the plan states none. A
plan whose preferences miss `supported` is refused. The core's table is
`.asked (core) (core)` for every option, so the core follows every
preference and leaves an omitted option open.

`Profile` reads the table through one function, `Profile.allows : String →
String → List Behaviour → List Behaviour`. It maps a group, an option and the plan's preferences to the allowed
behaviours. The semantics of each option interprets the result. That
semantics is a function from a behaviour to the outcomes
(`Overflow.apply`, `ZeroSign.canon`, …).

The existing fields stay. `un`, `bin`, `statAlgo` and `sumAlgo` become
derived from the table: `statAlgo := some .welfordChan` is the choice
`stat_algo: WELFORD_CHAN`. So `Profile.duckdb`'s `duckBin`/`duckUn` keep
their proofs and gain a row each that names them.

Settings enter as a parameter. `Profile.duckdb.table (s : DuckDBSettings)`
picks `on_division_by_zero` from `s.errorOnDivZero`. It picks
`nan_creation` and `on_domain_error` from `s.ieeeOps`.

The refinement premise is one decidable check: for every group, option and
preference list, `P.allows ⊆ core.allows`. Preference lists are unbounded,
so the check runs per `Choice`, which implies the premise:

- `oneOf bs`: `bs ⊆ core`.
- `asked s d`: `s ⊆ core ∧ d ⊆ core`.

### In Python

The Python side has the same three tables, as frozen dataclasses next to
wave 3's function table (`python/src/sverify/_functions.py`):

```python
# skip: a sketch of the tables' shape; the real definitions are in the source
@dataclass(frozen=True)
class Option:
    id: str
    substrait: str | None
    core: tuple[str, ...]
    extra: tuple[tuple[str, str], ...] = ()   # (behaviour, fact id)

@dataclass(frozen=True)
class Fn:
    name: str
    anchor: int
    area: str
    group: str
    # wave 3's columns: the writer's kinds, SQL, the lift's node type, …

CHOICES: dict[str, dict[tuple[str | None, str], Choice]]  # profile ↦ (group, option) ↦ choice
OBSERVATIONS: dict[str, list[ObsRow]]                      # engine ↦ its rows: native, a shim, or refused
```

Python reads them for four things:

- The SQL lift writes each option the source dialect fixes, from the
  dialect's profile. Today the lift writes them by hand per rule.
- `_support.py` refuses a plan whose behaviour an engine's observation
  row marks `refused`, with the fact as the reason. It now refuses by function name.
- The writers pick the shim an observation row names.
- `sverify_dev` generates the realizability table of #444's second comment
  from `CHOICES["reference"]` and the observation rows.

The Lean tables are the source. Python reads them from a committed snapshot
of the checker's JSON exports (`python/src/sverify/_lean_tables/`), which
`python -m sverify_dev.lean_tables --write` writes. One test in
`tests/test_functions.py` fails when the snapshot is stale.
`substrait-check --options` prints the options, the groups' options and the
reference's choices. Decided ([D1](decisions.md#d1-where-the-tables-live)).

### The realizability table

The realizability table gives, for every option, the behaviour the
reference chooses. For each engine, it says how the engine realizes that
behaviour:

- natively;
- with a shim and its cost (an extra `CASE`, a cast to `HUGEINT`, a second
  pass);
- or not at all, so the engine refuses.

An error-side option needs no shim for a plan proved to never raise
([What strictness buys](#what-strictness-buys)). Its cell names the guard,
which runs only where a precondition is checked on the data.

The table is generated from the observation rows and the facts, published in `docs/`,
and checked in CI. A change to the reference that makes an engine refuse,
or need a shim of a higher cost class, fails a test until the table's
expected output is updated. This check enforces principle 3 ("every engine
can follow it with reasonable effort"). The cells are the shims, and their
count per engine measures
[few shims](#what-a-proof-under-the-reference-guarantees).

The published table is [Realizability](realizability.md):
`obligations reference E` for DuckDB and Polars
(`SubstraitLean/Obligations.lean`). `substrait-check --realizability`
prints it, and `python -m sverify_dev.realizability --write` renders it.
The `Generated files` workflow rewrites it on `main` after every merge, so
feature branches leave it alone.

Lean checks three things about the table:

- No row differs from the reference without a shim, an observation or a
  precondition (`obligations_consistent`).
- Every shim has a cost class and evidence (`obligations_evidenced`).
- Every theorem a row names exists.

Each row is computed from the reference's choices and tools and the
engine's choices and observation rows. Some behaviours of an open option
are one of the reference's, though named apart: `SEQUENTIAL` is one order
of `ANY`. `behaviourRefines` lists them.

### Classes of an engine's functions

Each row of the realizability table covers an engine, a function and its
argument types. Each row falls in one class against the reference
([#568](https://github.com/AlexanderNenninger/sverify/issues/568)). The
list below is ordered best first. #568 named the classes `refines[D]`,
`refines[D]` up to an observation and `approx[D, ε]`.
[D22](decisions.md#d22-four-route-classes-and-tolerances-are-observations)
renamed them `exact`, `observed` and `observed`.

1. `exact` on `D`: on every input in the domain `D`, every outcome the
   engine gives is one the reference allows. For a proved plan, `D` is the
   reference's non-raising domain, so error-side differences cost nothing
   ([What strictness buys](#what-strictness-buys)).
2. `observed` up to an observation `o`: `o ∘ f_engine = o ∘ f_reference`
   on `D`. Here `o` is a map that forgets the difference. Examples are the
   multiset of rows, permutations within ties, `canon` (one zero, one NaN),
   the error's kind, a decimal's value without its scale, the UTC instant,
   parsing back a string, and NFC.

   Equality up to `o` is transitive and composes. The contract must not
   tell `o`-equal results apart, and each operation downstream must keep
   `o`. Where an operation does not keep `o`, a shim makes the value
   canonical first
   ([#568's comment](https://github.com/AlexanderNenninger/sverify/issues/568#issuecomment-6632368108)).
3. `observed` within a tolerance `ε`: on `D`, within `ε` of an outcome the
   reference allows. This class is for floating point only. `ε` propagates
   through arithmetic. A comparison whose threshold lies within `ε` of its
   argument's range drops the call site to a shim
   ([#568's comment](https://github.com/AlexanderNenninger/sverify/issues/568#issuecomment-6632287946)).

   Lean theorems prove `ε` for a double `SUM` and `AVG` under every
   summation order the engines use. They also prove its propagation
   through `+`, `−`, `×` and `/`. Elementary functions take the accuracy the engine's profile records
   ([Float error bounds](float-bounds.md#the-engines-orders-and-epsilon)).
4. Each of the three after a shim: a written flag, a rewrite or a guard,
   mostly for the reference's value choices.
5. Refused.

A plan takes the worst class over its call sites.

Each row also carries the engine's run-to-run variation next to its class.
The variation is the observation up to which two runs of the engine on the
same input agree. The class answers correctness against the
postcondition's observation. The variation answers reproducibility against
a consumer's observation
([D20](decisions.md#d20-two-observations-per-output)). For example,
Polars's streaming float `SUM` is `observed` within `ε`, and it also varies
in its last bits between runs.

### Where the evidence lives

- The characterization checklist,
  [engines/areas.json](../engines/areas.json), lists the areas and items a
  characterization covers. Each item is an option of the catalogue or a
  point the options do not reach.
- The facts, in `engines/<engine>/facts/`, each name the items they settle
  in their `options` field. `python -m sverify_dev.facts --coverage
  <engine>` lists, per item, the facts that settle it, or `missing`.
- The upstream ledger, [Upstream bugs](upstream/README.md), holds spec
  gaps as `ST-<n>` entries with `kind: "spec-gap"` (D3). Engine bugs are
  under their project's prefix.

## The value domain

The core needs every value any profile gives, so each value must be at
least as fine as Substrait's. `Value` has a constructor per kind
([D29](decisions.md#d29-a-value-has-its-kind)):
`null | bool | int | float | date | ts | tod | dec | str | list | struct`.

An opaque column has a type the model does not read, such as binary or a
map. It has the kind `Kind.opaque` and holds an image of the engine's value
among these constructors. The plan carries the value and reads nothing
from it ([D67](decisions.md#d67-opaque-columns-a-kind-with-no-operations)).

A double is a `float` code, `-0.0` and the negative NaN among them
(`core/Sverify/Core/FloatFormat.lean`). The reference profile reads these
codes raw, with one zero and one NaN at the identity boundaries through
`canon`. A decimal is its scale and unscaled integer.

| Value | What the core needs | Blocks #444? |
|---|---|---|
| `-0.0` | a code apart from `+0.0`, ordered by `zero_sign` | Yes, before step 2: `Profile.substrait` gives `1.0 / -0.0 = -∞`. Step 1 can land with it. |
| NaN's sign | NaN codes with a sign, ordered by `nan_order` | Yes, before step 2 (Substrait), and for DuckDB's `signbit` ([duckdb-signbit](../engines/duckdb/facts/duckdb-signbit.json)). |
| NaN payloads | not observed by any function sverify models | No: a NaN is one of two codes, by its sign ([D4](decisions.md#d4-nan-payloads)). |
| `fp32` | the `FloatFormat` layer ([PR #558](https://github.com/AlexanderNenninger/sverify/pull/558), #417 stage 1) carries the codes per format; the second instance is #417 stage 3 | No: the core is generic over `FloatFormat` from the start, and every profile refuses `fp32` arithmetic until stage 3 (fact [duckdb-R12](../engines/duckdb/facts/duckdb-R12.json)). |
| Timestamp precisions | `precisionTimestamp` at 0, 3, 6 and 9, a count of units ([#323](https://github.com/AlexanderNenninger/sverify/issues/323)) | No: the value is an `int` already; the precision is the type's. Refused in every profile until #323. |
| Decimal division | `DECIMAL(p, s)` is its unscaled `int`; division needs the YAML's result type and a rounding ([#27](https://github.com/AlexanderNenninger/sverify/issues/27)) | No: refused in every profile until #27. |
| Strings | code points, as now; the size hypothesis (fewer than 2³² characters) is a premise of every theorem, `Profile.substrait`'s included | No. Decided (#336). |
| Lists | fewer than 2⁶² elements by the size hypothesis, in every profile | No. Decided (#5484). |
| Unsigned integers | Substrait's `unsigned_integers.yaml` | No: outside the core until a profile needs them. |

The extra codes go into the `FloatFormat` layer. There is one more code for
`-0.0` and one for the negative NaN, outside the range of the existing
codes. The reference's codes therefore keep their values and their order
lemmas.

`FloatFormat.canon` maps `-0.0` to `+0.0` and the negative NaN to the NaN.
`ONE_ZERO` and `ONE_NAN` apply `canon` at the identity boundaries (D31's
correction, D36). The written plan prints raw values and no canon, since
DuckDB's own identity boundaries read the zeros as one (D31's note of
2026-11-15, #1461). The SQL order of the full set puts `-0.0` right below
`+0.0` and the negative NaN by `nan_order`. That order is the `IEEE`
behaviour of `zero_sign` and `nan_order`.

Step 1b put the codes there (`core/Sverify/Core/FloatFormat.lean`):

- `negNan` is the code negation of NaN, and `negZero` the even code below
  it.
- `key` orders the full set.
- `canon_idem` and `canon_mono` prove `canon` idempotent and
  order-preserving.

`core/Sverify/Core/Float.lean` proves that each operation on doubles
commutes with `canon` on the reference's codes (`lift₂_canon`,
`roundTo_canon`, `fmod_canon`, `finite_canon`). `canon_ofFloat` covers
results built from a native double. Code negation is the one exception: it
sends NaN to `negNan`. `canon_neg` shows that `canon` of the code negation
is the parser's negation, which keeps NaN.

## The Substrait profile

`Profile.substrait.table` (`engines/substrait/Sverify/Substrait/Profile.lean`)
states Substrait's semantics in the format of the reference's and the
engines' tables. It follows the extension YAMLs at `substrait-extensions`
0.106.0 and Substrait's docs:

- An option of the YAMLs is `.asked yaml yaml`. The profile takes the
  plan's first preference among the values the YAML lists for that
  function, or any of them where the plan states none. The YAMLs give no
  defaults, and an omitted option leaves the consumer free to choose.
  Per-function lists narrow the option by group: integer `divide`
  truncates, double `divide` has four `on_division_by_zero` values, and
  `round` has ten roundings.
- Sverify's own options take what Substrait fixes:
  - IEEE 754's two zeros and signed NaNs (`zero_sign`, `nan_kind`);
  - IEEE's `==` and unordered NaN in `cmp`;
  - `sum`'s NULL for no values;
  - `avg` of integers truncating to the declared type;
  - positions counting characters from 1;
  - `MIN % -1` as `0`.
- Every other option is the core's (`loose` over its behaviours), and each
  such gap has an `ST` entry
  ([D3](decisions.md#d3-behaviours-outside-the-yaml)): `nan_creation`
  ([ST-5](upstream/bugs/ST-5.json)), `float_overflow`
  ([ST-9](upstream/bugs/ST-9.json)), the statistical aggregates
  ([ST-3](upstream/bugs/ST-3.json)), NaN in grouping and sorts
  ([ST-4](upstream/bugs/ST-4.json)), and casts
  ([ST-6](upstream/bugs/ST-6.json)).
- A sort key's `UNSPECIFIED` direction leaves the NULL placement open, and
  `CLUSTERED` is the adjacency relation
  ([D6](decisions.md#d6-sort-keys-without-a-null-order)).

`Profile.substrait_le_core` is proved by `decide` on the table. From it,
`Rel.allowed_substrait_core` gives `Allowed_substrait ⊆ Allowed_core` by
`Rel.AllowedP_mono`. Two `decide` checks show the two siblings apart:
neither table is within the other.

`verify(semantics="substrait")` checks an Ibis transformation under
`Profile.substrait`. `substrait-check --contract` with
`"profile": "substrait"` first proves the contract under the reference.
It then runs the transfer check on the transformation (`transferB`, sound
by `Rel.transfer_of_transferB`). The proof holds under Substrait when
Substrait allows only behaviours the reference allows at every option the
plan meets.

When the transfer check fails, no postcondition is proved under Substrait.
The report's `transfer` then names each failing option with both profiles'
behaviours. An integer `+` already fails the check, since Substrait leaves
`overflow` open where the reference raises. No route runs a plan on
Substrait: the profile is one to check under.

The table below lists where the two profiles differ. `substrait-check
--profile-diff` generates it from the tables
(`python -m sverify_dev.profile_diff --write`), and
`tests/test_substrait_profile.py` fails while it is stale. "Any preference"
is a choice that accepts every value the plan states. At `fp.div` the
reference's `NAN` and `INFINITY` answer IEEE division alone; a plan can't
state them.

<!-- substrait-diff:start -->
| Option | Group | Substrait | Reference | Reference's tool |
|---|---|---|---|---|
| `overflow` | all others | `ERROR`, `SILENT`, `SATURATE` | `ERROR` | raise |
| `overflow` | `int.arith` | `ERROR`, `SILENT`, `SATURATE` | `ERROR`, `SILENT`, `SATURATE`; `ERROR` by default | raise |
| `on_division_by_zero` | all others | `ERROR`, `NULL` | `ERROR`, `NULL`; `ERROR` by default | raise |
| `on_division_by_zero` | `fp.div` | `IEEE`, `LIMIT`, `NULL`, `ERROR` | `ERROR`, `IEEE`, `NULL`, `LIMIT`; `ERROR` by default | raise |
| `on_division_by_zero` | `fp.mod` | `IEEE`, `LIMIT`, `NULL`, `ERROR` | `ERROR`, `NULL`; `ERROR` by default | raise |
| `division_type` | all others | `TRUNCATE`, `FLOOR` | `TRUNCATE` | choose |
| `division_type` | `int.div` | `TRUNCATE` | `TRUNCATE`, `FLOOR`; `TRUNCATE` by default | choose |
| `division_type` | `fp.mod` | `TRUNCATE`, `FLOOR` | `TRUNCATE`, `FLOOR`; `TRUNCATE` by default | choose |
| `division_type` | `int.mod` | `TRUNCATE`, `FLOOR` | `TRUNCATE`, `FLOOR`; `TRUNCATE` by default | choose |
| `shift_range` | all others | `ERROR`, `ZERO`, `DROP_BITS` | `DROP_BITS` | raise |
| `decimal_rescale` | all others | `TIE_AWAY_FROM_ZERO`, `TIE_TO_EVEN`, `TRUNCATE` | `TIE_AWAY_FROM_ZERO` | choose |
| `rounding` | all others | `TIE_TO_EVEN`, `TIE_AWAY_FROM_ZERO`, `TRUNCATE`, `CEILING`, `FLOOR` | `TIE_TO_EVEN` | choose |
| `rounding` | `fp.round` | `TIE_TO_EVEN`, `TIE_AWAY_FROM_ZERO`, `TRUNCATE`, `CEILING`, `FLOOR`, `AWAY_FROM_ZERO`, `TIE_DOWN`, `TIE_UP`, `TIE_TOWARDS_ZERO`, `TIE_TO_ODD` | `TIE_AWAY_FROM_ZERO`, `TIE_TO_EVEN`; `TIE_AWAY_FROM_ZERO` by default | choose |
| `on_domain_error` | all others | `NAN`, `ERROR` | `ERROR` | raise |
| `on_domain_error` | `fp.div` | `NAN`, `NULL`, `ERROR` | `ERROR`, `NAN`; `ERROR` by default | raise |
| `on_domain_error` | `fp.log` | `NAN`, `NULL`, `ERROR` | `ERROR` | raise |
| `on_domain_error` | `int.div` | `NULL`, `ERROR` | any preference; `NAN`, `NULL`, `ERROR` by default | raise |
| `on_log_zero` | all others | `NAN`, `ERROR`, `MINUS_INFINITY` | `ERROR` | raise |
| `nan_creation` | all others | `NAN`, `ERROR` | `ERROR` | raise |
| `nan_creation` | `fp.div` | `NAN`, `ERROR` | `ERROR`, `NAN`; `ERROR` by default | raise |
| `zero_sign` | all others | `IEEE` | `ONE_ZERO` | choose |
| `round_zero_sign` | all others | `ANY`, `IEEE`, `POSITIVE` | `ANY` | leave open |
| `pow_one_inf` | all others | `ONE`, `NAN` | `ONE` | choose |
| `nan_equality` | all others | `NAN_IS_NAN`, `NAN_IS_NOT_NAN` | `NAN_IS_NAN` | choose |
| `nan_equality` | `cmp` | `NAN_IS_NOT_NAN` | `NAN_IS_NAN` | choose |
| `nan_order` | all others | `GREATEST`, `UNORDERED`, `IGNORED` | `GREATEST` | choose |
| `nan_order` | `cmp` | `UNORDERED` | `GREATEST` | choose |
| `nan_kind` | all others | `IEEE` | `ONE_NAN` | choose |
| `negative_start` | all others | `WRAP_FROM_END`, `LEFT_OF_BEGINNING`, `ERROR` | `WRAP_FROM_END`, `LEFT_OF_BEGINNING`; `WRAP_FROM_END` by default | choose |
| `zero_start` | all others | `LEFT_OF_BEGINNING`, `AS_FIRST` | `LEFT_OF_BEGINNING` | choose |
| `substring_range` | all others | `COMPUTE` | `ERROR` | raise |
| `non_ascii_text` | all others | `COMPUTE` | `ERROR` | raise |
| `case_mapping` | all others | `COMPUTE` | `ERROR` | raise |
| `case_sensitivity` | all others | `CASE_SENSITIVE`, `CASE_INSENSITIVE`, `CASE_INSENSITIVE_ASCII` | `CASE_SENSITIVE` | choose |
| `char_set` | all others | `UTF8`, `ASCII_ONLY` | `UTF8` | choose |
| `null_handling` | all others | `IGNORE_NULLS`, `ACCEPT_NULLS` | `ACCEPT_NULLS` | choose |
| `date_range` | all others | `ERROR`, `COMPUTE` | `ERROR` | raise |
| `time_interval_months` | all others | `DROP_MONTHS`, `ERROR` | refused | raise |
| `list_null_order` | all others | `NULL`, `GREATEST`, `LEAST` | `NULL` | choose |
| `list_null_order` | `agg.order` | `NULL`, `GREATEST`, `LEAST` | `GREATEST` | choose |
| `list_null_order` | `rel.sort` | `NULL`, `GREATEST`, `LEAST` | `GREATEST` | choose |
| `sum_order` | all others | `ANY`, `SEQUENTIAL`, `PAIRWISE`, `COMPENSATED`, `SCALED_CONSTANT`, `EXACT` | `EXACT` | choose |
| `stat_algo` | all others | `GENERIC`, `WELFORD_CHAN`, `SCHUBERT_GERTZ`, `EXACT` | `EXACT` | choose |
| `window_sum_algo` | all others | `RECOMPUTE`, `TREE`, `RUNNING_ADD`, `SLIDING` | `RECOMPUTE` | choose |
| `stat_degenerate` | all others | `NULL`, `NAN`, `ERROR` | `NULL` | choose |
| `quantile_interp` | all others | `BETWEEN`, `LINEAR`, `LINEAR_DIFF` | `BETWEEN` | leave open |
| `tie_pick` | all others | `ANY_ROW`, `FIRST_READ` | `ANY_ROW` | leave open |
| `null_order` | all others | `NULLS_FIRST`, `NULLS_LAST` | `NULLS_FIRST`, `NULLS_LAST`; `NULLS_LAST` by default | choose |
| `float_to_int` | all others | `TRUNCATE`, `TIE_AWAY_FROM_ZERO`, `TIE_TO_EVEN` | `TRUNCATE` | choose |
| `cast_failure` | all others | `THROW_EXCEPTION`, `RETURN_NULL` | `THROW_EXCEPTION`, `RETURN_NULL`; `THROW_EXCEPTION` by default | raise |
| `distribution` | all others | `SAMPLE`, `POPULATION` | `SAMPLE`, `POPULATION`; `SAMPLE` by default | choose |
| `agg_nulls` | all others | `SKIP`, `KEEP` | `SKIP` | choose |
| `float_overflow` | all others | `ERROR`, `INFINITY` | `ERROR` | raise |
| `float_overflow` | `fp.div` | `ERROR`, `INFINITY` | `ERROR`, `INFINITY`; `ERROR` by default | raise |
<!-- substrait-diff:end -->

Two options are the same in the reference and in `Profile.substrait`, so
the table omits them:

- `string_positions` is `ONE_BASED_CHARS`: characters count from 1, as in
  the YAML.
- `empty_group_aggregates` is `NULL`: a `SUM` or `array_agg` of no values
  is `NULL`, as the YAML's `sum` gives. `sum0` is `0`.

[D42](decisions.md#d42-the-references-value-of-the-options-no-earlier-decision-states)
records the reference's value for each.

### Substrait's test cases

Substrait keeps test cases for its extension functions in
`tests/cases/<area>/*.test` of `substrait-io/substrait`. Each case gives a
call, the options it states, and what it expects: a result, an error, or
anything but an error.

`python -m sverify_dev.substrait_cases` runs every case at v0.106.0, the
extensions `Profile.substrait` reads, through `substrait-check`. Scalar
calls run with `--outcomes` (`Expr.evalP`). Aggregates and windows run
over a `VALUES` with `Rel.eval`. A case that leaves an option of its YAML
open runs once per value the YAML lists, and each run states every option.

The parser accepts a preference only where the reference's behaviour is
that value. So an accepted run gives Substrait's outcome. Beyond that, the
two profiles differ only at sverify's own options (the table above).

Each case gets one of three results:

- It agrees when every accepted run gives its result.
- It is refused when sverify accepts no run, because sverify does not model
  the function, an option value or a type.
- It disagrees otherwise. A case that states an option or a value its YAML
  does not list disagrees before it runs.

The ledger [`upstream/substrait-cases.json`](upstream/substrait-cases.json)
keeps the totals per area and the refusals' reasons with their counts. It
also keeps each disagreement with its triage:

- `profile`: the two profiles differ at an option. These count as refused.
- `model`: a bug of sverify's, with its issue.
- `case`: a wrong test case, with its `ST` entry.
- `gap`: a spec gap, with its `ST` entry.

`tests/test_substrait_cases.py` fails on a disagreement the ledger does not
triage, and on a stale ledger.

Of the 1,317 cases, 631 agree, 625 are refused and 61 disagree. Every
disagreement is a test case at fault, and all are still on Substrait's
`main`:

- wrong expected values for `variance`, `std_dev`, `multiply` and
  `shift_left` ([ST-13](upstream/bugs/ST-13.json));
- `logb`'s arguments in the order opposite to its YAML
  ([ST-14](upstream/bugs/ST-14.json));
- options no YAML defines (`lookaround`, `spaces_only`, `full_unicode`),
  or values their option does not list ([ST-15](upstream/bugs/ST-15.json)).

The replay found four bugs in sverify's parser, fixed along with it:

- `negate` of the least integer of its width folded past the width.
- A list literal argument stopped constant folding with an error.
- `variance` and `std_dev` did not read the `distribution` enum argument of
  their current signatures.
- A date minus an interval, typed as a coarse timestamp, returned a date.

## Translations between profiles

A plan means something only under a profile. So the unit sverify reasons
about is the pair of a plan `r` and a profile `P`. Under `P`, the plan
allows the results `Allowed_P(r)` and may raise on the rows of its raise
set `Raises_P(r)`. Everything that moves a plan is one relation on these
pairs: from a source language to a profile, from the portable profile to an
engine, or within one profile.

### Soundness

`(Q, t)` refines `(P, r)`, written `(Q, t) ⊑ (P, r)`, when on every input

- every result `Q` allows for `t` is one `P` allows for `r`:
  `Allowed_Q(t) ⊆ Allowed_P(r)`, and
- `t` under `Q` raises only where `r` under `P` may:
  `Raises_Q(t) ⊆ Raises_P(r)`.

Refinement up to an observation `o` asks the first condition only up to
`o`: every result `Q` allows for `t` is, up to `o`, one `P` allows for `r`.
Lean states it as `Rel.RefinesUpTo` and `Rel.RefinesPUpTo`, with
`Relation.Equiv o` from
[ObsEquiv.lean](../core/Sverify/Core/ObsEquiv.lean).

- `o = Obs.exact` is the relation above (`Rel.Refines`).
- `o = {rows := .multiset}` forgets the order of rows (`Rel.RefinesBag`,
  `Rel.RefinesP`). That is all an unsorted plan gives against an
  `ORDER BY`.

A translation `T : P → Q` maps plans to plans or refuses them. It is sound
when `(Q, T r) ⊑ (P, r)` for every plan `r` it does not refuse. A theorem
about `Allowed_P(r)`, the kind `verify` proves, then holds of every result
`Q` returns for `T r`. A proof that `r` cannot raise under `P` carries over
too. A refusal is always sound.

The relation covers every move sverify makes:

| Move | As refinement | Today |
|---|---|---|
| A rewrite within a profile | `(P, t) ⊑ (P, r)` up to `o` | `Rel.RefinesUpTo` ([Allowed.lean](../core/Sverify/Core/Allowed.lean)); `optimize` up to the order of rows, for plans without choices (`Rel.optimize_refines`, `Rel.refines_of_same`, `Rel.refines_of_perm`) |
| A narrower profile, the same plan | `(P, r) ⊑ (core, r)` when `P`'s choices are within the core's | step 1c's `Rel.AllowedP_mono` |
| Lowering to an engine | `(E, T_E r) ⊑ (reference, r)`: exactly for DuckDB's lowering, up to an engine row's `q` where the row is `refinesUpTo q` | `Rel.duckdb_refines` (from `Rel.duckdb_shim_allowed` and `Lowering.lowerRel_raises`), `Lowering.lower_correct`, `Rel.guardFree_allowed` |
| Lifting from a source language | `(X, s) ⊑ (P, L s)`: whatever `X` does with `s` is allowed for the lifted plan under `P` | the SQLGlot lift, trusted and tested; `LiftDuckDB`'s entries proved per rule (#242) |
| A round trip | `(Substrait, s) ⊑ (core, read s)` and back | step 2 |

A lift points the other way from a lowering. It over-approximates its
source, so that a theorem about the lifted plan covers what the source
language does. Take a query written in DuckDB's SQL, lifted, checked under
the reference and lowered to Polars. It is the chain
`(Polars, T_Polars (L s)) ⊑ (reference, L s) ⊒ (DuckDB, s)`. The proof is
about the middle, and it covers both ends.

### Composition

`⊑` is reflexive and transitive, because both of its parts are inclusions.
So the identity is a sound translation, and sound translations compose, as
CompCert's passes do ([Prior work](prior-work.md#refinement-of-programs)).
If `T : P → Q` and `U : Q → R` are sound, so is `U ∘ T : P → R`.

Sverify uses composition along one path, from the portable profile to an engine:
a lift, the checked plan, then the engine's translation. Each step is sound
on its own. The translation switch of #444 (step 5) then needs nothing new
per query. The query's proof is about `(reference, r)`, and each engine's
translation is proved once.

### Which plans run on an engine

Profiles are siblings under the core. Sverify has no translations between
them, and so no shims for them either. A plan runs on the engine `E` in one
of three ways:

1. Proved under `Profile.E`: the plan runs natively.
2. Proved under the reference: the plan runs through the translation from
   the reference to `E`. That translation's realizability row is proved
   once per engine, so it costs a plan nothing.
3. Proved under another profile `P`, with a proof that transfers to
   `Profile.E` by the option-wise check. The check asks that `E`'s choices
   are within `P`'s for every option the proof depends on (the option
   dependency report, step 3c). By monotonicity (`Rel.AllowedP_mono`,
   applied per option), the proof then holds under `Profile.E` as it is.
   The check is a table lookup and needs no new proof.

Otherwise the checker runs again, under `Profile.E` or the reference. The
rerun is automatic and costs checker time. Where it fails, the plan is
refused on `E`. A proof under the core holds under every profile by
monotonicity, but few plans verify there ([Terminology](#terminology)).
Translations are linear in the number of engines: one per engine, from the
reference.

For the second way, the theorem is `Engine.contract_sound`
(`engines/Sverify/Engines/Sound.lean`). It holds under the engine's side
condition:

- `Engine.NoRaiseSide` for DuckDB;
- `Engine.GuardFreeSide` for Polars and Spark;
- none for the reference.

Under that condition, the rows the engine's model computes for the
translated plan are a result the reference allows (`Engine.Sound`), and
the contract holds on them. The model is DuckDB's, Polars's, Spark's or the
reference's.

The engine's actual output rests on two things: D16's claim
(`Engine.Runs`), and the transfer check from the engine's table to the
reference's (`Engine.contract_sound_runs`). Both are about the table alone
(`ProfileTable.Runs`), so they also cover an engine without a Lean model. The transfer check fails today
in these places
([#900](https://github.com/AlexanderNenninger/sverify/issues/900), PR 3):

- `sum_order`, `stat_algo`, `quantile_interp` and `zero_sign`, on every
  engine;
- `null_order` without a preference, on Polars and Spark;
- integer overflow, on Polars.

For those plans, `Engine.contract_sound_runs_near` takes
`Rel.FloatOpenSafeP` over the engine's table. #929's bound owes that
condition for a double `SUM` and `AVG`.

### Obligations, option by option

The core is compositional. Replacing a call or an operator by one that
refines it refines the plan (`Rel.AllowedP_congr`, step 1c). That theorem
is the profile form of today's `Rel.evalI_mapExprs` and `Expr.Exact`.

Take a translation that keeps the plan's shape and changes calls and
operators one at a time. It is sound when each change is, and each change
is about the options of one group. The table below covers two profiles `P`
and `Q`, a group and one of its options, with `p = P.allows` and
`q = Q.allows` for the plan's preferences:

| Case | Realization | Example |
|---|---|---|
| `q ⊆ p` | native: the call as it is | `overflow`, reference to DuckDB: both `ERROR` |
| `q ⊄ p`, and a shim in `Q` gives a subset of `p` | a shim, with its cost | `overflow: SILENT` to DuckDB: wrap in `HUGEINT` |
| `q ⊄ p` only on inputs a precondition excludes | a precondition: proved, or listed in `Report.assumed` and checked on the data | the reference's error-side options to any engine: `nan_creation` (raise) to DuckDB (`NAN`) is sound on the inputs a plan proved to never raise reaches; `zero_sign` and `nan_kind`, Substrait (`IEEE`) to the reference: sound on inputs without `-0.0` or a negative NaN |
| none of these | refused | `FLOOR` modulus anywhere today |

From the reference to an engine, the third case covers every error-side
option ([What strictness buys](#what-strictness-buys)). The reference
raises there, so its raise set is the precondition, and a plan proved to
never raise discharges it. The guard that raises (`UnFn.raise`) is needed
only where the precondition is checked on the data. The second case is left
for the value choices.

`obligations P Q` lists, for every group and option, which case holds and
which shim or precondition discharges it. Sverify translates from the
reference only ([Which plans run on an engine](#which-plans-run-on-an-engine)),
so `P` is the reference wherever a shim is written. For other pairs, only
the first case, `q ⊆ p`, is used, as the option-wise transfer check.

`obligations P Q` is generated from `P`'s and `Q`'s choices rows and the
shim table, so it stays current with the facts. Two of its instances are
tables on this page:

- `obligations reference E` is the
  [realizability table](#the-realizability-table) for the engine `E`.
- `obligations substrait reference` is step 2's diff between Substrait and
  the reference.

The per-option view has two limits:

- A shim's own calls must be native in `Q`, or be discharged in turn. The
  generator checks this, and a shim that needs a refused behaviour makes
  its row refused.
- Relational options act on whole operators:
  - `null_order` is discharged by writing the sort key's NULL placement.
  - `tie_order` and `tie_pick` are discharged natively, since any engine's
    pick is one the reference allows. A plan that must be determined needs
    a total order or a refusal instead
    ([D24](decisions.md#d24-tie-order-is-open-and-determinism-is-proved)).
  - `sum_order` is native when `P` allows any order and `Q` fixes one. The
    converse needs an ordered aggregation (`Dialect.float_sum`), at the
    cost of a sort.

### A worked example: NULL order

A sort key's NULL placement shows each case of the table. Take a plan with
`ORDER BY x` whose key's direction is `UNSPECIFIED`.

- Under `Profile.substrait`, `null_order` is open: `p` is both placements.
  Every engine fixes one, so `q ⊆ p`. The plan translates to any engine
  natively, with no shim and whatever the engine's default.
- Under the reference, `p` is `NULLS_LAST` (D8). DuckDB's default is the
  same (F2), so the key is native there. An engine whose default differs
  needs the shim: the SQL states `NULLS LAST`, which costs nothing at run
  time.
- A key that states `NULLS_FIRST` has `p = {NULLS_FIRST}` under every
  profile. On DuckDB, `q` is `NULLS_LAST` by default, so the key needs the
  shim: the written SQL says `NULLS FIRST`. The writers do this for every
  key today, so DuckDB realizes every placement.
- A `CLUSTERED` key allows any order with equal keys adjacent, `-0.0` and
  `0.0` among them (`ValidCmp`), under the reference as under Substrait. An
  engine without clustering realizes it by
  sorting on the keys: a sorted order is clustered, at the cost of a sort.

A window's sort and a measure's sort (`string_agg`, `first`, … with an
`ORDER BY`) read `null_order` as an `ORDER BY` does. `Rel.reads` lists
`null_order` for them (`NullsSortedP`, ruling 289 N1). A clustered key
keeps its direction there, as the reference has it.

Every other relational option a plan reads takes the reference's behaviour
in `Rel.AllowedP`. These options are a key's `zero_sign` and
`nan_equality`. So an engine's table must be
within the reference for them. `ProfileTable.unmodelled` lists where an
engine's table is not, and each engine's registry entry states that list
(`--options`' `unmodelled`). The list is empty on DuckDB, Polars and Spark.
Where a plan reads an option on the list, the report leaves it open. The
exception is an option only doubles are in the scope of (`zero_sign`,
`nan_order`, `nan_equality`), where nothing in the plan that reads it, a call
or a key, may meet a double: the report then gives it the basis `no double`
(`Absorbers.unmodelledBasis`).
Polars's `zero_sign` at keys left the list once probed
(`polars-join-float-keys`,
[#2539](https://github.com/AlexanderNenninger/sverify/issues/2539)).

`obligations reference duckdb` holds the last three cases of the example,
generated from the `null_order` and `clustered` rows of the two profiles.
The first case is the option-wise transfer check from `Profile.substrait`
to DuckDB's profile: `q ⊆ p`, so the proof holds there with no shim.

### Proved once, or checked per plan

There are two ways to know a translation is sound:

- Prove the translator once. Sverify does this per table entry:
  - The lowering search (`LoweringSearch.lean`, #241) finds a template for
    each function and proves it.
  - `Lowering.lower_correct` proves that a lowering with proved entries is
    sound.
  - CI checks the generated modules.

  The lift (`LiftDuckDB`) follows the same pattern. Composition is then a
  theorem proved once, and no plan pays for a proof at run time.
- Check each translated plan: given `r` and `T r`, prove
  `(Q, T r) ⊑ (P, r)` for that plan alone. This covers translators sverify
  did not write, such as another producer's Substrait plan of the same
  query, or an engine's own optimized plan.

Both approaches are established
([Prior work](prior-work.md#translation-validation)). CompCert proves most
passes and validates register allocation per run, and Alive2 validates LLVM
per function.

Sverify proves translators once, entry by entry, as today. It checks single
plans only for translations it does not own
([D7](decisions.md#d7-per-plan-checks)). Such a plan is checked through the
lift: the same refinement checker proves that `lift(write(T r))` refines
`r`. Both approaches need `obligations P Q`, as the entries to prove or the
conditions to check.

### What a proof under the reference guarantees

Take a plan proved under the reference, `requires R ⇒ ensures E`. The plan
keeps `E` on every engine with a sound translation, and along every chain
of them. It also keeps `E` for every choice the reference leaves open:
ties, order-free `FIRST`, clustered groups.

The proof does not carry to the core or to `Profile.substrait`, which
allow results the reference does not. A Substrait consumer gets `E` only
through a translation that shims the choices `E` needs. Refinement keeps
properties of every outcome, and "the plan returns some row" is not such a
property.
[#444's comment on translations](https://github.com/AlexanderNenninger/sverify/issues/444#issuecomment-6630983452)
sets this out.

Beyond `E`, the proof has five goals:

1. No error, given the checked preconditions. Where the inferred bounds
   prove a precondition, the plan cannot raise. Where a precondition is
   checked on the data, the error moves to the input boundary. A bad batch
   is refused before anything runs, with the violated precondition as the
   message, and no refresh fails halfway.
2. No new non-finite values. A NaN or `±∞` from the inputs stays allowed,
   as `semantics="duckdb"` models them, and the plan creates none the
   inputs did not hold. With #85's bounds, every floating result has a
   usable error bound.

   The reference raises in two places. One is where an operation would
   create a NaN, on a zero divisor
   ([No operation creates a NaN](portable-semantics.md#floating-point)).
   The other is where an operation on finite doubles overflows to `±∞`:
   `exp(1000)`, `1e308 * 10`, a `SUM` of large values
   ([No operation creates `±∞`](portable-semantics.md#floating-point),
   [#575](https://github.com/AlexanderNenninger/sverify/issues/575)).

   Verification rules the overflow out by an inferred precondition, as it
   does a `SUM`'s overflow. Where the bounds suffice, the precondition is
   proved from them: a `SUM` or `AVG` of values within `2⁴⁰⁰` over at most
   `2³²` rows. Otherwise it is listed in `Report.assumed` and checked on
   the data (`Issue.infinite`, `Rel.noIssue_of_assumedHold`). `Rel.eval`
   keeps the IEEE `±∞` on the rows the precondition excludes, so the lift
   states DuckDB's result exactly.
3. A result determined up to row order. Leaving an option open is the
   third tool beside raising and choosing a value. It costs no shim, and
   the contract must not tell the open choices apart (#568's invariance
   under an observation `q`). A proof that the output is fixed up to row
   order makes reruns, incremental refreshes and idempotent sink epochs
   reproducible. Where the proof fails, it names the place, such as a
   `LIMIT` without `ORDER BY`.
4. Explicit intent overrides strictness. Options the plan states
   (`TRY_CAST`, `NULLS FIRST`, a rounding mode, flooring division) are
   honoured at their shim cost. Strictness applies to the defaults and to
   what Substrait leaves unspecified.
5. Minimal shimming is a measure the proof does not carry. The measure is
   the [realizability table](#the-realizability-table)'s shim count per
   engine, which shows the cost of each new choice of the reference.

The stricter the reference, the more preconditions a plan must prove or
check on the data. For each strict choice, the test is whether its
precondition is usually provable from the bounds or cheap to check. Where
it is neither, the reference picks a value or leaves the option open.

A plan often needs less than all of the reference. The weakest set of
constraints under which the plan still verifies names the choices its
proof uses, say `nan_order = GREATEST` and `null_order = NULLS_LAST`. The
shims an engine's translation needs for that plan are the obligations of
those options alone. So a plan pays for the choices it uses. The option
dependency report (step 3c) computes the set, and guard elimination (#83)
drops the shims the inferred bounds rule out.

### The default observation

Where `ensures` names no observation, a result's consumer observes
`PLAN_BOUND` (`sverify.observation`, `Report.lenses`). It reads the rows and
a list's elements as multisets, doubles within the plan's bound, `-0.0` and
`0.0` as one value and every NaN as one, and everything else exactly. The
table gives each component with its default and the reason (#1285):

| Component | Default | Why |
|---|---|---|
| `rows` | `multiset` | SQL gives no order without an `ORDER BY`, so the order of rows is never observed. An `ORDER BY` in the plan does not raise the level: `sequence` is the contract's own request, and the checker proves it only for a result sorted on columns that contain a key of the sort's input (`sequence_determined`, `check_sequence_determined_sound`); a sort on a non-key leaves its ties open, and a run that needs the sequence refuses it. |
| `elements` | `multiset` | The order of a list's elements is never observed, as the order of rows is not: SQL gives none without an `ORDER BY`. It counts with `elements="sequence"`, and an `ORDER BY` inside the aggregate is what makes it determined there; it does not raise the level ([#1285](https://github.com/AlexanderNenninger/sverify/issues/1285)). An unordered `collect` is then no tie place once the checker reads it. An unordered `string_agg` is one at every level, since its value is a string. |
| `floats` | `plan` | Doubles are equal within the bound the checker computes for the plan (the bound `report.lenses` prints, [Float error bounds](float-bounds.md)), since engines sum in their own order. A column with no bound is exact. |
| `zeros` | `canon` | `-0.0` equals `0.0` and every NaN equals every other, as the doubles' bound already reads them ([D48](decisions.md#d48-a-result-is-determined-up-to-the-classes-its-observation-reads)); `zeros="exact"` observes the signs, which an engine may pick at an open place (D47 rule 1, as amended): a rerun there is refused unless a tie-down above the place fixes the member (ruling 301, [#2785](https://github.com/AlexanderNenninger/sverify/issues/2785)). |
| `timestamps` | `ns` | Every digit. The reference's timestamps are microseconds and DuckDB and Polars hold at least that; Spark drops the digits past the sixth without an error ([`spark-timestamp-precision`](../engines/spark/facts/spark-timestamp-precision.json)), which a coarser default would hide. |
| `strings` | `exact` | A difference in non-ASCII text is observed. The reference raises where `UPPER`, `LOWER` and the regular expression classes differ on non-ASCII text ([D51](decisions.md#d51-case-mapping-has-the-value-the-engines-agree-on)); ignoring it is a choice for the contract, the levels of `strings` ([What the string levels hide](#what-the-string-levels-hide)). |
| `decimals` | `exact` | The scale of a decimal is part of its type, and `decimal_rescale` pins it on every engine ([`polars-decimal-arith`](../engines/polars/facts/polars-decimal-arith.json), [`spark-decimal-arith`](../engines/spark/facts/spark-decimal-arith.json)). |
| `errors` | `exact` | A proved plan raises nowhere, and a plan proved with checks stops at the check that fails with its message, so no result compares errors. On an input where the reference raises, an unproved run does what its engine's facts record at the probed version, and no theorem covers it. |

A contract that names an observation (`sv.equivalent`) leaves each
component it does not name exact, `floats` included, except `rows`, which
stays `multiset` (`sverify.observation.equivalent`). The order of rows is
observed only where the contract asks for `rows="sequence"`.

### What the string levels hide

`strings` takes four levels. Each level is a key of the string alone, so
each equality is an equivalence, and each level coarsens the one before
(`StringObs`, `ObsCtx.WF.str_mono`):

| Level | Two strings are equal when their keys are | Hides |
|---|---|---|
| `exact` | the strings | nothing |
| `nfc` | `NFC(s)` | canonically equivalent spellings (`é` as one code point or two) |
| `casefold` | `NFD(casefold(NFD(s)))`, Unicode's canonical caseless match (Unicode D145) | case, including `ß` and `SS` |
| `ascii` | the code points below U+0080 of `NFKD(casefold(NFKD(casefold(NFD(s)))))`, the compatibility caseless match (Unicode D146) | case, width and ligature variants, and every code point without an ASCII decomposition |

The `ascii` level drops what it cannot decompose: `søren` equals `sren`,
and two strings in a non-Latin script equal each other. A contract names
`ascii` as an opt-in lens for plans whose non-ASCII text engines treat
differently (case mapping,
[D51](decisions.md#d51-case-mapping-has-the-value-the-engines-agree-on)).
The default stays `exact`.

A postcondition that reads a string column (an equality, a length, an
order) is marked as reading what the observation ignores. The level is not
yet used to lift a refusal: the reference still raises where `UPPER` and
`LOWER` differ on non-ASCII text.

The keys follow the running Python's `unicodedata.unidata_version`, so
they can differ for code points assigned after Unicode 15.0.
`tests/test_observation.py` checks the scalars D51 records as different:
every engine's `UPPER` and `LOWER` value of each has one `ascii` key.

### Engine profiles and the Polars example

[Engine profiles](engine-profiles.md) holds
[the Polars example](engine-profiles.md#the-polars-example), which counts
the shims for one engine. It also describes Polars and Spark as profiles
([Polars](engine-profiles.md#polars-as-a-profile),
[Spark](engine-profiles.md#spark-as-a-profile)).

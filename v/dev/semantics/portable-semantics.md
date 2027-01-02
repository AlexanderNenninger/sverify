# Portable semantics

<style>
main table, main .gd-table-scroll > table {
  table-layout: fixed; width: 100% !important; min-width: 0; font-size: 0.85rem;
}
main table th, main table td {
  overflow-wrap: anywhere; white-space: normal; vertical-align: top;
}
main table code { white-space: normal; }
main :not(pre) > code { font-size: 0.875em !important; line-height: inherit; }
main section.level2 {
  border-top: 1px solid var(--bs-border-color, #dee2e6);
  margin-top: 2.25rem; padding-top: 0.75rem;
}
</style>

Sverify proves every plan under the portable semantics, `semantics="portable"`, the default. For each construct, it gives the value a proved plan computes, the inputs where it raises, and the choices it leaves to the engine. Each function, type and option has its entry below.

The portable semantics is one profile of the core, which leaves open every point where engines or Substrait differ. In Lean the portable profile is `Profile.reference`. [Terminology](https://github.com/AlexanderNenninger/sverify/blob/main/docs/core-semantics.md#terminology) defines the core, the profiles and the engines, and [What a result rests on](../design/trusted-base.md) says what a result rests on. Every engine's row of the [realizability table](https://github.com/AlexanderNenninger/sverify/blob/main/docs/core-semantics.md#the-realizability-table) is that engine's difference from the portable semantics.


# Conventions

- In the status columns, ✓ means the row holds on [main](../reference/cli.main.md#sverify.cli.main). A row that holds "on DuckDB" runs there only. The other engines refuse it until their lowerings exist ([open coverage issues](https://github.com/AlexanderNenninger/sverify/issues?q=is%3Aopen+label%3Acoverage)). Refused means sverify refuses the construct on every engine, and Not yet means it is not modelled yet.
- DuckDB-defined means the row follows DuckDB's definition, and it runs on DuckDB only until a second engine decides the value.
- Where these entries and the code disagree, the code is what [verify](../reference/verify.md#sverify.verify) proves, and the entry has a bug.
- [Options](#options) gives each option's value, and [Open choices](#open-choices) the options the portable semantics leaves open. The [decision log](https://github.com/AlexanderNenninger/sverify/blob/main/docs/decisions.md) gives the reason behind each choice, for contributors.


# Allowed results

The portable semantics is a relation: for each input it allows a set of results (`Rel.Allowed`, `core/Sverify/Core/Allowed.lean`). An engine runs a plan correctly when, on every input, it returns an allowed result or raises only where the portable semantics may raise. Resource errors, such as running out of memory, are excluded. Today a Lean theorem proves partial correctness: an allowed result or an error (`Rel.duckdb_shim_sound`). For a plan proved never to raise, partial correctness is full correctness (`Rel.duckdb_sound`). `Rel.eval` (`core/Sverify/Core/Rel.lean`) defines the portable semantics and computes one allowed result, a witness (`Rel.eval_allowed`), and [verify](../reference/verify.md#sverify.verify) proves its theorems through it.

The set holds more than one result only where the portable semantics leaves a choice to the engine ([Open choices](#open-choices)). A plan without these choices (`Rel.detPlan`) allows only `Rel.eval`'s rows, in any order (`Rel.allowed_perm_eval`). So a theorem about `Rel.eval`'s rows holds of every allowed result. Where a plan leaves ties open, the contract checker proves its postconditions and keys over every order ([Tie order and determinism](#tie-order-and-determinism)).

The portable semantics models no engine, DuckDB included ([Terminology](https://github.com/AlexanderNenninger/sverify/blob/main/docs/core-semantics.md#terminology)). Where engines disagree on an edge case it raises, so a proved plan never reaches that case. Each engine's facts (`engines/<engine>/facts/`) state which behaviours the engine has natively, which need a shim (a guard, a cast, a `CASE`), and which the translation refuses. Lean proves the shims against the portable semantics, and tests check that each engine matches its profile ([Profiles and shims in Lean](../design/engine-profiles.md#profiles-and-shims-in-lean)).


# Principles

The portable semantics follows four principles:

| \# | Principle | What it means in practice |
|----|----|----|
| 1 | Follows Substrait, options included. | A function means what its extension YAML says. An option set in the plan is part of its meaning. Where the portable semantics overrides Substrait, it says so, with the reason ([Overrides](#overrides)). |
| 2 | The least surprising choice where Substrait is silent, with its reason. | An option the plan omits, or behaviour the spec leaves open, gets one choice, written down below with the reason. |
| 3 | Every engine can follow it with reasonable effort. | Types keep their declared widths (`i8`…`i64`); there are no unbounded integers. Every choice has a reasonable shim or translation on each engine sverify supports, DuckDB, Polars, Spark and Snowflake ([the engines](stability.md#engines)), one that can be built and run. |
| 4 | Keeps optimizations provable. | Filter pushdown, reordering, sharding and incremental maintenance stay provable. A rewrite refines the plan (`Rel.Refines`): it may narrow the set of allowed results, never widen it. This is why an error means "may raise" ([Errors](#errors)). |


# Overrides

Where the portable semantics departs from Substrait, and why:

| Override | What the portable semantics does | Why |
|----|----|----|
| One zero at identity boundaries | Values stay IEEE's, `-0.0` included, and arithmetic gives IEEE's signed zeros. Where rows are compared or grouped (`=`, `<`, `ORDER BY`, the keys of `GROUP BY`, `DISTINCT`, joins and window partitions), `-0.0` and `0.0` are one value. | SQL users expect `-0.0 = 0.0`, and DuckDB, Polars and Spark normalise the zeros exactly there ([duckdb-R14](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-R14.json), [spark-zero-sign](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-zero-sign.json)). Substrait leaves the grouping and order of `-0.0` unspecified. |
| One NaN | One NaN, equal to itself and greater than every number, `+∞` included. | DuckDB, Polars and Spark compare, group and sort NaN this way (`nan_equality` `NAN_IS_NAN`, `nan_order` `GREATEST` in their tables); IEEE's NaN, unequal to itself, would split `GROUP BY` and `DISTINCT` and drop rows from joins. |
| The size hypothesis | Every string has fewer than 2³² characters (`Text.sizeCap`), every list fewer than 2⁶² elements (`Text.listCap`), every relation a window reads fewer than 2⁶² rows, and every relation an aggregate reads fewer than 2⁶³ rows (`Rel.Small`). | Substrait's types are unbounded; DuckDB's strings hold fewer than 2³² bytes; a list holds at most 2³⁷ elements on DuckDB ([exec-size-limits](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-exec-size-limits.json)) and fewer than 2³¹ on Spark ([exec-size-limits](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-exec-size-limits.json)), and Polars stops at 2³² where it builds a list ([exec-size-limits](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-exec-size-limits.json)); no machine's memory holds 2⁶² rows, `COUNT(*)` is a 64-bit integer in the portable semantics and in every engine, and the range analysis needs a bound for `CHARACTER_LENGTH`, `strpos`, [cardinality](../reference/sql.Dialect.md#sverify.sql.Dialect.cardinality), `list_position`, `ROW_NUMBER` and `SUM`. |

Engine quirks belong in the profiles, and the portable semantics has none. While sverify is on 0.x, a change to the portable semantics ships in a minor version bump. A `docs/changelog.d/` fragment says what changed ([changing the portable semantics](https://github.com/AlexanderNenninger/sverify/blob/main/docs/decisions.md#d17-changing-the-reference)).


# Open choices

The portable semantics leaves a choice to the engine at these options, and allows every value an option admits. Sverify proves a contract for every allowed result, so a proved postcondition holds whichever value the engine picks.

| Option | What is open | What the portable semantics allows |
|----|----|----|
| `tie_order` | the order of rows that tie in an `ORDER BY` or a window's order, and of the values `STRING_AGG` and [collect](../reference/sql.Dialect.md#sverify.sql.Dialect.collect) gather | any order |
| `tie_pick` | the row `FIRST`, `LAST`, `ARG_MIN`, `ARG_MAX`, `any_value` and `MODE` take among ties | any row of the tie |
| `stat_algo`, in an engine | a statistical aggregate's value (`VARIANCE`, `STDDEV`, `COVAR_*`, `CORR`) | the portable profile's own value is the exact moments rounded once; an engine's is any value with the generic properties (`StatProps`, [Statistical aggregates](#statistical-aggregates)) |
| `quantile_interp` | the value `QUANTILE_CONT` interpolates between neighbours | any double between them; Polars and Spark (`LINEAR_DIFF`, `lo + (hi − lo)·w`) also give NaN with a `-∞` lower neighbour and `+∞` where `hi − lo` overflows (`[-1e308, 1e308]`), and take the neighbours of their double position `(n − 1)·q` (`contNeighboursD`) |
| `round_zero_sign` | which zero `round` and `ceil` give a negative value that rounds to zero | either |
| one zero, one NaN | which member of its class a value takes: `-0.0` or `0.0`, and which NaN; `round_zero_sign` and the sign of a NaN are two places an operation picks one | any member of the class ([equivalence classes](#equivalence-classes)) |
| the sign of a NaN | the sign of a NaN an operation produces (under a profile that lets one be created) | either |

Every other option has one value in the portable semantics, listed in [Options](#options). `sum_order` and `stat_algo` are among them, both `EXACT` in the portable semantics ([D25](https://github.com/AlexanderNenninger/sverify/blob/main/docs/decisions.md#d25-float-aggregates-are-correctly-rounded-exact-sums), [D30](https://github.com/AlexanderNenninger/sverify/blob/main/docs/decisions.md#d30-statistical-aggregates-are-correctly-rounded-exact-moments)). The engines' own orders and algorithms stay bounded choices of the engines ([D35](https://github.com/AlexanderNenninger/sverify/blob/main/docs/decisions.md#d35-engine-summation-orders-are-bounded-sets)). Where an engine's pick is one the portable semantics allows, the engine runs the plan natively at that option. Elsewhere its result is within the plan's bound of an allowed one, or the plan is refused there ([Verifying: the two paths](../design/verifying.md)).


## Tie order and determinism

Rows that tie come in any order: in a sort or a window's order, the rows a `FETCH` or `LIMIT` takes, and the rows `FIRST`, `STRING_AGG` and `MODE` take where their order ties. A `FETCH` or `LIMIT` takes the first rows of any order the plan allows, and a window or ordered aggregate sees ties in any order. The contract checker proves postconditions and keys for every order (`Rel.OrderAllowed`, `contract_sound_all`, `Rel.keys_sound_all`), in `core/Sverify/Core/OrderAllowed.lean` and `analysis/Sverify/Analysis/Contracts.lean`.

`Rel.eval` fixes one of the allowed orders: a stable sort, with rows in the order the model holds them, and the rows of a `fetch` in list order.

`Report.deterministic` is true when every result the portable semantics allows is `Rel.eval`'s, up to row order and up to the member of each class of doubles (`Rel.detClass`, `check_class_determined_sound`, [D48](https://github.com/AlexanderNenninger/sverify/blob/main/docs/decisions.md#d48-a-result-is-determined-up-to-the-classes-its-observation-reads)). Which member of a class a `DISTINCT`, a group key, `MIN`, `MAX`, `MODE` or `QUANTILE_DISC` keeps ([D31](https://github.com/AlexanderNenninger/sverify/blob/main/docs/decisions.md#d31-double-arithmetic-is-exact-rounded-once), [D45](https://github.com/AlexanderNenninger/sverify/blob/main/docs/decisions.md#d45-quantile_disc-picks-a-member-of-a-class-as-min-and-max-do)) leaves it true. `Report.deterministic` is false where:

- rows may tie in the order of a window, of `FIRST`, `LAST`, `STRING_AGG` or `MODE`, or of a `FETCH`;
- an expression reads a picked double and can tell the members apart (`atan2`);
- the portable semantics leaves a value open (the median of doubles);
- an aggregate is not proved a function of its values.

`str(report)` names each place (`classIn_eq_nil`), and `Report.ties` gives the keys that would close the ties. A report's [deterministic](../reference/types.Route.md#sverify.types.Route.deterministic) says whether the plan's sort keys and window orders are total on the input's keys. An observation that reads the members of a class asks for the exact level, where every result is `Rel.eval`'s up to row order (`Rel.detPlan`, `check_deterministic_sound`).

Some orders need no key. `RANK`, `DENSE_RANK`, `PERCENT_RANK` and `CUME_DIST` over the window's own order give tied rows the same value in every arrangement (`window_tieFree`). An order-free aggregate (`MIN`, `MAX`, `SUM`, `AVG`, the variances) needs none over the whole partition, or over a `RANGE` frame, SQL's default frame under an `ORDER BY`. A `RANGE` frame picks rows by their sort keys' values, so tied rows share it. An inner join's or a filter's condition may equate a pair of columns, and a key on one column of the pair is a key on the other (`KeyOn.eqVariants`). So a key breaks ties through a join from either side.

A CTE the query reads twice, and each grouping set of a `ROLLUP`, `CUBE` or `GROUPING SETS`, are separate reads of their input, and each read may order its ties on its own. Where that input leaves ties open, such as a `LIMIT` over tied rows, `Report.deterministic` is false, also for a result that relates the two reads, such as a self-join of the CTE. A sort key that makes the input's order total, such as the key column added to its `ORDER BY`, closes the choice (`test_reads_of_an_input_with_ties_choose_separately` in `python/tests/test_sql_lift_relations.py`).

Under the default `rows="multiset"`, ties in a sort, window or `LIMIT` are left to the engine, whose pick the portable semantics allows. Under `rows="sequence"` the writers refuse a window over ties ([RouteError](../reference/errors.RouteError.md#sverify.errors.RouteError) on DuckDB and Spark, [UnsupportedError](../reference/errors.UnsupportedError.md#sverify.errors.UnsupportedError) on Snowflake, whose tables have no row order), and on Snowflake a report whose [deterministic](../reference/types.Route.md#sverify.types.Route.deterministic) is True lifts the refusal ([Report.to_sql](../reference/Report.to_sql.md#sverify.Report.to_sql)).

The checker proves a plan's determinism, and no profile states it. A rerun gives the same rows where the run asks for it, with `run(reproducible=sv.equivalent())` or a sink's `reproducible=`. Engines read tables in an order of their own, so the plan's order must then be total, by a tie-break key or a uniqueness precondition. A plan without one is refused for that requirement.


## Equivalence classes

Some sets of values are one value to the portable semantics, and an engine may return any member. Each such set is a class:

- a zero: `0.0` and `-0.0`;
- a NaN: every NaN, of either sign and any payload;
- a list, struct or row whose parts are members of their parts' classes;
- the rows a `LIMIT` or `FETCH` takes where the order ties: any rows the order allows ([tie order](#tie-order-and-determinism)).

Wherever a value occurs, a scalar function's result included, an engine may return any member of the value's class. Sverify proves each postcondition for every member (`check_class_determined_sound`, [D48](https://github.com/AlexanderNenninger/sverify/blob/main/docs/decisions.md#d48-a-result-is-determined-up-to-the-classes-its-observation-reads)). Where a zero's sign would decide a result's class, the portable semantics raises: `atan2` of a zero and a zero or negative `x` ([Floating point](#floating-point)). `signbit`, which reads the sign, runs on DuckDB only. Doubles within a tolerance, a decimal at two scales and strings equal up to case are not classes. Lenses read those ([lenses](../examples/how-to-engines-and-sql.md#routes-classes-and-profiles)).

`Rel.eval` computes one member, IEEE's, as the model's witness. The promise is the class ([D47](https://github.com/AlexanderNenninger/sverify/blob/main/docs/decisions.md#d47-raise-value-or-open-where-engines-differ)), and an engine's rerun may return another member. A plan gives the same bits on every run where it fixes the member. A double literal keeps its member, and a `CASE` returns its branch's value unchanged on DuckDB, Polars and Spark ([duckdb-literal-sign](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-literal-sign.json), [polars-literal-sign](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-literal-sign.json), [spark-literal-sign](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-literal-sign.json)). [Fixing a member](../examples/how-to-engines-and-sql.md#fixing-a-zeros-or-a-nans-member) shows the projection.


# Options

Each row is one option. The ids in the first column are the names the tables below use. The other columns are:

- Core: the set of behaviours the core allows.
- Substrait: what the extension YAMLs at `v0.106.0` list, none with a default. That version is the `substrait-extensions` package `uv.lock` pins.
- Portable: the portable profile's choice.
- DuckDB: DuckDB 2.0 under its default settings, with the fact that records it.


## Integers and decimals

| Option | Core | Substrait | Portable | DuckDB |
|----|----|----|----|----|
| `overflow` (`+ - ×`, negate) | [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR), `SILENT`, `SATURATE` | the three | [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR) at the declared width; `SILENT`/`SATURATE` when the plan asks | [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR) native; `SILENT`/`SATURATE` shimmed in `HUGEINT` ([R1](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-R1.json), [R15-int-arith](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-R15-int-arith.json)) |
| `overflow` ([abs](../reference/types.Within.md#sverify.types.Within.abs), `divide` at `MIN / -1`) | [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR), `SILENT`, `SATURATE` | the three | [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR) | [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR) native ([R1-min](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-R1-min.json)) |
| `overflow` (`sum`, integer and decimal) | [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR), `SILENT`, `SATURATE` | the three | [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR), an inferred precondition checked on the data | a `HUGEINT` sum, never past 64 bits; the written plan casts back and raises ([R6](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-R6.json)) |
| `on_division_by_zero` (integers) | [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR), `NULL` | the two | [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR); `NULL` when asked | [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR) native; `NULL` with `error_on_division_by_zero` off ([R2](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-R2.json), [R15-int-divide](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-R15-int-divide.json)) |
| `division_type` (`modulus`) | `TRUNCATE`, `FLOOR` | the two | `TRUNCATE` by default; `FLOOR` when the plan asks (integers, doubles: [D41](https://github.com/AlexanderNenninger/sverify/blob/main/docs/decisions.md#d41-modulus-of-doubles-accepts-division_type-floor)) | `TRUNCATE` native ([R3](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-R3.json)) |
| `min_mod_neg_one` (sverify's: `MIN % -1`) | `0`, raise | not an option: the remainder, `0`, fits | `0` | raises, written out ([R15-int-modulus](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-R15-int-modulus.json)) |
| `shift_range` (sverify's: `<<`, `>>` by `< 0` or `≥ 64`, bits shifted out) | raise, `0`, drop the bits | `shift_left` drops the bits shifted out | drop the bits; raise outside `[0, 63]` | `<<` raises on a negative operand and on lost bits, `>>` gives `0` outside `[0, 63]`; both shimmed ([R15-shift-left](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-R15-shift-left.json), [R15-shift-right](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-R15-shift-right.json)) |
| `decimal_rescale` (sverify's: a result scale smaller than the exact one) | `TIE_AWAY_FROM_ZERO`, `TIE_TO_EVEN`, `TRUNCATE` | `functions_arithmetic_decimal.yaml` gives result types, no rounding | `TIE_AWAY_FROM_ZERO` | `TIE_AWAY_FROM_ZERO`; its own result types, which the translation compensates ([decimals in Engine profiles](../design/engine-profiles.md#decimals), [decimal-arith](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-decimal-arith.json)) |


## Doubles

| Option | Core | Substrait | Portable | DuckDB |
|----|----|----|----|----|
| `rounding` (`+ - × /`, the elementary functions, `sum`, `avg`, `variance`, `std_dev`) | the five of the YAML | `TIE_TO_EVEN`, `TIE_AWAY_FROM_ZERO`, `TRUNCATE`, `CEILING`, `FLOOR` | `TIE_TO_EVEN`: the exact result rounded once for `+ - × /` and the aggregates, native `Float` for the elementary functions | `TIE_TO_EVEN` (native IEEE; no fact records it) |
| `rounding` (`round`) | the ten of the YAML | ten modes | `TIE_AWAY_FROM_ZERO` | `TIE_AWAY_FROM_ZERO` ([R15-round](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-R15-round.json), [round-digits-2](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-round-digits-2.json)) |
| `on_division_by_zero` (doubles) | `IEEE`, `LIMIT`, `NULL`, [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR) | the four | [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR); the others when asked | `IEEE` under `ieee_floating_point_ops`, [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR) with it off ([R5](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-R5.json)) |
| `on_domain_error` (`sqrt`, `asin`, `acos`, `atanh`, `acosh`, logs, `atan2`, `divide`) | `NAN`, `NULL`, [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR) | `NAN`, [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR) (logs and integer `divide` add `NULL`) | [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR) | `NAN` ([R15-math-domain](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-R15-math-domain.json)); `atan2(0, 0)` is `0` ([R15-atan2](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-R15-atan2.json)) |
| `on_log_zero` | `NAN`, [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR), `MINUS_INFINITY` | the three | [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR) | `MINUS_INFINITY` (R15-math-domain) |
| `nan_creation` (sverify's: `∞ − ∞`, `0 · ∞`, `∞ / ∞`, `fmod(±∞, y)`, a `SUM` or `AVG` of `+∞` and `−∞`, a variance, standard deviation, covariance or correlation of an infinity) | `NAN`, raise | IEEE: NaN | raise | `NAN` ([R15-double-arith](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-R15-double-arith.json), [R15-double-modulus](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-R15-double-modulus.json), [nonfinite-aggregates](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-nonfinite-aggregates.json)) |
| `float_overflow` (sverify's: a finite double operation, `SUM` or `AVG` whose result overflows) | [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR), `INFINITY` | IEEE: `±∞` | [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR): an inferred precondition, proved from the bounds or checked on the data | `INFINITY` ([double-overflow](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-double-overflow.json)) |
| `zero_sign` (sverify's) | `IEEE` (two zeros), `ONE_ZERO` | IEEE; grouping and order of `-0.0` unspecified | `ONE_ZERO` at the identity boundaries, IEEE's signed zeros elsewhere (an override) | `ONE_ZERO`: values are IEEE's (`1.0 / -0.0 = -∞` under `on_division_by_zero = IEEE`) and the zeros are peers at `=`, `<`, keys and sort keys; the written plan prints raw values, and `+ 0.0` where DuckDB's pick among equal zeros depends on row order (`MIN`, `MAX`, keys) ([R14](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-R14.json)) |
| `round_zero_sign` (sverify's: which zero `round` and `ceil` give a negative value that rounds to zero) | `ANY`, `IEEE` (`-0.0`), `POSITIVE` (`+0.0`) | unspecified | `ANY`, observed up to `canon`; `eval` gives IEEE's `-0.0` ([D75](https://github.com/AlexanderNenninger/sverify/blob/main/docs/decisions.md#d75-the-reference-keeps-ieees-zero-under-rounding)) | `IEEE` (`round(-0.4)` is `-0.0`, [R15-round](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-R15-round.json)); the written plan prints the proved template (`0.0`). Polars too; Spark gives `+0.0` ([spark-round](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-round.json)), and its `ceil` is a `BIGINT` ([spark-floor-ceil-bigint](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-floor-ceil-bigint.json)) |
| `pow_one_inf` (sverify's: `power(±1, ±∞)` and `power(1, NaN)`) | `ONE`, `NAN` | unspecified | `ONE`, C's `pow` ([D40](https://github.com/AlexanderNenninger/sverify/blob/main/docs/decisions.md#d40-power1--is-cs-pow)) | `ONE` ([pow-one-inf](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-pow-one-inf.json)); Polars too ([pow-one-inf](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-pow-one-inf.json)); Spark's `StrictMath.pow` gives `NAN` ([math-domain](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-math-domain.json)), and its writer refuses double `power` |
| `nan_equality` (sverify's for `=`, grouping, `DISTINCT` (a measure's too), `MODE`, joins; Substrait's for `index_in`) | `NAN_IS_NAN`, `NAN_IS_NOT_NAN` | IEEE `=` (NaN unequal); `index_in` takes the option | `NAN_IS_NAN` (an override) | `NAN_IS_NAN`, either sign ([nan-equality](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-nan-equality.json)) |
| `nan_order` (sverify's: sort, `MIN`, `MAX`, `<`) | `GREATEST`, `UNORDERED` | IEEE comparisons (`NaN < x` false) | `GREATEST`, above `+∞` | `GREATEST` ([arg-min-nulls](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-arg-min-nulls.json), [quantile-disc](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-quantile-disc.json)) |
| `nan_kind` (sverify's: a NaN's sign and payload) | `IEEE`, `ONE_NAN` | IEEE | `ONE_NAN` | the sign survives (`signbit(-'nan')` is TRUE, [signbit](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-signbit.json)) |


## Strings, dates and lists

| Option | Core | Substrait | Portable | DuckDB |
|----|----|----|----|----|
| `negative_start` ([substring](../reference/sql.Dialect.md#sverify.sql.Dialect.substring)) | `WRAP_FROM_END`, `LEFT_OF_BEGINNING`, [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR) | the three | `WRAP_FROM_END` | `WRAP_FROM_END` native ([R13](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-R13.json)) |
| `zero_start` (sverify's: a start of 0) | `LEFT_OF_BEGINNING`, `AS_FIRST` | unspecified | `LEFT_OF_BEGINNING`: position 0 is before the first character ([D83](https://github.com/AlexanderNenninger/sverify/blob/main/docs/decisions.md#d83-a-substrings-start-of-0-is-an-option)) | `LEFT_OF_BEGINNING` ([R13](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-R13.json)) |
| `substring_range` (sverify's: an offset outside `[-2³², 2³²)`) | raise, compute | no limit | raise | raises ([substring-range](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-substring-range.json)) |
| `case_sensitivity` ([like](../reference/sql.Dialect.md#sverify.sql.Dialect.like), `contains`, `starts_with`, `ends_with`, `strpos`, regexes) | the three of the YAML | `CASE_SENSITIVE`, `CASE_INSENSITIVE`, `CASE_INSENSITIVE_ASCII` | `CASE_SENSITIVE` | `CASE_SENSITIVE` (no fact) |
| `char_set` ([upper](../reference/types.ColumnFacts.md#sverify.types.ColumnFacts.upper), [lower](../reference/types.ColumnFacts.md#sverify.types.ColumnFacts.lower)) | `UTF8`, `ASCII_ONLY` | the two | `UTF8`, the mapping the engines agree on ([D51](https://github.com/AlexanderNenninger/sverify/blob/main/docs/decisions.md#d51-case-mapping-has-the-value-the-engines-agree-on)) | `UTF8` with simple one-to-one mappings (`ß` → `ẞ`); the written plan raises on the scalars the engines map differently ([case-mapping](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-case-mapping.json), [ST-10](https://github.com/AlexanderNenninger/sverify/blob/main/docs/upstream/bugs/ST-10.json)) |
| `non_ascii_text` ([ilike](../reference/sql.Dialect.md#sverify.sql.Dialect.ilike), `reverse`, `ascii`, `levenshtein`, regex classes) | raise, compute | not specified | raise: the issue `nonAscii`, on non-ASCII text (and on a vertical tab for a regex class); declare the column ASCII to rule it out ([D43](https://github.com/AlexanderNenninger/sverify/blob/main/docs/decisions.md#d43-text-the-engines-map-differently-is-an-issue-nonascii)) | the engine's own mapping, in its facts; the written plan guards where the engines differ |
| `case_mapping` ([upper](../reference/types.ColumnFacts.md#sverify.types.ColumnFacts.upper), [lower](../reference/types.ColumnFacts.md#sverify.types.ColumnFacts.lower)) | raise, compute | not specified | raise: the issue `caseDiffers`, on a scalar the engines map differently (157 for [upper](../reference/types.ColumnFacts.md#sverify.types.ColumnFacts.upper), 57 for [lower](../reference/types.ColumnFacts.md#sverify.types.ColumnFacts.lower)); every other scalar has the value DuckDB, Polars and Spark agree on; declare the column ASCII, or in the agreed alphabet of the function (`upper_agreed`, `lower_agreed`), to rule it out ([D51](https://github.com/AlexanderNenninger/sverify/blob/main/docs/decisions.md#d51-case-mapping-has-the-value-the-engines-agree-on)) | the engine's own mapping, in its facts; the written plan guards where the engines differ |
| `null_handling` (`concat`) | `IGNORE_NULLS`, `ACCEPT_NULLS` | the two | `ACCEPT_NULLS`; the other refused | `ACCEPT_NULLS` for `\|\|`; `concat` skips NULLs ([null-concat](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-null-concat.json)) |
| `date_range` (sverify's: date arithmetic past 0001-01-01 … 9999-12-31) | raise, compute | no limit | raise | wider dates, to 5881580 AD; the written plan guards ([date-range](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-date-range.json)) |
| `time_interval_months` (sverify's: `TIME ± INTERVAL` with months) | drop the months, raise | not specified | refused | drops them ([time-plus-interval](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-time-plus-interval.json)) |
| `string_positions` (sverify's: what a string position counts) | characters from 1, characters from 0 | characters from 1 | characters from 1 | characters from 1 (no fact); Polars's [substring](../reference/sql.Dialect.md#sverify.sql.Dialect.substring) and `strpos` count characters from 0 ([polars-substring](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-substring.json), [polars-strpos-2](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-strpos-2.json)) |
| `list_null_order` (sverify's: a NULL element deciding `<` of lists) | `NULL`, `GREATEST`, `LEAST` | `lt` of lists not defined | `NULL` in `<`, `GREATEST` in `ORDER BY` | `GREATEST` in both; `<` shimmed under the portable semantics, unproved under DuckDB's ([R11](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-R11.json)) |


## Aggregates, windows and relations

| Option | Core | Substrait | Portable | DuckDB |
|----|----|----|----|----|
| `sum_order` (sverify's: `SUM`, `AVG` of doubles) | any order and grouping (`FloatSums`) | not specified | `EXACT`: the correctly rounded exact sum, rounded once ([D25](https://github.com/AlexanderNenninger/sverify/blob/main/docs/decisions.md#d25-float-aggregates-are-correctly-rounded-exact-sums)); an engine's order is bounded as [D35](https://github.com/AlexanderNenninger/sverify/blob/main/docs/decisions.md#d35-engine-summation-orders-are-bounded-sets) states | sequential, partial states merged by addition ([sum-double](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-sum-double.json), [avg-double](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-avg-double.json)) |
| `stat_algo` (sverify's: `VAR_*`, `STDDEV_*`, `COVAR_*`, `CORR`) | `EXACT`: the exact moments rounded once | not specified | `EXACT`: the exact moments rounded once; an engine's value has the generic properties | Welford with Chan's merge ([var-stddev](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-var-stddev.json), [covar](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-covar.json), [corr](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-corr.json)); `VAR_POP` of one NaN is `0` ([one-value](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-var-pop-one-value.json), [DD-3](https://github.com/AlexanderNenninger/sverify/blob/main/docs/upstream/bugs/DD-3.json)), shimmed by the writer's NaN guard (`Stat.nanGuard_varStat`) |
| `distribution` (`variance`, `std_dev`) | `SAMPLE`, `POPULATION` | the two | `SAMPLE`; `POPULATION` when the plan asks | the two, native ([var-distribution](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-var-distribution.json)) |
| `empty_group_aggregates` (sverify's: `SUM` of no values or of NULLs only) | `NULL`, `ZERO` | `sum` is `NULL`, `sum0` is `0` | `NULL` | `NULL` natively (no fact); Polars's integer `sum` gives `0` ([polars-sum-int](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-sum-int.json)) |
| `agg_nulls` (sverify's: a NULL among the values of `FIRST`, `LAST` or a list aggregate) | `SKIP`, `KEEP` | not specified | `SKIP` | `KEEP`, shimmed to skip ([agg-keeps-nulls](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-agg-keeps-nulls.json)) |
| `stat_degenerate` (sverify's: `CORR` of one pair or a constant side) | `NULL`, `NAN`, raise | not specified | `NULL` for `CORR` ([D30](https://github.com/AlexanderNenninger/sverify/blob/main/docs/decisions.md#d30-statistical-aggregates-are-correctly-rounded-exact-moments)); a statistical aggregate of `±∞` is `nan_creation`'s ([D37](https://github.com/AlexanderNenninger/sverify/blob/main/docs/decisions.md#d37-no-operation-creates-a-nan), `AggFn.nanCase`) | `NAN` for a constant side (duckdb-corr) |
| `avg_int_result` (sverify's: `avg` of integers) | the declared output type: `fp64` or `i64` truncated | `avg` of `i64` returns `i64` | follows the declared type | `DOUBLE` natively, the exact sum divided in `double` or `long double` ([avg-int](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-avg-int.json)); sverify's SQL writes the `HUGEINT` sum `//` the count for `i64` ([avg-int-rendering](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-avg-int-rendering.json)) |
| `quantile_interp` (sverify's: `QUANTILE_CONT` between neighbours) | any double between them | [quantile](../reference/sql.Dialect.md#sverify.sql.Dialect.quantile) has `rounding` | any double between them (`contAllowed`) | `lo·(1−d) + hi·d` at the neighbours of its double position `(n − 1)·q`, an ulp past them where the lower neighbour is first (`LINEAR`); where the double can miss the exact neighbours the written plan takes `quantile_disc` at the nearest whole position, and it bounds a first lower neighbour (`quantile_guard`, \#900) ([quantile-cont-interpolation](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-quantile-cont-interpolation.json)) |
| `tie_pick` (sverify's: `FIRST`, `LAST`, `ARG_MIN`, `ARG_MAX`, `any_value`, `MODE`, ranks over ties) | any row of the tie | `any_value` "selects an arbitrary value" | any row; each measure may take its own | the row it read first, which depends on parallelism ([mode-ties](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-mode-ties.json), arg-min-nulls) |
| `tie_order` (sverify's: `STRING_AGG`, [collect](../reference/sql.Dialect.md#sverify.sql.Dialect.collect), a sort, a window's order) | any order of the ties | not specified | any order | not stable (mode-ties) |
| `null_order` (a sort key) | `NULLS_FIRST`, `NULLS_LAST` | stated by the key's direction; `UNSPECIFIED` leaves it open | as the key states; `NULLS_LAST` for `UNSPECIFIED` | `NULLS_LAST` by default ([F2](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-F2.json)); either when the SQL states it |
| `clustered` (a sort key's `CLUSTERED` direction) | equal keys adjacent, the groups in any order | `SORT_DIRECTION_CLUSTERED` | the same relation | an `ORDER BY` on the keys, which clusters them ([clustered](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-clustered.json)) |
| `window_sum_algo` (sverify's: how a windowed double `SUM` or `AVG` sums its frame) | `RECOMPUTE`, `TREE`, `RUNNING_ADD`, `SLIDING` | not specified | `RECOMPUTE`: each frame summed anew | `TREE`, a segment tree of fanout 16, within the plan's bound ([window-sum-order](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-window-sum-order.json)) |
| [float_to_int](../reference/sql.Dialect.md#sverify.sql.Dialect.float_to_int) (casts) | `TRUNCATE`, `TIE_AWAY_FROM_ZERO`, `TIE_TO_EVEN` | not specified | `TRUNCATE` | `TIE_TO_EVEN` from `FLOAT`/`DOUBLE`, `TIE_AWAY_FROM_ZERO` from `DECIMAL`; shimmed with `trunc` ([R9](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-R9.json)) |
| `cast_failure` | `THROW_EXCEPTION`, `RETURN_NULL` | the cast's `failureBehavior`; `UNSPECIFIED` exists | `THROW_EXCEPTION` for `UNSPECIFIED` | both native ([R8](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-R8.json)) |

Opaque functions need no option: the black boxes, the regexes and the digests have one meaning each, the function itself, and every profile shares it. The conversions between integers, decimals and doubles stay opaque constants with proved properties (`core/Sverify/Core/Conversions.lean`), the same in every profile.


# Errors

`Rel.eval` has no error value. It gives a row's value as if nothing went wrong, and [verify](../reference/verify.md#sverify.verify) reports separately where the plan may raise (`Rel.mayIssues`, `analysis/Sverify/Analysis/Safety.lean`). Those places make up the portable profile's raise set. [The raise set](../design/rejections.md) lists its cases and what rules each out. On a row where an error issue fires, `Rel.eval`'s value is not the answer.

- An error means "may raise". The portable semantics may raise wherever the plan hits an error issue. ✓
- Rewrites are refinements. An optimized plan may raise in fewer cases than the original, and allow fewer results. It never gives a result the original doesn't allow, up to an observation, and never raises where the original didn't (`Rel.RefinesUpTo`). `Rel.Refines` is the exact case, which keeps the order an `ORDER BY` fixes. `Rel.RefinesBag` is the case up to the order of rows. A rewrite to a plan without choices, whose rows are the original's, refines the original up to the order of rows (`Rel.refines_of_perm`, `Rel.refines_of_same`). `optimize`'s rewrites are of this kind (`Rel.optimize_refines`). An unsorted plan refines its `ORDER BY` twin up to the order of rows, and not exactly (`Rel.unsorted_refinesBag_not_refines`). ✓
- An error that can't be ruled out makes the report unproved. Sverify may infer a precondition that rules the error out: `total // qty` needs `qty != 0`. By default (`on_inferred="error"`), the report stays unproved until [requires](../reference/ContractedTransform.md#sverify.ContractedTransform.requires) states that precondition. `"warn"` and `"ignore"` assume it and check it on the data, and `"off"` infers nothing. [Report.verdict](../reference/Report.verdict.md#sverify.Report.verdict) is [unproved](../reference/Report.unproved.md#sverify.Report.unproved) until a precondition excludes the error. ✓ for division by zero, casts out of range, domain errors, decimal precision and the other error issues, and for integer `+ - *` and negation overflow at the declared width. Inferred bounds discharge most overflows.
- An overflow to `±∞` raises; an inferred precondition rules it out. An operation on finite doubles whose result is `±∞` raises ([Floating point](#floating-point)). [verify](../reference/verify.md#sverify.verify) rules the overflow out by an inferred precondition, as for a `SUM` below. The precondition is proved from the bounds where they suffice. Otherwise [verify](../reference/verify.md#sverify.verify) lists it in `Report.assumed`, and the written SQL checks it on the data while the job runs. The proof holds under these assumptions (`Rel.noIssue_of_assumedHold`). With `on_inferred="off"`, the overflow is an error that makes the report unproved.


## SUM overflow

A `SUM` overflow is an assumption, checked at run time. A group's integer sum may leave 64 bits, and a decimal sum its precision (`DECIMAL(min(38, p + 10), s)`). The portable semantics raises there, and so does DuckDB past 38 digits. A window's decimal `SUM` is checked at 64 bits of its unscaled value, a limit of sverify ([\#4441](https://github.com/AlexanderNenninger/sverify/issues/4441)).

The overflow is ruled out where the plan bounds a group's rows and the argument's range bounds each value (`Measure.sumFits`). A `VALUES` list, a `FETCH` count and an aggregate without groups bound the rows (`Rel.maxRows`). A group has fewer than 2⁶³ rows by the size hypothesis (`Rel.sumRows`). So an integer `SUM` of values in `[-1, 1]`, such as `SUM(CASE WHEN … THEN 1 ELSE 0 END)`, always fits.

Elsewhere [verify](../reference/verify.md#sverify.verify) assumes each sum fits, as it assumes inferred bounds, and lists the assumption in `Report.assumed`. The written SQL checks it on the data while the job runs, and raises if a sum does not fit. The proof holds under that assumption (`Rel.noIssue_of_sumsFit`). With `on_inferred="off"`, the overflow is an error that makes the report unproved.

The check of a sum also covers what can fail only where that sum leaves its type (`Rel.mayIssuesFit_sound`, [\#5642](https://github.com/AlexanderNenninger/sverify/issues/5642)). `SUM(i) * 0.1` casts the sum to a decimal that holds every 64-bit integer, so the report lists the sum alone, and the verdict is `proved_with_checks`. `SUM(i) + 1` can leave 64 bits after a sum that fits, so it stays an error. A `COUNT` is below 2⁶³ by the size hypothesis: `COUNT(*) * 0.1` is [proved](../reference/types.Postcondition.md#sverify.types.Postcondition.proved).

A row cap on the inputs (`sv.max_rows(n)`) or a bound on the rows per grouping key (`sv.rows_per(cols, at_most=n)`) discharges the assumption statically. With values in `[-m, m]` and at most `n` rows in a group, `n · m < 2⁶³` proves the sum fits (`Rel.issuesCapped_sound` in [Rows.lean](https://github.com/AlexanderNenninger/sverify/blob/main/analysis/Sverify/Analysis/Rows.lean)).


# Numbers and NULLs


## Integers

| Topic | Portable | Status |
|----|----|----|
| Widths | `i8`, `i16`, `i32` and `i64` have their declared widths. A column's values lie in its width by its type, and the run refuses a source value outside it ([D46](https://github.com/AlexanderNenninger/sverify/blob/main/docs/decisions.md#d46-an-integer-columns-values-lie-in-its-declared-width)). `Rel.eval`'s integers are mathematical; a result outside the declared width is an overflow error. | ✓ An overflow at the declared width is an error; a call's declared output type gives its width. |
| Result types | A result column has the type `Report.output` declares, and [Report.run](../reference/Report.run.md#sverify.Report.run) returns it on every engine, so one plan has one schema whichever dialect its SQL came from. An integer column has a narrow type where it is a source's column passed through, a constant by itself, or where the outermost expression for it is a cast to that type; every other computed integer is a `BIGINT`, a `CASE` or `COALESCE` of narrow integers too. The same holds for the integers in a list: `[n]` of an `INTEGER` `n` is a `BIGINT[]`, while `CAST([n] AS INTEGER[])` and SQL's constant list `[5::INTEGER, 6::INTEGER]` are `INTEGER[]`s ([\#6737](https://github.com/AlexanderNenninger/sverify/issues/6737)). Ibis drops a cast to the type it already gives an expression, so `ibis.coalesce(t.a, t.a).cast("int16")` of an `int16` column is a `BIGINT`; `.cast("int32").cast("int16")` gives the `int16`. In SQL, a cast to the type DuckDB already gives is dropped where the checker finds no range for the integer, such as around a scalar subquery or a value read from text, and the column has the type it has without the cast ([\#6545](https://github.com/AlexanderNenninger/sverify/issues/6545)). This is the type in the report, in the run and in a new table that a sink creates, also for a number inside a list, a struct or a map; an existing table keeps its column's type where the report's type fits in it ([\#6500](https://github.com/AlexanderNenninger/sverify/issues/6500)). A decimal `SUM` is `DECIMAL(min(38, p + 10), s)` ([SUM overflow](#sum-overflow)). | ✓ |
| `overflow` omitted or [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR) | `+ - *`, negate, [abs](../reference/types.Within.md#sverify.types.Within.abs), `sum`: an error when the result doesn't fit the declared width. | ✓ An integer `sum` that may overflow is an assumption checked on the data (above). |
| `overflow: SILENT` / `SATURATE` | Wrap-around / clamp at the declared width, when the plan asks. | ✓ for integer `+ - *` and negation: `UnFn.fit` on the exact result. DuckDB runs them through the generated lowering (128-bit arithmetic); Polars, Spark and Snowflake refuse them. `sum`, [abs](../reference/types.Within.md#sverify.types.Within.abs) and decimals accept only [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR). |
| `divide` | Truncates toward zero (`Int.tdiv`). | ✓ |
| Division or `modulus` by zero | An error when `on_division_by_zero` is omitted or [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR); `NULL` only when the plan asks. | ✓ (`Rel.eval` gives NULL there; [verify](../reference/verify.md#sverify.verify) reports the error, so that value is never an answer) |
| `modulus` | `division_type` TRUNCATE: the remainder takes the dividend's sign (`Int.tmod`). | ✓ A plan may state `division_type: TRUNCATE`. The parser reads `FLOOR` on integers (`Expr.floorModOf`, Polars's `%`) and on doubles (`Expr.floorFmodOf`, [D41](https://github.com/AlexanderNenninger/sverify/blob/main/docs/decisions.md#d41-modulus-of-doubles-accepts-division_type-floor)). |


## Floating point

| Topic | Portable | Status |
|----|----|----|
| `fp64` | IEEE 754 binary64. `+ − × ÷` are the exact result rounded once, to nearest, ties to even (`FloatArith.lean`), with IEEE 754's rules for infinities, NaN and the sign of zero; `pow`, `log` and the other libm functions use Lean's native `Float`. | ✓ |
| `fp32` | IEEE binary32. | Not yet. `fp32` arithmetic is refused (fact [duckdb-R12](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-R12.json)); modelling it is tracked in [issue \#417](https://github.com/AlexanderNenninger/sverify/issues/417). |
| Zero | `0.0` and `-0.0` are one [class](#equivalence-classes): an engine may return either wherever a zero occurs. The model computes IEEE's member: a read gives the stored double, and a scalar function IEEE's result, so `0.0 * -1.0` is `-0.0` and `atan2(-0.0, 1.0)` is `-0.0`. At the identity boundaries (`=`, `<`, `ORDER BY` and the keys of `GROUP BY`, `DISTINCT`, joins and partitions) `-0.0` equals `0.0`. Over both zeros, DuckDB and Spark give `0.0` for a `GROUP BY` key, a `DISTINCT` row, a `MIN` or a `MAX`, and Polars the one present. Where the engines disagree on a value, the portable semantics raises: `x / -0.0` and `x % -0.0` raise as `x / 0.0` does. Domains read one zero: `ln(-0.0)` raises as `ln(0.0)` does. `CAST(-0.0 AS BIGINT)` is `0`. | ✓ |
| Rounding to zero | `round` and `ceil` of a negative value that rounds to zero may give either zero: DuckDB and Polars give `-0.0`, Spark `0.0` ([spark-round](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-round.json)). The option is `round_zero_sign`, open in the portable semantics. The model computes IEEE's `-0.0`, as DuckDB and Polars do ([D75](https://github.com/AlexanderNenninger/sverify/blob/main/docs/decisions.md#d75-the-reference-keeps-ieees-zero-under-rounding)). | ✓ |
| NaN | One NaN, equal to itself, greater than every number, `+∞` included. `GROUP BY`, `DISTINCT` and sorting treat all NaNs alike. A NaN's sign is no value of the portable semantics: the sign of a NaN an operation creates depends on the platform, negative on Linux x86_64 and positive on macOS arm64, in DuckDB and Polars alike ([duckdb-exec-platform](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-exec-platform.json)). | ✓ |
| No operation creates a NaN | A NaN from the data passes through. An operation on non-NaN inputs whose IEEE result is NaN raises instead: `0/0`, `inf - inf`, `inf + (-inf)`, `0 * inf`, `inf / inf`, domain errors (`sqrt(-1)`, `sin(±inf)`, a negative base to a fractional power), `fmod(±inf, y)`, and a double `SUM` or `AVG` of `+∞` and `-∞`. With no NaN in the inputs (`~_.v.isnan()` in [requires](../reference/ContractedTransform.md#sverify.ContractedTransform.requires), or `(~_.v.isnan()).fill_null(True)` on a column that may be NULL, since `isnan()` of NULL is NULL), there is none in the outputs. | ✓, see [NaN creation](#nan-creation) |
| `power(-inf, y)`, `y` finite and not an integer | A domain error, as for a finite negative base ([when the portable semantics raises](https://github.com/AlexanderNenninger/sverify/blob/main/docs/decisions.md#d47-raise-value-or-open-where-engines-differ)). IEEE 754 gives `+inf` for `y > 0` and `0` for `y < 0`, as DuckDB does, but Polars's `** 0.5` is a square root and gives NaN; raising keeps every engine within the portable semantics with no shim, and a plan meets it only where `-inf` reaches a fractional power. `power(-inf, 2.0)` is `+inf` and `power(-inf, 3.0)` is `-inf`. | ✓ (`negInfPow` in `Safety.lean`; DuckDB's value in `Profile.duckdb`, fact [duckdb-R15-power-neginf](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-R15-power-neginf.json)) |
| `power` of a NULL | Strict in both arguments: a NULL base or exponent gives NULL, also for the exponent `0` (`power(x, 0)` is 1 for every non-NULL `x`, NaN and `±inf` included). No literal exponent is folded; a literal and a column holding it evaluate alike. DuckDB, Polars and Spark give NULL ([duckdb-int-pow](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-int-pow.json), [polars-int-pow-exponent](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-int-pow-exponent.json), [spark-int-pow](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-int-pow.json)). | ✓ ([D71](https://github.com/AlexanderNenninger/sverify/blob/main/docs/decisions.md#d71-power-is-strict-in-both-arguments)) |
| `power(±1, ±inf)`, `power(1, NaN)` | `1`, C's `pow` (`pow_one_inf`, [D40](https://github.com/AlexanderNenninger/sverify/blob/main/docs/decisions.md#d40-power1--is-cs-pow)), as DuckDB and Polars give it. Java's `StrictMath.pow` gives NaN, so Spark's writer refuses double `power`. | ✓ (`powOneInf` in `Issue.lean`; facts [duckdb-pow-one-inf](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-pow-one-inf.json), [polars-pow-one-inf](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-pow-one-inf.json)) |
| No operation creates `±∞` | A `±∞` from the data passes through. An operation on finite doubles whose IEEE result is `±∞` raises: `+`, `-`, `*`, `/` and `power` that overflow (`1e308 * 10`, `power(10, 400)`, `power(0, -1)`), `exp` past `709.78`, and a `SUM`, `AVG`, variance, covariance or correlation of finite values that overflows. As for a `SUM` that leaves 64 bits, [verify](../reference/verify.md#sverify.verify) rules the error out by an inferred precondition: proved from the bounds where they do it, otherwise listed in `Report.assumed` ("stays finite where its inputs are") and checked on the data, where the SQL sverify writes raises `overflow to infinity`. With no NaN and no `±∞` in the inputs, there is none in the outputs. | ✓, see [Overflow to infinity](#overflow-to-infinity) |
| Division by zero | An error when `on_division_by_zero` is omitted or [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR). `IEEE`, `LIMIT` and `NULL` when the plan asks. With `IEEE`, a zero divisor raises as with [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR): its `±∞` would tell the two zeros apart ([D76](https://github.com/AlexanderNenninger/sverify/blob/main/docs/decisions.md#d76-the-reference-raises-where-a-zeros-member-decides-the-result)); `±∞ / ±∞` would create a NaN, so it raises under the portable semantics too. DuckDB's `/` is this division where the divisor is not a zero, and the lift of DuckDB's SQL under `semantics="duckdb"` states it there; it requires a nonzero divisor, as the default semantics does. | ✓ |
| Domain errors | `sqrt`, `log`, `asin`, `acos`, `logb` and shifts outside their domain raise (`on_domain_error`, `on_log_zero` = [ERROR](../reference/cli.ExitCode.md#sverify.cli.ExitCode.ERROR)), and so does `atan2(y, x)` where `y` is a zero and `x` is a zero or negative: there `±π` or `±0` would tell the two zeros apart ([D76](https://github.com/AlexanderNenninger/sverify/blob/main/docs/decisions.md#d76-the-reference-raises-where-a-zeros-member-decides-the-result)). | ✓ |
| `round(x, d)` | DuckDB-defined. Halves away from zero, as DuckDB 2.0 computes it ([`duckdb-round-digits-2`](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-round-digits-2.json)): with `m = 10^abs(d)`, `round(x · m) / m` for `d ≥ 0` and `round(x / m) · m` for `d < 0`, `x` itself where that is not finite (`round(1.5e308, -308)` is `1.5e308`), and 0 for `d < 0` when `m` is infinite (`round(42, -1000)` is 0). `±∞` and NaN stay. | ✓ |
| `%` on doubles | Substrait has no such function, so the portable semantics defines its own, `sverify_fmod`: C's `fmod`, exact, with the dividend's sign. A zero divisor is an error (`NULL` if the plan asks), an infinite dividend is an error, an infinite divisor gives the dividend, and a NaN passes through. The parser also reads a `modulus` of doubles as the same function. DuckDB's own `%` of doubles gives NaN for a zero divisor, where its documentation says it raises ([DD-8](https://github.com/AlexanderNenninger/sverify/blob/main/docs/upstream/bugs/DD-8.json), [duckdb-R15-double-modulus](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-R15-double-modulus.json)). | ✓: the checker writes `sverify_fmod`, the Ibis producer and the SQLGlot lift emit it for `%` of doubles |

[Decimals](#decimals) and [Casts](#casts) give the casts to and from decimals.


### NaN creation

[verify](../reference/verify.md#sverify.verify) reports a NaN an operation would create as `Issue.domain` (`nanCase` in `Safety.lean`), and the parser accepts only `on_domain_error: ERROR` for `divide` and `power`. A window `SUM` or `AVG` whose frame may hold `+∞` and `-∞` is a domain error too, as the grouped one is. With `on_division_by_zero: IEEE`, `0.0 / 0.0` raises too, as a division by zero. Only a profile that lets a NaN be created, DuckDB's, gives the NaN ([no operation creates a NaN](https://github.com/AlexanderNenninger/sverify/blob/main/docs/decisions.md#d37-no-operation-creates-a-nan)). For a sum or an average of `+∞` and `-∞`, that takes a step in SQL: under `semantics="duckdb"`, SQL's `sum(x)` and `avg(x)` give DuckDB's NaN, and Ibis's `x.sum()` and `x.mean()` raise under every semantics ([what an Ibis expression means](#the-ibis-frontend)).


### Overflow to infinity

[verify](../reference/verify.md#sverify.verify) reports an operation on finite doubles that may overflow as `Issue.infinite` (`BinFn.infIssue`, `UnFn.infIssue`, `Measure.makesInf` in `Safety.lean`), on DuckDB and Polars. A `SUM` or `AVG` of values within `2⁴⁰⁰` over at most `2³²` rows ([max_rows](../reference/max_rows.md#sverify.max_rows)) is proved finite (`floatBound`). A single `+`, `-`, `*`, `/` or `exp` is proved finite where its arguments' bounds keep the result finite (`BinFn.finiteResult`, `expFinite`), and its precondition is checked on the data elsewhere.

`Rel.eval` keeps the IEEE value on the rows the precondition excludes, which is what DuckDB and Polars give without the check ([duckdb-double-overflow](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-double-overflow.json)). So the lift of DuckDB's SQL with `semantics="duckdb"` states it exactly. A `SUM` or `AVG` is the exception: DuckDB's running sum overflows where the exact sum does not (`avg(1e308, 1e308)` is `inf`). Under `semantics="duckdb"` its overflow stays a listed issue, checked on the data, unless the columns' ranges keep the exact result finite. The verdict is then [proved](../reference/types.Postcondition.md#sverify.types.Postcondition.proved), and the route lists the check its run may still stop on ([report](../design/report.md)). The check also tests the total for NaN where no input is NaN ([\#2057](https://github.com/AlexanderNenninger/sverify/issues/2057)). Substrait's YAMLs leave it unspecified ([ST-9](https://github.com/AlexanderNenninger/sverify/blob/main/docs/upstream/bugs/ST-9.json), [no overflow to infinity](https://github.com/AlexanderNenninger/sverify/blob/main/docs/decisions.md#d38-no-operation-on-finite-doubles-overflows-to-infinity)).


## Decimals

A `DECIMAL(p, s)` is its unscaled integer with the scale `s`. Arithmetic is exact, and a result of more than `p` digits is an overflow error (`UnFn.decimal`, `Safety.lean`). The rules come from the parser (`Parse.decimalCall`, `Parse.parseMeasure`) and `Aggregate.lean`. The aggregates' rules are in [Aggregates of decimals](#aggregates-of-decimals).

| Operation | Result type | Notes | Status |
|----|----|----|----|
| `a + b`, `a - b` | `DECIMAL(max(p₁−s₁, p₂−s₂) + max(s₁, s₂) + 1, max(s₁, s₂))`, at most 38 digits | Exact; operands are brought to the larger scale. | ✓ |
| `a × b` | `DECIMAL(p₁ + p₂ + 1, s₁ + s₂)`, at most 38 digits | Exact. A scale over 38 is refused. | ✓ |
| negate, [abs](../reference/types.Within.md#sverify.types.Within.abs) | the argument's type |  | ✓ |
| comparisons |  | At the larger scale. | ✓ |
| `a % b` | `DECIMAL(min(p₁−s₁, p₂−s₂) + max(s₁, s₂), max(s₁, s₂))` | The truncated remainder at the larger scale: it takes the dividend's sign (`-7.50 % 2.0` is `-1.50`). A zero divisor raises. Refused where `max(p₁−s₁, p₂−s₂) + max(s₁, s₂)` passes 38, where DuckDB computes a `DOUBLE`: cast an operand to fewer digits ([D62](https://github.com/AlexanderNenninger/sverify/blob/main/docs/decisions.md#d62--of-decimals-is-the-truncated-remainder-at-the-common-scale), [\#1941](https://github.com/AlexanderNenninger/sverify/issues/1941)). DuckDB gives it in its operands' common type, and Polars with the divisor's sign; the translations cast and shim ([duckdb-decimal-modulus](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-decimal-modulus.json), [polars-decimal-modulus](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-decimal-modulus.json)). | ✓ |
| `/` |  | Refused (apart from sverify's own `sverify_decimal_div`, a decimal by an integer, which is how a windowed `AVG` is written). | ✓ |
| declared output type | If the plan declares a precision, it is used. A declared scale that differs from the exact one is refused. |  | ✓ |
| mixed with a double | Refused; cast one side. |  | ✓ |

If the plan declares a precision smaller than the exact result's, a value that needs more digits raises. Rounding, when a cast drops places, is half away from zero. Casts are in [Casts](#casts).

DuckDB computes some of these differently: result types, `×` past 18 digits and `AVG` as a `DOUBLE`. Its translation compensates ([decimals in Engine profiles](../design/engine-profiles.md#decimals)).


## NULL

| Topic | Portable | Status |
|----|----|----|
| Logic | Three-valued (Kleene): `AND`, `OR`, `NOT`, comparisons. | ✓ |
| Constants that raise | A constant subexpression that raises (`1 // 0 = 1`, in any branch of a `CASE`, in a `WHERE`) raises for the whole plan, on any data, an empty table included. Polars evaluates such a constant once for the query, so it raises in any `when` branch and on an empty frame ([polars-raising-constant](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-raising-constant.json)), and a raise that depends on no data needs no precondition ([D21](https://github.com/AlexanderNenninger/sverify/blob/main/docs/decisions.md#d21-tighten-the-reference-where-it-stays-practical)). DuckDB 2.0.0 raised too, folding a `CASE`'s constant conditions when it planned the query ([DD-7](https://github.com/AlexanderNenninger/sverify/blob/main/docs/upstream/bugs/DD-7.json), fixed in 2.0.1). No precondition rules one out; the report names the constant ([Issue.constant](../reference/types.Issue.md#sverify.types.Issue.constant)). | ✓ (`Rel.constIssues`) |
| Errors under `AND`, `OR` | The core is eager ([D19](https://github.com/AlexanderNenninger/sverify/blob/main/docs/decisions.md#d19-and-and-or-raise-eagerly)), and the SQL and Ibis frontends lift `p AND q` so an operation in `q` runs only where `p` is not FALSE (`OR`: not TRUE), [D50](https://github.com/AlexanderNenninger/sverify/blob/main/docs/decisions.md#d50-the-frontends-lift-and-and-or-so-a-guard-protects-the-next-operand). `x <> 0 AND 10 // x > 1` is proved, for the top three levels of a nest and, deeper, in a filter condition with no subquery (interim, [D50](https://github.com/AlexanderNenninger/sverify/blob/main/docs/decisions.md#d50-the-frontends-lift-and-and-or-so-a-guard-protects-the-next-operand)), and so is a range guard before a cast, `x BETWEEN 0 AND 100 AND CAST(x AS TINYINT) > 1` (D50-e). `semantics="duckdb"` keeps the eager reading. | ✓ (`Expr.andLift`, `Expr.andG_false`, `Expr.refineNF_sound`) |
| `WHERE`, `ON`, `HAVING`-style conditions | Keep a row only when the condition `IS TRUE` (`Value.isTrue`). | ✓ |
| Functions | Propagate NULL, unless Substrait says otherwise (`COALESCE`, `IS NULL`, `CASE`, `any_match`…). | ✓ |
| Equality for grouping | `GROUP BY`, `DISTINCT`, `UNION`, `EXCEPT`, `INTERSECT`, a window's `PARTITION BY`, `IS NOT DISTINCT FROM` and list equality treat NULLs as equal (`[1, NULL] = [1, NULL]` is TRUE). In a predicate (`WHERE`, a join's `ON`, `IN`, a `CASE` condition) a NULL never matches, except through `IS NOT DISTINCT FROM`. A key (`sv.unique`) uses the first: two rows with NULL in a key column collide, which is stricter than SQL's `UNIQUE`. | ✓ |


# Strings

| Topic | Portable | Status |
|----|----|----|
| Characters | Unicode code points (Lean `Char`); `length`, [substring](../reference/sql.Dialect.md#sverify.sql.Dialect.substring), `strpos` count them. Strings compare by code point, which is UTF-8 byte order. | ✓ |
| [substring](../reference/sql.Dialect.md#sverify.sql.Dialect.substring) with a negative start | `negative_start` omitted means `WRAP_FROM_END`: `substring('hello', -2, 2) = 'lo'`. A plan that sets `LEFT_OF_BEGINNING` gets that. | ✓ (R13) |
| [substring](../reference/sql.Dialect.md#sverify.sql.Dialect.substring) with a start of 0 | Position 0 is before the first character: `substring('hello', 0, 2) = 'h'` ([D83](https://github.com/AlexanderNenninger/sverify/blob/main/docs/decisions.md#d83-a-substrings-start-of-0-is-an-option)). Spark's own [substring](../reference/sql.Dialect.md#sverify.sql.Dialect.substring) reads 0 as 1 and gives `'he'`; the written query takes the substring from position 1. | ✓ (`zero_start`) |
| [substring](../reference/sql.Dialect.md#sverify.sql.Dialect.substring) range | An offset outside `[-2³², 2³²)` or a length of `2³²` or more is an error, as in DuckDB ("Substring offset outside of supported range"); NULL arguments give NULL. [verify](../reference/verify.md#sverify.verify) reports it as a domain error unless the offset's bounds rule it out, for example `_.start >= -2**32` and `_.start < 2**32` in [requires](../reference/ContractedTransform.md#sverify.ContractedTransform.requires). | ✓: `Text.substrInRange`, `Issue.domain`; DuckDB raises itself, and the written plan guards the offset its wrap-around arithmetic shifts |
| [replace](../reference/sql.Dialect.md#sverify.sql.Dialect.replace) with an empty pattern | The string unchanged, NULL for a NULL replacement, as DuckDB's ([duckdb-replace-empty-pattern](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-replace-empty-pattern.json), [ST-17](https://github.com/AlexanderNenninger/sverify/blob/main/docs/upstream/bugs/ST-17.json)). Polars's own `replace_all` inserts the replacement at every character; the plan folds the empty pattern to the string. | ✓ |
| Matching | Case-sensitive only (`case_sensitivity` = `CASE_SENSITIVE`); `LIKE` has `%`, `_` and a backslash escape. | ✓ |
| Black boxes | [ilike](../reference/sql.Dialect.md#sverify.sql.Dialect.ilike), regular expressions and the digests `md5` and `sha256` are opaque to the proofs: no proof depends on what they compute, only on their types, that NULL in gives NULL out, and that equal inputs give equal outputs. Their meaning is Rust's (the `regex` crate). Lean's evaluator evaluates [ilike](../reference/sql.Dialect.md#sverify.sql.Dialect.ilike) on ASCII text only, and regular expressions with RE2's meaning (`core/Sverify/Core/Regex.lean`) where it agrees with Rust's, which is everywhere but `\d`, `\w`, `\s` and `\b` on non-ASCII text (and `\s` on `\v`). The portable semantics raises the issue `nonAscii` on those texts ([D43](https://github.com/AlexanderNenninger/sverify/blob/main/docs/decisions.md#d43-text-the-engines-map-differently-is-an-issue-nonascii)), so a proof needs the column declared ASCII, and `substrait-check` prints an error instead of rows. | ✓ |
| `regexp_extract`, `regexp_replace` | A constant pattern that `Text.simpleRegex` accepts, or the plan is refused. `regexp_extract(s, p, g)` is group `g` (0 to 9; DuckDB raises past 9) of the leftmost-first match, `''` where nothing matches, the group took no part, or `p` has fewer groups. `regexp_replace` replaces the first match, or every match with the flag `'g'` (an empty match right after the previous one is skipped); in the replacement, `\0` … `\9` are groups and `\\` a backslash, and other escapes are refused. On DuckDB, Polars ([polars-regex](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-regex.json)) and Spark ([spark-regex](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-regex.json)), where Spark refuses a repeated group that can match `''` around a capture, and a global replace whose pattern can match `''`. | ✓ |
| `regexp_matches`, `regexp_full_match` | Whether a constant pattern matches somewhere in the string, or all of it (the pattern in `^(?:…)$`); NULL for a NULL string. Both are `array_length(regexp_match(s, p)) > 0`. DuckDB's operators `~` and `!~` are `regexp_matches` and its negation. Options, and patterns outside `Text.simpleRegex`, are refused. | ✓ |
| `right`, `lpad`, `rpad` | DuckDB-defined. Of a constant count, in characters. `right(s, n)` is the last `n` characters, or all but the first `-n` for a negative `n`. `lpad(s, n, p)` and `rpad(s, n, p)` are the first `n` characters of `s`, or `s` filled to `n` with the constant `p` repeated and cut, as DuckDB pads; `''` for `n ≤ 0`. An empty `p` is refused, as DuckDB raises where `s` is shorter. | ✓ |
| `split_part`, `concat_ws` | `split_part(s, sep, n)` of a constant `n` is piece `n` of `string_split(s, sep)` (a black box): from 1, from the end for a negative `n`, `''` for `0` and past the pieces, NULL if `s` or `sep` is. `string_split(s, sep)[n]` is the list element. `concat_ws(sep, …)` joins the strings that are not NULL with `sep`: `''` if all are NULL, NULL if `sep` is. | ✓ |
| `md5`, `sha256` | Lowercase hex of the UTF-8 bytes' digest; never NULL for a string. DuckDB's `hash()` is refused: it is the engine's own and changes between versions. | ✓ |
| Refused | `translate` (it works on grapheme clusters). | Refused |


# Temporal

| Topic | Portable | Status |
|----|----|----|
| `date` | Days since 1970-01-01, proleptic Gregorian. | ✓ |
| `timestamp` | Microseconds since 1970-01-01 00:00, no time zone. | ✓ |
| `timestampTz` (an instant) | A timestamp with the time zone UTC: microseconds since 1970-01-01 00:00 UTC, its own kind ([D53](https://github.com/AlexanderNenninger/sverify/blob/main/docs/decisions.md#d53-a-timestamp-with-the-time-zone-utc-is-an-instant)). Compared, ordered, grouped, joined on and aggregated (`MIN`, `MAX`, `COUNT`) as an instant, and written back as one; a calendar function in SQL, interval arithmetic, casts to a date or a string, a naive timestamp in the same comparison and other zones are refused. The Ibis producer reads a calendar function of an instant (`year`, `date`, `truncate`, `strftime`, …) over its UTC wall clock ([D69](https://github.com/AlexanderNenninger/sverify/blob/main/docs/decisions.md#d69-a-calendar-function-of-a-utc-instant-in-ibis-reads-its-utc-wall-clock); [\#1725](https://github.com/AlexanderNenninger/sverify/issues/1725)). The conversion with a naive timestamp at UTC keeps the microseconds (`UnFn.atUtc`), and a literal with an offset is an instant. DuckDB and Polars. | ✓ |
| `timestamp(9)`, `timestampTz(9)` (nanoseconds) | Nanoseconds since 1970-01-01 00:00: kinds of their own ([D61](https://github.com/AlexanderNenninger/sverify/blob/main/docs/decisions.md#d61-timestamp-precisions)). Compared, ordered, grouped, joined on and aggregated (`MIN`, `MAX`, `COUNT`) among their kind, and written back with every digit. DuckDB and Polars count them in 64 bits, which hold 1677-09-21 to 2262-04-11; the checker assumes only the years 1 to 9999 of a column. Calendar functions, interval arithmetic, casts and a microsecond timestamp or a literal in the same comparison are refused ([\#323](https://github.com/AlexanderNenninger/sverify/issues/323)). Seconds and milliseconds are read as microseconds. DuckDB and Polars; Spark holds microseconds ([`spark-timestamp-precision`](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-timestamp-precision.json)) and refuses the column. | ✓ |
| Timestamp delta | `a.delta(b, unit)` is the number of unit boundaries crossed from `b` to `a` ([D58](https://github.com/AlexanderNenninger/sverify/blob/main/docs/decisions.md#d58-a-timestamps-delta-counts-the-unit-boundaries-crossed)): each side floored to its unit, the difference divided by the unit. Units from microsecond to day; week, month, quarter, year and nanosecond are refused. DuckDB, Polars and Spark. | ✓ |
| Intervals | Day-to-second intervals are microseconds; year-to-month intervals are months. Adding months keeps the day of month, or takes the month's last day where it is shorter (2024-01-31 plus one month is 2024-02-29). | ✓ |
| An integer's count of an interval | `n.as_interval(unit)` and `n.cast("interval(unit)")` of weeks, days, hours, minutes or seconds, added to or subtracted from a date or a timestamp, are `n` times the unit's microseconds, a checked multiplication: past ±106,751,991 days (64 bits of microseconds) it raises overflow, and the report shows the issue; a NULL count gives NULL ([\#1926](https://github.com/AlexanderNenninger/sverify/issues/1926)). A column's count of months or years, added to a date or a timestamp, is added as months ([\#1925](https://github.com/AlexanderNenninger/sverify/issues/1925)); a cast of an integer to a month or year interval, and other uses of the interval, are refused. | ✓ |
| Time of day (`TIME`) | Microseconds since midnight, from 0 to a day less one microsecond. | ✓ |
| Time of day ± interval | The time plus the interval's microseconds, modulo a day (Euclidean, `Time.timeOfDay` of the sum): it wraps around midnight both ways, so `TIME '23:30' + INTERVAL 1 HOUR` is `00:30` and `TIME '00:30' - INTERVAL 1 HOUR` is `23:30`. The interval is a constant of days or less; one with months is refused. DuckDB computes the same and drops an interval's months ([`duckdb-time-plus-interval`](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-time-plus-interval.json)). | ✓ on DuckDB |
| Truncating a time of day | A floor of the microseconds to an hour, minute, second or millisecond (`Time.trunc`), which stays within the day. | ✓ on DuckDB |
| A DATE as a TIMESTAMP | DuckDB types [date_trunc](../reference/sql.Dialect.md#sverify.sql.Dialect.date_trunc) of a DATE and `DATE ± INTERVAL` as TIMESTAMPs. Of whole days or months they are a date at midnight, which the plan holds as the date; where a TIMESTAMP is needed (an output column, an aggregate) it is cast to its midnight. `DATE ± INTERVAL` of hours or less is the midnight's timestamp plus the interval. | ✓ |
| `date_diff(unit, a, b)` | DuckDB-defined. The boundaries of `unit` from `a` to `b`, as DuckDB counts them: microseconds, and milliseconds, seconds, minutes and hours floored, before 1970 too; days of the dates; weeks as 7 of those days, toward zero; months, quarters and years of the calendar. A DATE is its midnight. Other units are refused. | ✓ |
| [epoch](../reference/io.Contract.md#sverify.io.Contract.epoch), `extract(epoch …)` | The seconds since 1970-01-01, a DOUBLE: the microseconds as a double, divided by 10⁶, as DuckDB computes them. [epoch_us](../reference/sql.Dialect.md#sverify.sql.Dialect.epoch_us) is the microseconds. | ✓ on DuckDB |
| `make_date`, `last_day` | `make_date(y, m, d)`: the date by `days_from_civil`, NULL if an argument is; an error for a month or day outside the calendar, as in DuckDB, and for a year outside 1 to 9999, where DuckDB gives a date. `last_day(d)` is the last day of the month, a DATE. | ✓; `make_date` of columns on DuckDB only |
| Names and ISO parts | `dayname` and `monthname` in English, `isodow` from Monday 1 to Sunday 7, `isoyear` the year of the week's Thursday. | ✓ |
| Range | Dates: the SQL standard's, 0001-01-01 to 9999-12-31 (`Time.dayMin`, `Time.dayMax`). Every engine represents them. Date arithmetic (adding days or months) whose operand or result leaves them is an error, reported by [verify](../reference/verify.md#sverify.verify) and raised by the engines as "outside the portable profile's dates". With constant operands (TPC-H Q6's `DATE '1994-01-01' + INTERVAL 1 YEAR`) this is decided when the plan is written, and the SQL has no guard. Timestamps are those of the dates, 0001-01-01 00:00:00 to 9999-12-31 23:59:59.999999 (`Time.tsMin`, `Time.tsMax`; [calendar functions](https://github.com/AlexanderNenninger/sverify/blob/main/docs/decisions.md#d32-calendar-functions-work-on-the-references-timestamps-0001-to-9999)): [date_part](../reference/sql.Dialect.md#sverify.sql.Dialect.date_part), `strftime`, adding months, truncation to a week or longer and `date_bin` raise outside them, "outside the portable profile's timestamps". A timestamp moved by an interval or a count of microseconds may leave those years: it is the sum, and raises only more than 2⁶³ − 2 microseconds from 1970, some 292,000 years either way, or where it subtracts −2⁶³ microseconds, the counts at which engines differ. | ✓ date arithmetic and calendar functions |


# Nested: lists and structs

| Topic | Portable | Status |
|----|----|----|
| Representation | A struct is the list of its fields, in order. Equality is structural. | ✓ |
| Order of lists | Lexicographic, element by element; a proper prefix sorts first. `lt`, `gt`, `lte` and `gte` are three-valued: a NULL element that decides the result makes it NULL (`[1, NULL] < [2]` is TRUE, `[1, NULL] < [1, 3]` is NULL). In `ORDER BY` and `MIN`/`MAX`, NULL elements sort after every other value. | ✓ |
| Lambdas | `any_match`, `all_match`, [transform](../reference/transform.md#sverify.transform) and `filter` take a lambda that reads its parameter and the enclosing row, with lexical scope: a nested lambda reads its own parameter, the outer one and the row. `any_match` is TRUE if some element matches, else NULL if some result is NULL, else FALSE (`[]` gives FALSE). | ✓ |
| `UNNEST` | One row per element, none for an empty list or NULL (sverify's own extension). | ✓ |
| `list_prepend`, `[a, b]` | `list_prepend(x, l)` is `x` before `l`'s elements, NULL elements kept; a NULL `l` is empty (`BinFn.listPrepend`). A list of computed elements `[a, b]` is `list_prepend(a, list_prepend(b, []))` at the elements' common type. | ✓ on DuckDB; other engines refuse it |
| `list_concat` | The elements of both lists; a NULL list is empty, so two NULLs give `[]` (DuckDB 2.0, `BinFn.listConcat`). | ✓ on DuckDB; other engines refuse it |
| `list_contains`, `list_position` | `list_contains(l, x)`: TRUE if an element equals `x`, NULL elements equal to nothing; NULL for a NULL `l` or `x`. `list_position(l, x)`: the position from 1 of the first element equal to `x`, a NULL `x` finding the first NULL element; NULL when none is or `l` is NULL, an `INTEGER`. Lists of doubles, decimals and nested values are refused, which DuckDB compares otherwise (`-0.0 = 0.0`). | ✓ on DuckDB; other engines refuse it |
| `flatten` | The elements of a list's lists in order, a NULL inner list adding none; NULL for a NULL list (`UnFn.flatten`). DuckDB's `list(x)`, which keeps NULLs, is `flatten(array_agg([x]))`. | ✓ on DuckDB; other engines refuse it |

[Nested values](../design/nested-values.md) explains the design of lists and structs.


# Casts

| Cast | Portable | Status |
|----|----|----|
| Out of range (`BIGINT` from a wider value, `i8`…`i32` from a larger integer, a double that is NaN, infinite or out of range) | An error: `FAILURE_BEHAVIOR_THROW_EXCEPTION`. | ✓ (`badCast`) |
| Double or decimal to integer | Truncates toward zero. Monotone, so a double's bounds bound the integer: a computed double within its error bound `[x − ε, x + ε]` ([float bounds in contracts](../design/float-bounds.md#in-contracts)) casts to `[trunc(x − ε), trunc(x + ε)]`. DuckDB's own cast rounds a double half to even and a decimal half away from zero (`CAST(2.5::DOUBLE AS INTEGER)` is 2, `CAST(2.5 AS INTEGER)` is 3, [duckdb-R9](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-R9.json)), so the SQL lift reads `CAST(x AS BIGINT)` of a double or decimal as DuckDB's value, not the truncation ([D54](https://github.com/AlexanderNenninger/sverify/blob/main/docs/decisions.md#d54-the-lift-refines-the-dialect)), and refuses a narrower integer target, naming `CAST(round(x) AS …)`, `floor` and `ceil` (`round` rounds half away from zero, so it differs from DuckDB's cast at `2.5`); the SQL writers truncate a double first, `CAST(trunc(x) AS BIGINT)`. | ✓ |
| `TRY_CAST` (`failureBehavior: RETURN_NULL`) | NULL where the cast would raise, and then no error: a double to an integer (NaN, `±∞`, outside 64 bits), an integer to a narrower one, and a string (below). `TRY_CAST` to a DECIMAL and of a DECIMAL to an integer are refused. | ✓ on DuckDB |
| A string to a BIGINT, DOUBLE, BOOLEAN, DATE or TIMESTAMP | DuckDB-defined. DuckDB's rules ([`duckdb-cast-varchar`](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-cast-varchar.json)): spaces around dropped; numbers with a sign, fraction and exponent, a BIGINT rounding the exact decimal half away from zero, a DOUBLE correctly rounded; `true`/`t`/`yes`/`y`/`1` and `false`/`f`/`no`/`n`/`0` in any case; dates and timestamps in ISO form. `CAST` raises on a string DuckDB rejects, and is not NULL for a string; `TRY_CAST` is NULL there. A narrower integer is the BIGINT cast down. Black boxes ([Black boxes](#black-boxes)); a string to a DECIMAL is refused, tracked in [issue \#27](https://github.com/AlexanderNenninger/sverify/issues/27). | ✓ on DuckDB |
| Decimal to a smaller scale | Rounds half away from zero. | ✓ |
| Integer to decimal | Exact; an error if it doesn't fit the precision. | ✓ |
| Double to decimal | `round(x · 10ˢ)` computed in doubles, half away from zero (`-2.675` gives `-2.68`). It raises for NaN and `±∞`, and where the rounded product isn't below `10ᵖ` in magnitude, as a number and as a double: `1e28` has no `DECIMAL(38, 10)`, since its product is the double nearest `10³⁸` ([duckdb-cast-double-decimal](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-cast-double-decimal.json)). Monotone, so a double's bounds bound the decimal, and [verify](../reference/verify.md#sverify.verify) reports no failed cast where the casts of the bounds fit (`FloatCode.toDecimal?_between`). | ✓ |
| Decimal to double | The nearest double, halves to even: within `2⁻⁵³` of the decimal, relatively (`FloatCode.ofDecimal_rel`), and monotone. | ✓ |
| Integer to double | The nearest double, halves to even: exact up to `2⁵³` in magnitude (`FloatCode.ofInt_exact`), within `2⁻⁵³` relatively beyond (`FloatCode.ofInt_rel`), and monotone (`ofInt_mono`). An integer up to `2⁵³` survives the round trip to a double and back (`FloatCode.toInt?_ofInt`). | ✓ |
| `typeof` | Of a column, a string constant: DuckDB's name of the column's type (`BIGINT`, `DECIMAL(10,2)`, `VARCHAR[]`; [`duckdb-typeof-names`](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-typeof-names.json)), whichever engine runs the plan, so every engine gives the same string. The Ibis producer folds it before the plan is checked. Of an expression, or of a struct or map, it is refused: DuckDB infers that type its own way. Of a timestamp column of scale 0 or 3 (`timestamp(0)`, `timestamp(3)`) it is refused too: the run reads such a column as microseconds, so its type there is `TIMESTAMP`, which the declared type's name does not say ([D61](https://github.com/AlexanderNenninger/sverify/blob/main/docs/decisions.md#d61-timestamp-precisions)). The message's exit is to write the type's name as a constant. | ✓ |
| `date` ↔︎ `timestamp` | A date is days since 1970-01-01, a timestamp microseconds. `date` to `timestamp` is midnight (`UnFn.dateTime`), an error outside the portable profile's dates; `timestamp` to `date` rounds down, before 1970 too. A date compared with a timestamp is cast to one, as DuckDB does. | ✓ on DuckDB, Polars and Spark |
| `timestamp` to `BIGINT` | `epoch_us(ts)`: the microseconds since 1970-01-01 (`UnFn.epochUs`), the same number. | ✓ on DuckDB |
| A number to `timestamp`, in Ibis | Seconds since 1970-01-01, as Ibis reads them. An integer `x` is `as_timestamp("s")`, `x · 10⁶` microseconds. A double `x` is `x · 10⁶` computed as a double, rounded half to even, then cast to `BIGINT` microseconds: the double product rounds, not the exact `x · 10⁶`, so `2.5e-6` seconds is 2 microseconds and `1.5e-6` is 2. DuckDB's `to_timestamp` gives the same ([`duckdb-to-timestamp-double`](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-to-timestamp-double.json)). Outside 64 bits, NaN and `±∞` raise. `try_cast` and a target with a time zone are refused ([\#1922](https://github.com/AlexanderNenninger/sverify/issues/1922)). | ✓ |


# Aggregates


## Aggregates of integers

| Topic | Portable | Status |
|----|----|----|
| `avg` of integers | Follows the plan's declared output type: `fp64` is the mean as a double, `i64` is Substrait's integer `avg`, truncated toward zero (`AggFn.iavg`). The integer one lies between the smallest and largest value. Any other output type is refused. | ✓ |
| `sum` of integers | Returns `i64`; exact, checked at the end ([Errors](#errors)). | ✓ unbounded in `Rel.eval`, checked at `i64` |


## Aggregates of doubles

| Topic | Portable | Status |
|----|----|----|
| `SUM` / `AVG` | The exact sum of the values as dyadic rationals, rounded once to the nearest double, ties to even; `AVG` the exact sum divided by the count, rounded once (`floatSumCR`, `floatAvgCR`). A NaN, or `+∞` with `-∞`, gives NaN; one kind of infinity gives it; a sum past the largest double is `±∞`. The value does not depend on the order of the rows (`floatSumCR_perm`), and the mean of three `0.1` is `0.1`. Contracts and sharded sums follow the table. | ✓ order; error bounds tracked in [issue \#85](https://github.com/AlexanderNenninger/sverify/issues/85) |
| `VARIANCE` / `STDDEV` | Of a sample (`n - 1`, the default) or a population (`n`, `distribution: POPULATION`), of doubles; integers are converted first. The exact moments rounded once; each engine's own algorithm is within the plan's bound of it ([Statistical aggregates](#statistical-aggregates)): the model claims a double ≥ 0 or NULL, exactly NULL for no values and for a sample of one value. A NaN passes through; an infinite value raises, as a deviation from the mean would be NaN. | ✓ grouped, approximate; over a window on DuckDB, tested ([Windows](#windows)); the bound `report.lenses` prints bounds a `VAR_*` column, proved on DuckDB and Spark (`epsilon_var_cr`) and tested on Polars ([float bounds](../design/float-bounds.md)); Snowflake runs it on values shifted by their group's mean, a `DISTINCT` one refused; the checker keeps "a double ≥ 0 or NULL" |
| `COVAR_SAMP` / `COVAR_POP` / `CORR` | Of pairs of doubles (integers converted), rows with a NULL in either skipped (`BinFn.pair`). The exact co-moments rounded once; each engine's own algorithm is within the plan's bound of it ([Statistical aggregates](#statistical-aggregates)): the model claims a double or NULL. NULL for no pairs, for a sample covariance of one pair, and for `CORR` of fewer than two pairs or of a side whose values are all equal, as the SQL standard says (DuckDB's own `CORR` gives NaN there, and so does the SQL lift with `semantics="duckdb"`, `duckdb-corr`). An infinite value raises, as a deviation from the mean would be NaN. | ✓ grouped, on DuckDB; the bound `report.lenses` prints bounds a `COVAR_*` column from the pair's two ranges (`epsilon_cov_cr`), and gives `CORR` none: its error grows as a side's variance shrinks; other engines refuse it; refused over windows |
| `MIN` / `MAX` of doubles | By the order `-∞ < … < +∞ < NaN`, with one zero and one NaN. Where a group holds both zeros, or NaNs of both signs, either member may be returned. | ✓ on DuckDB and Polars, whose `max` skips NaN, by the shim `max_nan_greatest` |

Contracts get exact signs for `SUM` and `AVG` of doubles: a `SUM` or `AVG` of values `≥ 0` is `≥ 0`. For inputs with a row cap (`sv.max_rows(n)`, `n ≤ 2³²`) and values within `2⁴⁰⁰`, they also get the interval of the exact result widened by half an ulp (`floatSumCR_mem`, `floatAvgCR_mem`, proved without axioms). An engine adds in its own order, within the plan's bound of this value (`epsilon_sum_cr` in [float bounds](../design/float-bounds.md)). `sv.approx` states a postcondition up to that rounding. A sharded or parallel sum may differ in the last bits, so `--shard` refuses it unless `reproducible=` accepts a tolerance on doubles, and `tolerance=True` reports a proved bound on the difference (`floatSplit_sum`).


## Statistical aggregates

Engines compute `VAR_*`, `STDDEV_*`, `COVAR_*` and `CORR` with different algorithms, none documented. DuckDB 2.0 and Spark 4.3 use Welford's update with Chan's merge. Polars 2.2 uses a two-pass per block of 128 values when ungrouped, and Welford when grouped. The facts are in `engines/*/facts/`, ids `duckdb-var-stddev`, `duckdb-covar`, `duckdb-corr`, `polars-var-std-streaming`, `polars-cov`, `polars-corr`, `spark-var-stddev`, `spark-covar` and `spark-corr`.

The portable semantics picks none of these algorithms. Its value is the exact moments rounded once (`varOf`, `covOf`, `corrOf`): one value, whatever the order of the rows. The generic properties below are what an engine's algorithm may give (`StatProps` in `core/Sverify/Core/StatProps.lean`, `StatAlgo` in `AllowedP.lean`), and each engine is within the plan's bound of the portable semantics. They hold for `n ≤ 2³²` finite values at most `2³⁹⁸`. They use `u = 2⁻⁵³`, `tiny = 2⁻¹⁰²²`, the exact co-moments `C = Σxy − Σx · Σy / n`, `S_xx` and `S_yy`, and `Q' = Σ (|xᵢ| + tiny)²` of each side:

- `NULL` for no values and for a sample of one value; for `CORR`, for fewer than two pairs and for a side whose values are all equal.
- A variance or deviation is `≥ 0`.
- `VAR_*` is within `τ = (160 n u √(Q' S) + 3970 n² u² Q' + 800 n² u · tiny) / d` of `S / d`, `d = n − 1` for a sample, `n` for a population (`varTol`).
- `COVAR_*` is within `(71 n u (√(Q'_x S_yy) + √(Q'_y S_xx)) + 15 n u √(S_xx S_yy) + 3970 n² u² √(Q'_x Q'_y) + 800 n² u · tiny) / d` of `C / d` (`covTol`).
- `STDDEV_*` is within `(1 ± u)` of `√(V ± τ)`.
- `|CORR| ≤ 1 + 3E/L + 8u`, `E = 447 n u R + 11883 n² u² (Q'_x + Q'_y) + 2379 n² u · tiny` (`corrErr`), where `R` is at least `√(Q' S)` of each side, `√(Q'_x S_yy)`, `√(Q'_y S_xx)` and `√(S_xx S_yy)`, when the co-moments of both sides are at least `L ≥ 8E`. Without such a lower bound `CORR` can be any double; the writers clamp each engine's to `[−1, 1]`.

The bounds scale with the spread of the values: for values near `10⁶` that vary by about `1`, the variance of `10⁶` of them is within about `2 · 10⁻²`. `StatProps` states each square root by a rational witness above it, so the core needs no square roots.

The bounds are proved for the two-pass algorithm and for DuckDB's Welford update with Chan's merge in any tree ([float bounds](../design/float-bounds.md)). A property test checks DuckDB's results against them (`tests/test_float_bounds.py`). The textbook formula `Σx² − (Σx)²/n` cancels and is outside them.

A NaN or an infinity among the values gives the portable profile's own value. Finite values outside the range above (`Stat.fits`) allow any double, since an engine's algorithm may overflow on the way or round differently there. For example, `var_pop([1e150, 3e150])` is `1.0000000000000002e+300` exactly rounded, and `9.999999999999999e+299` on DuckDB and streaming Polars ([D30](https://github.com/AlexanderNenninger/sverify/blob/main/docs/decisions.md#d30-statistical-aggregates-are-correctly-rounded-exact-moments)).

An engine profile may name a stricter algorithm (`Profile.statAlgo`, `Profile.sumAlgo`, `AggAlgo`). Without one, the generic properties hold, and no profile names one yet. Engines differ from the portable semantics where it raises. DuckDB and Polars give NaN for an infinite value and for `CORR` with a zero variance, and Spark gives NULL for the latter.


## Quantiles, mode and arg_min

Quantiles, `MODE`, `ARG_MIN` and `ARG_MAX` need every value of a group. NULLs are skipped, no values give NULL, and `DISTINCT` and `FILTER` apply as for the other aggregates. A quantile's fraction `q` is an exact constant decimal in `[0, 1]` (`0.1` is one tenth). The frontends write it as a DECIMAL literal, which DuckDB reads exactly. Approximate quantiles are refused, tracked in [issue \#469](https://github.com/AlexanderNenninger/sverify/issues/469).

| Topic | Portable | Status |
|----|----|----|
| `QUANTILE_DISC(x, q)` | Of the `n` values in `ORDER BY` order (doubles: `-∞ < … < +∞ < NaN`), the one at position `⌈n·q⌉`, counting from 1, and the first where `n·q ≤ 1` (`discIndex`). Any type `MIN` takes; the result has the argument's type and is one of its values, so contracts keep the argument's range. DuckDB's `QUANTILE` and the `MEDIAN` of a value that is not a number are `QUANTILE_DISC(x, 0.5)`. | ✓ on DuckDB (`duckdb-quantile-disc`); other engines refuse it; refused over windows |
| `QUANTILE_CONT(x, q)`, `MEDIAN(x)` | Of doubles, integers converted first; the result is a double. With `lo` and `hi` the values at 0-based positions `⌊(n−1)·q⌋` and `⌈(n−1)·q⌉`: `lo` where they coincide, else a double between `lo` and `hi` (`contAllowed`). Engines round the interpolation their own way; the model computes DuckDB's `lo·(1−d) + hi·d`, `d = frac((n−1)·q)`, kept between the two. Contracts know the result lies within the argument's range. `MEDIAN` is `QUANTILE_CONT(x, 0.5)`. Between `lo = -∞` and `hi = +∞` the interpolation is NaN (IEEE, DuckDB), a NaN created from numbers: the portable semantics raises there, a domain error ruled out by a precondition ([the portable semantics tightens where it stays practical](https://github.com/AlexanderNenninger/sverify/blob/main/docs/decisions.md#d21-tighten-the-reference-where-it-stays-practical)). DECIMAL, DATE and TIMESTAMP arguments are refused (DuckDB interpolates them in their own types). | ✓ on DuckDB, which may round past the neighbours: the written SQL clamps, and raises where the interpolation is NaN and no value is (`duckdb-quantile-cont-interpolation`); other engines refuse it |
| `MODE(x ORDER BY …)` | The most frequent value; of the values that tie, the first in the aggregate's own `ORDER BY`, rows tied there in list order (`modeOf`). Refused without an `ORDER BY` for now, as DuckDB's ties then follow its scan; the portable semantics allows any of the most frequent values there, and the refusal goes when each engine's [mode](../reference/sql.Dialect.md#sverify.sql.Dialect.mode) has a fact that says it returns one of them. `MODE(x ORDER BY x)` takes the smallest of the most frequent values, and Ibis's [mode()](../reference/sql.Dialect.md#sverify.sql.Dialect.mode) is written so; a report is [deterministic](../reference/types.Route.md#sverify.types.Route.deterministic) when the order includes `x`'s column, or when the group's and the order's columns contain a key. | ✓ on DuckDB (`duckdb-mode-ties`); other engines refuse it |
| `ARG_MIN(x, y)` / `ARG_MAX(x, y)` | `x` at the row with the smallest (largest) `y`, over the rows where neither is NULL: `FIRST(x ORDER BY y)` (`DESC`) with the filter `y IS NOT NULL`, which the parser makes it. `y` is a column. The result is one of `x`'s values. Ties are the engine's, as for `FIRST`: a report is [deterministic](../reference/types.Route.md#sverify.types.Route.deterministic) only when the group's and `y`'s columns contain a key. | ✓ on DuckDB (`duckdb-arg-min-nulls`); other engines refuse it |


## Aggregates of decimals

The rules for decimals are in [Decimals](#decimals).

| Operation | Result type | Notes | Status |
|----|----|----|----|
| `MIN`, `MAX` | the argument's type |  | ✓ |
| `SUM` | `DECIMAL(min(38, p + 10), s)` | Exact; raises past the precision, an inferred assumption like integer `SUM` overflow. | ✓ |
| `AVG` | `DECIMAL(p + 4, s + 4)` | Rounded half away from zero. A precision over 34 or a scale over 34 is refused, since the result must fit 38 digits; cast the argument to `DECIMAL(34, s)` or narrower first. | ✓ |
| `AVG` with an `fp64` result (DuckDB's type) | `fp64` | The exact sum converted to a double, divided by the count as a double (`CAST(n AS DOUBLE)`); NULL without values. DuckDB's native `AVG` divides once and may differ in the last bit. Over a window too. | ✓ |


## NULLs and order

| Topic | Portable | Status |
|----|----|----|
| Aggregates | NULLs are skipped. `COUNT` of no rows is 0, and a [black box](#black-boxes) aggregate gives its row's `empty`; every other aggregate of no rows is NULL. Without grouping keys, an empty input still gives one row; with keys, none. | ✓ |
| `FIRST` / `LAST` | The first or last non-NULL value in the aggregate's own `ORDER BY`, NULL without one. Rows tied in the order go in list order, so a report is [deterministic](../reference/types.Route.md#sverify.types.Route.deterministic) only when the group's and the order's columns contain a key. Without an `ORDER BY` every row ties (any row's value, as in Ibis's `distinct(on=)`), and an engine may take each measure's value from a different row. | ✓ on DuckDB; other engines refuse it |
| `FIRST` / `LAST` / `list` in SQL | DuckDB's `first(x ORDER BY …)`, `last(x …)` and `list(x …)` (`array_agg`) keep NULLs: the lift aggregates `[x]`, never NULL, and takes `first([x])[1]` or `flatten(array_agg([x]))`. DuckDB then runs its own `first(x)`, which keeps the sign of a zero and of a NaN in a `DOUBLE`. Over a list, a struct or a `FLOAT` with an `ORDER BY` DuckDB may give another zero or NaN of the same class, so a run there is refused where the postcondition or the rest of the query tells them apart. `bool_and` and `bool_or` are `MIN` and `MAX` of booleans. | ✓ on DuckDB; other engines refuse it |
| `STRING_AGG` | The non-NULL strings in the aggregate's own `ORDER BY`, joined by a constant separator; NULL without one. Without an `ORDER BY` every row ties, and the strings may come in any order. It is determined as `FIRST` is: ties go in list order, so a report is [deterministic](../reference/types.Route.md#sverify.types.Route.deterministic) only when the group's and the order's columns contain a key. A contract sees some string or NULL, and a postcondition is proved for every order the ties allow ([Tie order and determinism](#tie-order-and-determinism)). | ✓ on DuckDB; other engines refuse it |


# Windows

| Topic | Portable | Status |
|----|----|----|
| `NTILE(k)` | The SQL standard's buckets: of `n` rows, the first `n % k` buckets hold `⌊n / k⌋ + 1` rows and the rest `⌊n / k⌋`; with fewer rows than buckets, a bucket for each row (`ntileOf`). Between 1 and the row's number, proved. | ✓ on DuckDB, Spark, Snowflake and Polars |
| `FIRST_VALUE(x IGNORE NULLS)`, `LAST_VALUE(…)` | The frame's first (last) non-NULL `x` in the window's order, NULL without one: the measure `FIRST` (`LAST`) over the frame, whose rows come in that order (`Parse.parseWindow`). Last observation carried forward is `LAST_VALUE(x IGNORE NULLS)` over `ROWS UNBOUNDED PRECEDING`. | ✓ on DuckDB; other engines refuse it |
| `RANGE` frames with an `INTERVAL` | A constant interval of days or less, over one timestamp (in microseconds) or date (whole days) sort key; months and years have no fixed length and are refused. | ✓ |
| `SUM` and `AVG` of doubles over a frame | The measure over the frame's rows, as the aggregate. | ✓: the engine's own sum, within the plan's bound for the input's row cap. Each engine's window algorithm (`window_sum_algo`) sums the frame's values: DuckDB a segment tree, a running sum or each frame anew (duckdb-window-sum-order), Polars each frame anew (polars-window-agg), Spark each frame anew or a running sum (spark-window-agg); the probe is `sverify_dev.probe_window_sums`. Snowflake's SQL claims no class (its window algorithm has no public fact) |
| `VARIANCE` / `STDDEV` over a frame | `varOf` of the frame's doubles: the exact moments rounded once. NULL, NaN and an infinity as for the aggregate. | ✓ on DuckDB, its own `VAR_*` or `STDDEV_*` clamped at `0`, with no bound on the column: a run is tested; other engines refuse it; `COVAR_*` and `CORR` over a frame are refused |


# Relations

| Topic | Portable | Status |
|----|----|----|
| Bags | A relation is a list of rows read as a bag: two relations are equal when they are permutations of each other (`Rel.Equiv`). | ✓ |
| Operators | [read](../reference/odcs.read.md#sverify.odcs.read), [values](../reference/sql.Dialect.md#sverify.sql.Dialect.values), `filter`, `project`, [emit](../reference/openlineage.Lineage.md#sverify.openlineage.Lineage.emit), `cross`, inner and left `join`, `semi` and `anti`, `fetch`, `orderBy`, `distinct`, `aggregate` (one grouping set), `window`, `unnest`, `UNION ALL`. | ✓ |
| Set operations | `UNION ALL` is bag union and `UNION DISTINCT` is `distinct` of it. The SQL lift writes `INTERSECT` and `EXCEPT` as the left rows with (without) an equal right row, NULLs equal, by a semi (anti) join, and `DISTINCT`; with `ALL` it numbers each side's equal rows (`ROW_NUMBER() OVER (PARTITION BY` every column`)`) and joins on the number too, so `m` and `n` copies leave `min(m, n)` and `max(m − n, 0)`. The window has no order, but the rows it ties are equal, so `INTERSECT ALL` and `EXCEPT ALL` are deterministic without keys (`Rel.window_allColumns`). Substrait's `SET_OP_INTERSECTION_*`/`SET_OP_MINUS_*` are not read yet. | ✓ |
| Ties | Any order: rows that tie in a sort or a window's order, the rows a `fetch` takes and the rows `FIRST`, `STRING_AGG` and `MODE` take where their order ties (`Rel.OrderAllowed`). [Tie order and determinism](#tie-order-and-determinism) gives the proofs, `Rel.eval`'s order, [deterministic](../reference/types.Route.md#sverify.types.Route.deterministic) and the refusals under `rows="sequence"`. | ✓ |
| Sort keys | A key states where NULLs go with `SORT_DIRECTION_{ASC,DESC}_NULLS_{FIRST,LAST}`. A sort relation's key may also leave it open: an `UNSPECIFIED` or missing direction puts NULLs last, in both directions, and `CLUSTERED` keeps equal keys adjacent with the groups in any order. A window's or a measure's key must state its direction. The Ibis producer and the SQL writer always write all four parts. | ✓ (`parseSortKey`) |


# Black boxes

DuckDB functions that are hard or pointless to model exactly are black boxes: one row each in a table, `core/Sverify/Core/BlackBox.lean`, which the lift and the writers read through `python/src/sverify/black_box.py`.

| Topic | Portable | Status |
|----|----|----|
| The table | A row gives the function's name, its argument and result types (an integer, a double, a string, a boolean, a date, an `atom`, which is an integer, string or boolean, a timestamp, a list of doubles, of integers or of strings, or any value), how it treats NULL (a scalar is strict or not; an aggregate skips NULLs and gives `empty` without values), whether it may raise, and its laws: `nonNull`, `atLeast k`, `atMost k`. A double's bounds are on its code (`atLeast 0` is `≥ +0.0`). | ✓ |
| Meaning | A black box is a row of the black-box catalogue an engine package supplies (`Boxes`; DuckDB's, `Boxes.duckdb`, has its functions as `opaque` constants, `rawScalar` and `rawAgg`). The model's value is the row's function where it keeps the row's laws, and the row's `sample` elsewhere, so each law is a theorem (`BlackBox.Scalar.call_ok`, `Aggregate.call_ok`), from the catalogue's well-formedness (`Boxes.WF`, proved for DuckDB's by `decide`), with no axiom. That DuckDB computes the model's function, and so keeps the laws, is the trusted part, in `Impl.Faithful` and the profile's agreement with the engine ([Trusted assumptions](#trusted-assumptions)). | ✓ |
| Contracts | The range analysis knows a black box's result only from its type and laws (`BlackBox.lawsAbs`): `entropy(x) >= 0`, `base64(encode(s)) IS NOT NULL` for a non-NULL `s`, `strlen(s) >= 0`, `yearweek(d) <= 588158053` and `array_cosine_similarity(a, b) >= -1` are proved. | ✓ |
| Errors | A scalar that may raise reports a domain error (`Issue.domain`) on the arguments it raises on, which the function decides (`rawRaises`). An aggregate that may raise reports one on the groups it raises on (`rawAggRaises`), as a variance of an infinity does (`AggFn.makesNan`). | ✓ |
| Plans | A call is the extension function of the row's name under the URN `extension:io.sverify:black_box`, anchors 700-799 (`frontend/Sverify/Frontend/Write.lean`). One or two arguments for a scalar, one for an aggregate, which is not decomposable (shards refuse it) and not over a window yet. | ✓ |
| `base64` | `base64(encode(s))` (also `to_base64`): the UTF-8 bytes of a string in base64. Strict, and not NULL for a string. The checker evaluates it. | ✓ on DuckDB; other engines refuse it |
| `printf`, [format](../reference/io.Contract.md#sverify.io.Contract.format) | `printf(fmt, x)` (C's format strings) and `format(fmt, x)` (`{}` fields) of one integer, string or boolean. Strict; raise where a field does not fit the value or has none, which [verify](../reference/verify.md#sverify.verify) reports as a domain error; a string where they do not. A double or a date is refused: the model's value of either is an integer, which the function could not tell apart from one (`duckdb-printf`). More values are refused. The checker does not evaluate them. | ✓ on DuckDB; other engines refuse them |
| [octet_length](../reference/sql.Dialect.md#sverify.sql.Dialect.octet_length), `strlen` | `octet_length(encode(s))` and `strlen(s)`: the number of UTF-8 bytes of a string. Strict, not NULL for a string, and at least 0. The checker evaluates them. | ✓ on DuckDB, Polars and Spark |
| `signbit` | `signbit(x)` of a double: its sign bit, TRUE for `-0.0` and a negative NaN. Strict, and not NULL for a double. The portable profile's doubles keep a zero's sign and have one NaN, so the checker evaluates it everywhere but at NaN and refuses to print rows there (`duckdb-signbit`). | ✓ on DuckDB; other engines refuse it |
| `yearweek` | `yearweek(d)` of a date: its ISO year times 100 plus its ISO week, the week subtracted in the years up to 0 (`duckdb-yearweek`). Strict, between -587764053 and 588158053, and NULL for an infinite date and before 5877641-01-04 BC, where DuckDB raises (as [date_part](../reference/sql.Dialect.md#sverify.sql.Dialect.date_part) is NULL outside chrono's dates). The checker evaluates it. | ✓ on DuckDB; other engines refuse it |
| `weekday` | `weekday(d)` is `dayofweek(d)`, `date_part('dow', d)`: modelled exactly, Sunday 0. | ✓ |
| Vectors | `list_cosine_similarity`, `list_cosine_distance`, `list_distance`, `list_inner_product` (also `list_dot_product`), `list_negative_inner_product` and `array_cross_product` of two lists of doubles. Strict; raise where a list holds a NULL or the two differ in length (the cross product: are not of length 3). The similarity is at least `-1.0` and the cosine distance at least `+0.0`: NULL for empty lists, NaN for a zero vector or one with NaN or an infinity, so neither has an upper bound. The distance is not NULL and at least `+0.0`; the inner products and the cross product are not NULL (`duckdb-list-vectors`). The model has no fixed-size ARRAY, so DuckDB's `array_cosine_similarity`, `array_distance`, `array_inner_product`, … are read as the functions of lists. The checker does not evaluate them. | ✓ on DuckDB; other engines refuse them |
| `list_sum` | `list_sum(l)` of a list of integers: the sum of its values, NULLs skipped, NULL without any. DuckDB's is a HUGEINT; the model's a BIGINT, which raises past its range, as `SUM` (`duckdb-list-sum`). The checker evaluates it. Of doubles it is refused. | ✓ on DuckDB; other engines refuse it |
| `list_extract`, `array_value` | `list_extract(l, i)`, [list_element](../reference/sql.Dialect.md#sverify.sql.Dialect.list_element) and `array_extract` of a list are `l[i]`, and `array_value(a, …)` is the list literal `[a, …]`: modelled exactly, with their limits (a constant index, constant elements). | ✓ |
| `bit_count` | `bit_count(x)` of a BIGINT: the 1 bits of its 64-bit two's complement. Strict, not NULL, in \[0, 64\]. DuckDB counts the bits of the argument's own width, so narrower integers are refused. The checker evaluates it. | ✓ on DuckDB; other engines refuse it |
| `string_split` | `string_split(s, sep)` (also `str_split`): the pieces of `s` between the occurrences of `sep`, found left to right without overlapping, a list of strings. Its characters (code points) for `sep = ''`, and `['']` for `s = ''`. NULL for a NULL `s`, and `[s]` for a NULL `sep`, so not strict; not NULL otherwise. The checker evaluates it. | ✓ on DuckDB; other engines refuse it |
| Casts from VARCHAR | `varchar_bigint`, `varchar_double`, `varchar_boolean`, `varchar_date` and `varchar_timestamp` are `CAST(s AS …)` of a string: strict, raising on a string DuckDB rejects, and not NULL. Their `try_` rows are `TRY_CAST`: strict, never raising, NULL there (`duckdb-cast-varchar`). The checker evaluates them on a subset (`engines/duckdb/Sverify/DuckDB/VarcharCasts.lean`): numbers without `_`, hexadecimal or binary, ISO dates of the years 1 to 9999 and times to 23:59:59, and the strings DuckDB rejects for sure; elsewhere it refuses to print rows. | ✓ on DuckDB; other engines refuse them |
| `age` | `age(a, b)` is an INTERVAL of months, days and microseconds, which the model lacks; `age(ts)` reads the clock. Refused, tracked in [issue \#328](https://github.com/AlexanderNenninger/sverify/issues/328). | Refused |
| `entropy` | `entropy(x)` of any type: the Shannon entropy, in bits, of the counts of the distinct values; `0.0` without values. Not NULL and at least `+0.0`. The checker does not evaluate it, so `substrait-check` refuses to print rows of a plan with it. | ✓ on DuckDB; other engines refuse it |
| Statistical aggregates | `product`, `kahan_sum` (also `fsum`, `sumkahan`), `favg`, `sem`, `mad`, `kurtosis`, `kurtosis_pop` and `skewness` of doubles, integers converted as DuckDB converts them. NULL without values. `product`, `kahan_sum` and `favg` are not NULL over values; `sem` and `mad` are not NULL and at least `+0.0`. `kurtosis`, `kurtosis_pop` and `skewness` are NULL for few or equal values and raise on an infinity, NaN, or a value whose fourth (third) power overflows (`duckdb-moments`). `mad` of a DECIMAL or a temporal type is refused. `histogram` (a MAP) and `weighted_avg` (two arguments) are refused (`duckdb-statistical-aggregates`). The checker does not evaluate them. | ✓ on DuckDB; other engines refuse them |


# Frontends

A plan reaches sverify as SQL, through the SQL lift, or as an Ibis expression, through the Ibis producer. What each construct then computes is in its section above.


## DuckDB SQL under the portable semantics

Sverify reads a SQL text as DuckDB's under both semantics, `semantics="portable"` (the portable semantics) and `semantics="duckdb"`: `/`, `//`, NULL order and [replace](../reference/sql.Dialect.md#sverify.sql.Dialect.replace) mean what they mean on DuckDB. The semantics decides what the functions then do.

Under `semantics="portable"`, the lift refines the dialect ([D54](https://github.com/AlexanderNenninger/sverify/blob/main/docs/decisions.md#d54-the-lift-refines-the-dialect)). Where the portable semantics gives a value, DuckDB running the same text gives that value. Where the portable semantics raises, DuckDB may give a value, and the inferred preconditions name those inputs. Where the portable semantics gives a different value, the lift refuses the construct or lists it:

- [float_to_int](../reference/sql.Dialect.md#sverify.sql.Dialect.float_to_int): `CAST(x AS BIGINT)` of a double rounds half to even on DuckDB and truncates in the portable semantics (R9). The lift reads it, under both semantics, as the cast of `round(x, rounding: TIE_TO_EVEN)` ([D55](https://github.com/AlexanderNenninger/sverify/blob/main/docs/decisions.md#d55-a-sql-cast-of-a-double-to-an-integer-rounds-half-to-even-as-a-composition), \#322). Narrower integer targets are refused; the hint names `CAST(x AS BIGINT)` and `CAST(round(x) AS INTEGER)`, or whichever type you wrote, which needs a bound on `x` that fits the type.
- A cast of a decimal to an integer rounds half away from zero on DuckDB. The lift reads it, under both semantics, as the rescale to scale 0 (which rounds half away from zero) and the exact cast (#322).
- `CAST(DECIMAL(p, p) AS VARCHAR)`: DuckDB prints `.500` and the portable semantics `0.500`, so the lift refuses it, under both semantics. The message names the cast to `DECIMAL(p + 1, p)` first ([D72](https://github.com/AlexanderNenninger/sverify/blob/main/docs/decisions.md#d72-decimal-text), ruling 245).
- `corr_degenerate`: `corr` of one pair or of a side whose values are all equal is NULL here and NaN on DuckDB. `Report.dialect_differences` lists it.
- `list_contains_null_needle`: `list_contains([], NULL)` is NULL here and FALSE on DuckDB 2.0.1 (NULL at 2.0.0); every other list gives NULL. The report lists each `list_contains` whose needle is not a literal, under every semantics: the plan gives NULL, and the SQL run natively on 2.0.1 gives FALSE.
- `list_null_order`: an ordering comparison of lists (`<`, `<=`, `>`, `>=`, `BETWEEN`, [greatest](../reference/sql.Dialect.md#sverify.sql.Dialect.greatest), [least](../reference/sql.Dialect.md#sverify.sql.Dialect.least)) is lexicographic, and a NULL element against a value makes it NULL here; DuckDB orders the NULL last. `[1,2] < [1,NULL,3]` is NULL here and TRUE on DuckDB (R11, \#2163). The report lists each such comparison, under every semantics, unless every operand is a constant list without a NULL element. Under the portable semantics the comparison is proved, and a run on DuckDB gives the NULL. Under `semantics="duckdb"` a plan with one isn't proved, since the plan's NULL isn't DuckDB's value: the report names `list_null_order` as open. Nor is it proved under `"substrait"`. Under `"polars"` and `"spark"` the verdict is the portable one and stays proved, and `Report.meaning`, the engine's own, isn't ([\#5628](https://github.com/AlexanderNenninger/sverify/issues/5628)).
- `decimal_compare_cast`: a comparison (`=`, `<`, `BETWEEN`, `IS DISTINCT FROM`, `NULLIF`, a `CASE` value) of two decimals, or of a decimal and an integer, compares the exact values here. DuckDB casts both sides to one `DECIMAL(38, s)` and raises on a value that does not fit ([duckdb-coerce-int-decimal](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-coerce-int-decimal.json)). The report lists a comparison whose common type needs more than 38 digits, a constant counted at its own digits, under every semantics. A run through sverify compares the exact values and doesn't raise; the query as written, run in DuckDB, can.

An entry of `Report.dialect_differences` doesn't change the verdict by itself. It covers the DuckDB SQL inside an Ibis transformation too: an `sv.sql` step, Ibis's own `Table.sql`, and a condition written as SQL. Without any, it is empty. Under `semantics="duckdb"` it holds only `list_contains`, `list_null_order` and `decimal_compare_cast`.


## What the SQL lift reads

`sv.sql` reads DuckDB's SQL by default.

DuckDB's SQL:

- Queries: `SELECT` (also FROM-first, `* EXCLUDE`, `* REPLACE`), `WHERE`, `DISTINCT`, `ORDER BY` with `NULLS FIRST`/`LAST`, constant `LIMIT` and `OFFSET`, non-recursive `WITH`, and `UNION`, `INTERSECT` and `EXCEPT`, with or without `ALL`.
- Sources: the input tables, subqueries, `VALUES`, [range](../reference/engines.parts.PartsState.md#sverify.engines.parts.PartsState.range) and `generate_series` with constant bounds, `UNNEST` of one list (in `FROM` or the select list) and `UNPIVOT` of one value column.
- Joins: inner, left, right, full, cross, semi and anti, with `ON`, `USING` or `NATURAL`; `ASOF` and `ASOF LEFT`, with an `ON` of equalities and exactly one of `>=`, `>`, `<=` or `<` that compares a left and a right expression (no `USING`).
- Subqueries: uncorrelated scalar, `IN` and `EXISTS`; correlated `[NOT] EXISTS` and `[NOT] IN` as conjuncts of `WHERE`; correlated scalar subqueries of an aggregate per key.
- Grouping: `GROUP BY` of expressions or positions, `GROUP BY ALL`, `ROLLUP`, `CUBE`, `GROUPING SETS`, `GROUPING()` and `HAVING`.
- Aggregates: `count` (also `count(*)`), `sum`, `avg`, `min`, `max`, `bool_and`, `bool_or`, `variance`, `var_samp`, `var_pop`, `stddev`, `stddev_samp`, `stddev_pop`, `covar_samp`, `covar_pop`, `corr`, `median`, `quantile_cont`, `quantile_disc` and [quantile](../reference/sql.Dialect.md#sverify.sql.Dialect.quantile) with a constant fraction, [mode](../reference/sql.Dialect.md#sverify.sql.Dialect.mode) with an `ORDER BY`, `arg_min`, `arg_max` (`min_by`, `max_by`), [string_agg](../reference/sql.Dialect.md#sverify.sql.Dialect.string_agg) (`group_concat`), `list` (`array_agg`), `first`, `last`, `any_value` and `arbitrary`; `DISTINCT` of one value and `FILTER (WHERE …)`.
- Windows: `PARTITION BY`, `ORDER BY`, `ROWS` and `RANGE` frames (an integer offset, or an `INTERVAL` of days or less over a date or timestamp), `WINDOW w AS (…)` and `QUALIFY`. The functions are `row_number`, `rank`, `dense_rank`, `percent_rank`, `cume_dist`, `ntile(k)`, `lag` and `lead` with a constant offset, `first_value`, `last_value` (also `IGNORE NULLS`), `nth_value`, and `count`, `sum`, `avg`, `min`, `max` and the variance family over a frame.
- Logic and numbers: comparisons, `AND`, `OR`, `NOT`, `IS [NOT] NULL`, `IS [NOT] DISTINCT FROM`, `BETWEEN`, `IN` lists, `CASE`, `IF`, `COALESCE`, `NULLIF`, `+`, `-`, `*`, `/`, `//`, `%`, `power` (`**`), [abs](../reference/types.Within.md#sverify.types.Within.abs), `round`, `floor`, `ceil`, `sign`, `isnan`, [greatest](../reference/sql.Dialect.md#sverify.sql.Dialect.greatest), [least](../reference/sql.Dialect.md#sverify.sql.Dialect.least), `sqrt`, `exp`, `ln`, `log`, `log10`, `log2`, `sin`, `cos`, `tan`, `asin`, `acos`, `atan`, `radians` and `degrees`.
- Strings: `length` (`char_length`), [upper](../reference/types.ColumnFacts.md#sverify.types.ColumnFacts.upper), [lower](../reference/types.ColumnFacts.md#sverify.types.ColumnFacts.lower), [trim](../reference/sql.Dialect.md#sverify.sql.Dialect.trim), `ltrim`, `rtrim`, [substring](../reference/sql.Dialect.md#sverify.sql.Dialect.substring), `strpos` (`instr`, [position](../reference/errors.ConditionFailure.md#sverify.errors.ConditionFailure.position)), `contains`, `starts_with` (`prefix`), `ends_with` (`suffix`), `LIKE`, `ILIKE`, `||`, `concat`, `concat_ws`, [replace](../reference/sql.Dialect.md#sverify.sql.Dialect.replace), [repeat](../reference/sql.Dialect.md#sverify.sql.Dialect.repeat), `left`, `right`, `lpad`, `rpad`, `split_part`, `ascii`, `levenshtein`, `md5`, `sha256`, `regexp_matches`, `regexp_full_match`, `regexp_extract` and `regexp_replace`.
- Dates and timestamps: [date_trunc](../reference/sql.Dialect.md#sverify.sql.Dialect.date_trunc), `EXTRACT`, [date_part](../reference/sql.Dialect.md#sverify.sql.Dialect.date_part), `year` to `second`, `dayofweek`, `dayofyear`, `isodow`, `isoyear`, `weekday`, `dayname`, `monthname`, `last_day`, `make_date`, a constant `INTERVAL` added or subtracted, `DATE - DATE`, `datediff`, [epoch](../reference/io.Contract.md#sverify.io.Contract.epoch), `epoch_ms`, [epoch_us](../reference/sql.Dialect.md#sverify.sql.Dialect.epoch_us), `strftime`, `time_bucket`, `AT TIME ZONE 'UTC'`, `CURRENT_DATE` and `CURRENT_TIMESTAMP`. A plan that reads the clock is proved for a clock from 1900-01-01 to before 3000-01-01, which the report lists under `sverify_context` and each run checks, so `CURRENT_DATE - INTERVAL 7 DAY` needs no condition ([\#4109](https://github.com/AlexanderNenninger/sverify/issues/4109)).
- Lists: `[a, b]` (`array_value`), `l[i]` (`list_extract`), `len`, `list_contains`, `list_concat`, `list_append`, `list_prepend`, `flatten`, `list_position`, `list_first` and `list_last`.
- Casts and black boxes: `CAST` as [Casts](#casts) lists and `TRY_CAST` of a string only (any other `TRY_CAST` is refused), and the functions of [Black boxes](#black-boxes).

Some refusals name what to write instead:

| Refused | Write instead |
|----|----|
| `DISTINCT ON` | `ROW_NUMBER() OVER (PARTITION BY … ORDER BY …) = 1` in a subquery |
| `LIMIT … PERCENT`, `WITH TIES` | `LIMIT n` |
| `USING SAMPLE` | sample the input before sverify reads it |
| Nested aggregates | the inner aggregate in a subquery |
| `mode(x)` | `mode(x ORDER BY x)` |
| `median` of a date or timestamp | `quantile_disc(x, 0.5)`, or a cast to `DOUBLE` |
| `median`, `quantile_cont` of a `DECIMAL` | a cast to `DOUBLE` first |
| [string_agg](../reference/sql.Dialect.md#sverify.sql.Dialect.string_agg) of a non-string | a cast to `VARCHAR` |
| A double cast to an integer narrower than `BIGINT` | `CAST(x AS BIGINT)`, or `CAST(round(x) AS …)`, `floor` or `ceil` (`round` is half away from zero, DuckDB's cast half to even) |
| `CAST(DECIMAL(p, p) AS VARCHAR)` | a cast to `DECIMAL(p + 1, p)` first |
| A cast to `TIMESTAMP_S`, `TIMESTAMP_MS` | [date_trunc](../reference/sql.Dialect.md#sverify.sql.Dialect.date_trunc) to the unit |
| A cast to or from `TIMESTAMPTZ` | `x AT TIME ZONE 'UTC'` |
| `CAST` of a non-constant string to a non-string type inside an aggregate with `FILTER` | `TRY_CAST` |
| The `~` operator | `regexp_matches(s, p)` |
| A `RANGE` frame of months or years | an `INTERVAL` of days or less |
| `random()`, `uuid()` and other per-run values | the value as a column or a constant |
| Other correlated subqueries | a join |

Anything else raises [Unsupported](../reference/sql.Unsupported.md#sverify.sql.Unsupported), naming the construct.

With sverify-spark, `dialect="spark"` reads Spark SQL. Each construct it reads is backed by a Spark fact (`RULES` in `engines/spark/src/sverify_spark/sql.py`), over the types that fact covers:

- `SELECT`, `WHERE`, `GROUP BY`, `HAVING`, joins, `ORDER BY`, `LIMIT`, `DISTINCT`, CTEs and the set operations;
- logic, `IN` lists, arithmetic, [abs](../reference/types.Within.md#sverify.types.Within.abs), `CAST`, the elementary functions, `power`, `sign` and `||`;
- `count`, `sum`, `avg`, `min` and `max`;
- windows: `PARTITION BY`, `ORDER BY`, `ROWS` frames with integer bounds, `RANGE` frames bounded by `UNBOUNDED` or `CURRENT ROW`, and `WINDOW w AS (…)`. The functions are `percent_rank`, `cume_dist`, `lag`, `lead`, `first_value`, `last_value` (also `IGNORE NULLS`), `nth_value`, and `count`, `min`, `max`, and `sum` and `avg` of doubles over a frame ([spark-window-values](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-window-values.json), [spark-rank](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-rank.json)). `row_number`, `rank`, `dense_rank` and [ntile](../reference/sql.Dialect.md#sverify.sql.Dialect.ntile) are INT in Spark, which raises past 2^31 - 1 rows in a partition, so sverify reads them under a cast to `INT`. The cast is proved when the window's input table has at most 2^31 - 1 rows: declare it with `sv.max_rows`, since sverify doesn't infer it. The bound is on the table's rows, not on each partition's ([\#4676](https://github.com/AlexanderNenninger/sverify/issues/4676)). A window query Spark rejects is refused, saying so ([spark-window-analysis](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-window-analysis.json)).

The Spark frontend refuses the rest, naming [\#3499](https://github.com/AlexanderNenninger/sverify/issues/3499).

With sverify-snowflake, `dialect="snowflake"` reads Snowflake SQL (`RULES` in `engines/snowflake/src/sverify_snowflake/sql.py`):

- `SELECT`, `* EXCLUDE` and `* RENAME`, `WHERE`, `GROUP BY` (also `ALL`), `HAVING`, joins, `ORDER BY`, `LIMIT`, `DISTINCT`, CTEs, the set operations, subqueries, and `QUALIFY`;
- the window functions `ROW_NUMBER`, `RANK`, `DENSE_RANK`, `LAG` and `LEAD`, with an `ORDER BY`;
- `COUNT`, `SUM`, `MIN` and `MAX` over a window, and `FIRST_VALUE` and `LAST_VALUE` with an `ORDER BY`, each also with a `ROWS` frame. Without a frame, `COUNT` and `SUM` with an `ORDER BY` take the rows up to the current one and its peers, and `FIRST_VALUE` and `LAST_VALUE` the whole partition. `MIN` and `MAX` with an `ORDER BY` need the frame written;
- logic, comparisons, `IN`, `BETWEEN`, `IS NULL`, `IS [NOT] DISTINCT FROM` and `EQUAL_NULL` of anything but a `FLOAT`, `CASE`, `IFF`, `COALESCE`, `NVL`, `IFNULL`, `NULLIF`, `ZEROIFNULL`, `TRIM`, `LTRIM` and `RTRIM` with constant characters, `UPPER` and `LOWER`, whose characters Snowflake's profile leaves open (`Report.meaning` names `case_mapping`), and casts between numbers, from a number to text and between dates and timestamps without a time zone;
- `TO_DATE(x)` and `DATE(x)` of a date, a timestamp without a time zone or a constant `YYYY-MM-DD`, and `NULL` or a constant of at most `n` characters as `VARCHAR(n)` or `CHAR(n)`;
- `||` and `CONCAT` with a text on one side at least, and numbers and booleans beside it as their text, and `CONCAT_WS` with a constant separator: NULL where a value is. Arithmetic beside `||` needs parentheses, `'n' || (id + 1)`;
- `LENGTH`, `CONTAINS`, `STARTSWITH`, `ENDSWITH`, `LIKE` with a constant pattern that has no backslash, `MD5` and `SHA2` of 256 bits, in hexadecimal, and `SUBSTR` at constant positions from the start of the text, where Snowflake's profile leaves `substring_range` open;
- `+`, `-` and `*` of integers and decimals, `COUNT`, `MIN`, `MAX`, and `SUM` of integers and decimals;
- `DATEADD` of a constant number of days to a `DATE`. sverify proves it for dates whose result is in the years 1 to 9999, and asks for a bound on the column where it knows none;
- `DATEDIFF` in days of two dates;
- `YEAR`, `MONTH`, `DAY`, `DAYOFYEAR` and `DAYOFWEEKISO` of a date or of a timestamp without a time zone, and `QUARTER`, `HOUR`, `MINUTE` and `SECOND` of such a timestamp;
- `DAYOFWEEK`, `WEEK` and `WEEKISO` of a date, under the defaults of `WEEK_START` and `WEEK_OF_YEAR_POLICY`: Sunday is day 0, and `WEEK` is the ISO week;
- `DATE_PART('month', d)` and `EXTRACT(month FROM d)`, for each part with a function above, under every name Snowflake has for it;
- `DATE_TRUNC` of a date to a month or to a week, which starts on Monday under these defaults. Both are dates. `DATE_TRUNC` of a timestamp without a time zone to a second, a minute, an hour, a day, a month, a quarter or a year;
- none of these, and no cast to `DATE`, of a `TIMESTAMP_NTZ` or `TIMESTAMP` without a precision, whose nanoseconds sverify's timestamps don't have ([\#2318](https://github.com/AlexanderNenninger/sverify/issues/2318)). Such a column can be passed on, compared with another one, grouped by and counted. Store it as a `DATE` or a `TIMESTAMP_NTZ(6)` where a query needs more;
- `ROUND` of an integer or a decimal to a constant number of places, from 0 to the ones the number has, half away from zero, and `ABS` of either;
- `CURRENT_DATE`, a date in the clock's range, 1900-01-01 to before 3000-01-01;
- `CURRENT_TIMESTAMP`, `GETDATE()`, `LOCALTIMESTAMP` and `SYSTIMESTAMP()`, as an output column only, such as a load stamp. A `SELECT` that groups, aggregates or takes `DISTINCT` can't give one: select it from a CTE that does. `SYSDATE()` is refused.

A number is the decimal it is, so `INT` is `NUMBER(38,0)`. Where Snowflake reads a text differently from the SQL standard, sverify follows Snowflake or refuses the text. For example, a name that is both an input column and an alias is the column, except in `ORDER BY`. A CTE inside a query that already has a CTE of that name is refused, and so is a `COALESCE` with a later argument that may raise. A sort key or a window's partition key can't be a double.

Output columns have Snowflake's names: an unquoted alias is in upper case (`count(*) c` gives `C`), and a quoted one stays as written. A column without an alias keeps the name its table is listed with, so list tables with the names Snowflake shows. An expression without an alias gets a name of sverify's own, which isn't Snowflake's: give it an alias.

A quoted name is read as Snowflake reads it: `"id"` is the column `id`, and not the column `ID` that `id` and `"ID"` name. sverify refuses a query with two names that differ only in case, such as `"id"` beside `id`, or `SELECT "id" AS id`. A column listed in lower case stands for the name the query has, `"id"` or `id`; one listed in both cases, `Id`, is only `"Id"`.

A table may have columns of types sverify doesn't read, such as `GEOGRAPHY`, or a `NUMBER` listed without its precision and scale. A CTE or a subquery may pass such a column on. A query that uses it or gives it as an output is refused, and the message names the column. Such a `NUMBER` needs its digits first: `NUMBER(12,2)`.

A column of type `TIMESTAMP_TZ`, `TIMESTAMP_LTZ`, `TIME`, `VARIANT`, `OBJECT`, `ARRAY` or `BINARY` may also be an output of the query, by its name or a `*`, and the query may test it with `IS NULL` or `IS NOT NULL`. An `ARRAY` or `OBJECT` with the types of its elements, such as `ARRAY(NUMBER)`, may not. List the column by Snowflake's type name, `{"loaded_at": "TIMESTAMP_LTZ"}`. The report says that sverify doesn't read its value. The one condition a contract may state on it is `IS NOT NULL`. [Report.run](../reference/Report.run.md#sverify.Report.run) refuses a query with such an output, and [to_sql](../reference/sql.to_sql.md#sverify.sql.to_sql) writes it.

`COUNT(v)` of such a column is read, but not of a `VARIANT`, `OBJECT` or `ARRAY`: Snowflake's `COUNT` leaves out a JSON null too, which isn't NULL to `IS NULL`. Write `COUNT(CASE WHEN v IS NOT NULL THEN 1 END)` to count the JSON nulls as well.

`+`, `-`, `*` and `SUM` of numbers are read at Snowflake's type for the result, so `NUMBER(12,2) * NUMBER(10,4)` is a `NUMBER(22,6)`. A product that Snowflake would round, of more than 12 digits after the point, is refused. A result of more than 38 digits is an error in the portable semantics, and a guarantee is proved only where none can occur. So `id + 1` of a `NUMBER(38,0)` needs a bound: `requires={"orders": ["id < 1000000000000"]}`, or a column type of fewer digits.

`a / b` and `AVG(a)` of numbers are read at 6 more digits after the point than `a` has, rounded half away from zero, so `NUMBER(12,2) / 100` is a `NUMBER(18,8)`. More than 6 digits after the point in `a` are refused. The plan raises where `b` is 0, and where the division needs more than 38 digits. `DIV0(a, b)` is 0 where `b` is, but a NULL `a` over 0 raises in the plan, since sverify doesn't state what Snowflake gives there. `GREATEST` and `LEAST` of numbers or dates are NULL where an argument is.

The report names the versions and parameters the reading assumes.

The Snowflake frontend refuses the rest, `%` among them, naming [\#3262](https://github.com/AlexanderNenninger/sverify/issues/3262).


## The Ibis frontend

An Ibis expression means to [verify](../reference/verify.md#sverify.verify) what the plan its producer writes means. `sverify.verify(expr)` compiles the expression with the vendored producer (`sverify.ibis_substrait`), and Ibis's SQL for a backend plays no part. A proof is about the plan that producer writes, under `Rel.eval`. So the meaning is the same whichever Ibis backend the expression came from.

Under an engine's own semantics, an Ibis expression still means the portable semantics' functions, except where the producer has a rule for that engine. There are two such rules: under `semantics="polars"`, every `%` floors, as Polars's does; under `semantics="duckdb"`, an operand of `&` or `|` doesn't guard the ones after it, so each may raise. To get the engine's own value elsewhere, write the step in the engine's SQL.

Ibis's own `execute` or `to_pyarrow` of an expression a transform returned runs Ibis's SQL, not the proved plan. On DuckDB, Ibis rounds a Python `Decimal` with more than three decimals: it reads `t.price >= Decimal("1.1234")` as `price >= 1.123`, so the result can hold a row that breaks a proved postcondition ([\#5149](https://github.com/AlexanderNenninger/sverify/issues/5149)). [Report.run](../reference/Report.run.md#sverify.Report.run) runs the proved plan with the exact number.

Where Ibis backends disagree (`catalogue/backend_semantics.py`), the table gives the meaning [verify](../reference/verify.md#sverify.verify) takes. `python/tests/test_ibis_semantics.py` runs each row through the producer and checks Lean's evaluation against it. "Same" means the backend's Ibis result agrees with [verify](../reference/verify.md#sverify.verify)'s meaning on the notebook's edge rows. [verify](../reference/verify.md#sverify.verify) can't yet give a refused operation a backend-independent meaning.

| Operation | Meaning in [verify](../reference/verify.md#sverify.verify) | DuckDB | Polars |
|----|----|----|----|
| `a % b` (integers) | truncating: `-7 % 2 = -1` | same | floor (`+1`) |
| `a // b` (integers) | floor, exact in 64 bits: `-7 // 2 = -4` | same | same |
| `a % 0`, `a // 0` | error (division by zero) | conversion error | NULL |
| `s.length()` | code points: `'é'` is 1, `'🎉'` is 1 | same | bytes |
| `s.find(t)` | 0-based, −1 if absent, NULL for a NULL string | same | −1 for NULL |
| `s.substr(i, n)` | 0-based start | same | same |
| `s.like(p)` | `\` escapes the next character | no escape | no LIKE |
| `x.nunique()` | NULL is not a value | same | counts NULL |
| `v.round()` | half away from zero: `2.5 → 3` | same | half to even |
| `v.cast("int64")` (double) | truncates; NaN, ±inf and out-of-range values are an error | rounds half to even | truncates |
| `ts.cast("timestamp(3)")`, `"timestamp(0)"` | floors to the unit: `00:00:00.0005` is `00:00:00` | rounds a timestamp or a string to the nearest unit, keeps a double's microseconds | floors, except to `timestamp(0)`: keeps a timestamp's microseconds, refuses a string |
| `ts.time().truncate("h")` | the time truncated to the unit: `13:45:01` is `13:00:00` | error: DuckDB has no [date_trunc](../reference/sql.Dialect.md#sverify.sql.Dialect.date_trunc) of a `TIME` ([IB-2](https://github.com/AlexanderNenninger/sverify/blob/main/docs/upstream/bugs/IB-2.json)) | error: no translation |
| `ts.date() - d > ibis.interval(days=3)` | compares the interval between the dates | error: compares a day count with an interval ([IB-15](https://github.com/AlexanderNenninger/sverify/blob/main/docs/upstream/bugs/IB-15.json)) | same |
| `a + 1`, `a - 1`, `a * 2` with `a` an `int8`, `int16` or `int32` | the exact value at the wider type Ibis infers: `127 + 1` is `128` | error past the operands' width ([IB-18](https://github.com/AlexanderNenninger/sverify/blob/main/docs/upstream/bugs/IB-18.json)); cast an operand to the result type to get the value | wraps: `-128` |
| `ts.epoch_seconds()` inside an expression | whole seconds, truncated toward zero: `00:00:00.5` is `0` | keeps the fraction ([IB-19](https://github.com/AlexanderNenninger/sverify/blob/main/docs/upstream/bugs/IB-19.json)); truncate first, `ts.truncate("s").epoch_seconds()` | same |
| `d.mean()` of a `decimal(10, 2)` | the mean at four more places, `decimal(14, 6)`: `0.333333` | a double inside an expression, `0.33` at the result ([IB-20](https://github.com/AlexanderNenninger/sverify/blob/main/docs/upstream/bugs/IB-20.json)); cast the mean to `decimal(14, 6)` | a double inside an expression, `0.33` at the result |
| `d.sign().cast("string")`, also of `d.mean()`, of `d + Decimal("0.5")` and of a `clip` to a finer bound | refused: cast the number to a decimal type first, `d.sign().cast("decimal(4, 1)")` | the text at the SQL's own type: `'1'` for a sign ([IB-30](https://github.com/AlexanderNenninger/sverify/blob/main/docs/upstream/bugs/IB-30.json)) | not checked |
| `n * 0.1`, also `+`, `-` and `%`, with an integer `n` | the exact decimal, given as the double nearest it: `4 + 0.1` is `4.1`. A later step of the same query computes with the decimal; one that reads a stored node starts from the double. | the same decimal ([IB-27](https://github.com/AlexanderNenninger/sverify/blob/main/docs/upstream/bugs/IB-27.json)); `to_pyarrow` gives a double that can differ in the last digit, `4.1000000000000005` | computed as a double: `3 * 0.1` is `0.30000000000000004` |
| `(n * 0.1).mean()` | averages the doubles nearest the decimals: of 0, 1 and 2 it is `0.1`, up to the engine's [summation order](https://github.com/AlexanderNenninger/sverify/blob/main/docs/decisions.md#d35-engine-summation-orders-are-bounded-sets) (`0.10000000000000002` on DuckDB) | averages the decimals, and can differ in the last digit: `0.09999999999999999` | averages doubles |
| `(~a) % 5`, `~(a & b)`, `p == a.identical_to(b)`, `(~p) < q`, `(a < b).isin([False])` | the expression as you build it: `(~4) % 5` is `0` | another expression: Ibis's SQL leaves the parentheses out ([IB-31](https://github.com/AlexanderNenninger/sverify/blob/main/docs/upstream/bugs/IB-31.json)), and `(~4) % 5` is `-5`. For Ibis's own run, put the operand in a call, `ibis.coalesce(~a) % 5` | same |
| `f == 0.1` with a float32 `f` | compared as a float32: true for the float32 0.1. With an exponent (`1e-05`) the constant is a double | same ([IB-27](https://github.com/AlexanderNenninger/sverify/blob/main/docs/upstream/bugs/IB-27.json)) | compared as a double: false. `f.cast("float64") == 0.1` and `f == ibis.literal(0.1).cast("float32")` mean the same on both, and on Spark |
| `f.fill_null(0.1)`, `coalesce`, `ifelse`, [greatest](../reference/sql.Dialect.md#sverify.sql.Dialect.greatest) with a float32 `f` and a constant | the constant as a float32: 0.10000000149011612, typed `float64` | same ([IB-27](https://github.com/AlexanderNenninger/sverify/blob/main/docs/upstream/bugs/IB-27.json)) | the double 0.1 |
| `f / 2`, `f + 0.1` with a float32 `f` | refused: cast `f` with `.cast("float64")` ([\#417](https://github.com/AlexanderNenninger/sverify/issues/417)) | computed as a float32 | computed as a double |
| `x.round(2)` of a double | the double product rounded half away from zero: `2.675` is `2.68` | the exact product decides: `2.67`; `semantics="duckdb"` refuses these digits | half to even: `2.68`, and `0.125` is `0.12` |
| `(a * b).cast("decimal(9, 2)")`, a cast to the type Ibis states for a product of two decimals | the product, unrounded: Ibis itself drops the cast ([IB-28](https://github.com/AlexanderNenninger/sverify/blob/main/docs/upstream/bugs/IB-28.json)), and `Report.output` shows more decimal places than the cast asked for. Cast to a type with more whole digits than both factors have together, `(a * b).cast("decimal(12, 2)")` for a `decimal(9, 2)` and a `decimal(4, 2)`, and it is rounded: `1.15 * 1.15` is `1.32` | same inside an expression, `1.3225`; `1.32` at the result | the product itself has two places: `1.32` |
| `d * f`, a decimal and a double | the double: `0.75 * 0.5` is `0.375`, typed `float64` | the double rounded to the decimal Ibis declares: `0.38` ([IB-21](https://github.com/AlexanderNenninger/sverify/blob/main/docs/upstream/bugs/IB-21.json)) | same as DuckDB |
| `v.corr(w)` with the default `how="sample"` | the correlation | error: only `how="pop"` is implemented | the correlation |
| `n.cast("interval('s')")` with `n` past 32 bits | the interval | error: the count is cast to a 32-bit integer ([IB-22](https://github.com/AlexanderNenninger/sverify/blob/main/docs/upstream/bugs/IB-22.json)) | the interval |
| `e.as_timestamp("us")` | the instant | error: the unit is refused ([IB-23](https://github.com/AlexanderNenninger/sverify/blob/main/docs/upstream/bugs/IB-23.json)) | the instant |
| `rows_window(preceding=3, following=-1)` | the offset on the other side: `3 PRECEDING` to `1 PRECEDING` | error: a negative `FOLLOWING` ([IB-4](https://github.com/AlexanderNenninger/sverify/blob/main/docs/upstream/bugs/IB-4.json)); write `preceding=(3, 1)` | error: no translation of a window function |
| `x << 1` with `x = -3` | `-6`: the bits shifted out are dropped | error: a left shift of a negative number | same |
| `v.corr(w)` of one pair, or a side with no spread | NULL | NaN | NaN |
| `v.sign()` with `v = NaN` | NaN | `0` | NaN |
| `x.argmin(y)`, `x.argmax(y)` | skips a row with a NULL on either side: `7` from rows `(NULL, 1.0)` and `(7, 2.0)` | keeps the NULL `x`, and gives a value where every `y` is NULL ([IB-3](https://github.com/AlexanderNenninger/sverify/blob/main/docs/upstream/bugs/IB-3.json)) | keeps the NULL `x` |
| `s.find(t, start)` | [start](../reference/types.SourceRefresh.md#sverify.types.SourceRefresh.start) is a non-negative integer constant; another start is refused, since a negative start has no agreed meaning | same for such a start | same |
| `v == 0.0` with `v = -0.0` | true: one zero | true | true |
| `x == ibis.null()` | `x IS NULL` (TRUE for NULL rows) | same | same |
| `ibis.row_number()` | 0-based | same | same |
| `order_by(...)` | NULLs last in both directions | same | same |
| window with `order_by`, no frame | the whole partition | same | same |
| 64-bit overflow of `+ - *` | an error at the declared width | error | wraps |
| `v.max()` of doubles | NaN, the greatest double | NaN | skips NaN |
| `ts.day_of_week.index()` | Monday = 0 | same | same |
| `s.upper()`, `s.lower()`, `re_search` | the case mapping DuckDB, Polars and Spark agree on ([D51](https://github.com/AlexanderNenninger/sverify/blob/main/docs/decisions.md#d51-case-mapping-has-the-value-the-engines-agree-on)) and `regex` classes; SQL engines raise on the scalars they map differently, and a class on non-ASCII text | utf8proc, RE2 | same |

No Ibis backend implements this semantics on every row. To run a proved expression with exactly this meaning, run its report ([Report.run](../reference/Report.run.md#sverify.Report.run)) or its node's plan (`sverify.engines.run(con, node.internal_plan, engine)`) on DuckDB, Polars or Spark ([the engines](stability.md#engines)). Their translations raise where they would differ.


### Any row's value

`first()` and `last()` without `order_by` take any row's value. So does `distinct(on=…)`, which Ibis writes as `FIRST` (or `LAST`) of each other column. [verify](../reference/verify.md#sverify.verify) proves what holds for every row an engine may take. It reports the result as not [deterministic](../reference/types.Route.md#sverify.types.Route.deterministic) unless the grouping (`on`) columns form a key ([tie order](#tie-order-and-determinism)).

Each column is chosen on its own. `FIRST` skips NULLs column by column, so `distinct(on="name")` may keep `a` from one row and `b` from another. A fact about every input row, such as `a <= b`, need not hold of the result. `keep=None` keeps the groups of one row, but the report still calls the result not [deterministic](../reference/types.Route.md#sverify.types.Route.deterministic). DuckDB, Polars and Spark run the plan ([coverage](https://github.com/AlexanderNenninger/sverify/blob/main/docs/coverage.md)).


### Parameters

An `ibis.param` has no value until the expression runs. [verify](../reference/verify.md#sverify.verify) proves a contract for every value of a parameter left unbound, as an unknown of its type: NULL among them unless the type is non-null (`ibis.param("!int64")`). Each run then binds it, as Ibis's `execute(params=...)` does: `report.run(con, params={threshold: 50})`.

[Report.notes](../reference/Report.notes.md#sverify.Report.notes) names the parameters and their types, as `param1 (int64)`. A run needs a value for each of them, and refuses a missing one, a value of the wrong type, or a parameter the plan does not read, before anything runs. A counterexample shows the parameter's value beside the rows. The parameters are read as columns of [the context source](https://github.com/AlexanderNenninger/sverify/blob/main/docs/decisions.md#d80-environment-values-are-inputs-the-context-source), so they run on every engine.

`sv.verify(expr, params={p: 5})` binds a value at verification instead: it replaces the parameter with a literal of its type before compiling. The report is then about the expression with that value, and says so in [Report.notes](../reference/Report.notes.md#sverify.Report.notes): a proof for `p = 5` says nothing about `p = 0`.

An unbound parameter is refused by [to_sql](../reference/sql.to_sql.md#sverify.sql.to_sql), by a transform, a pipeline or a sink, and in a type the context cannot hold (`time`, a timestamp with a time zone, `binary`, arrays, intervals).

[requires](../reference/ContractedTransform.md#sverify.ContractedTransform.requires) keys a parameter's conditions by the parameter, as it keys a table's by the table's name: `requires={threshold: [_ > 0]}`, where `_` is the parameter. A condition there is an Ibis boolean expression that reads parameters only, the key's and others (`lo <= hi`). The report lists it under `sverify_context`, the context's name, and each run checks it on the binding before anything runs. [requires](../reference/ContractedTransform.md#sverify.ContractedTransform.requires) refuses there a SQL string, [unique](../reference/unique.md#sverify.unique), [references](../reference/references.md#sverify.references) and [max_rows](../reference/max_rows.md#sverify.max_rows), and a key that [verify](../reference/verify.md#sverify.verify) binds with `params=`. A condition on a table, or a postcondition, that reads an unbound parameter relates two inputs, and [verify](../reference/verify.md#sverify.verify) refuses it ([issue \#354](https://github.com/AlexanderNenninger/sverify/issues/354)). A precondition sverify infers on a parameter, such as an overflow bound, is stated in that form in [Report.needs](../reference/Report.needs.md#sverify.Report.needs), keyed by the name the report shows the parameter by: `requires={param1: [(_ < 9 * 10**18)]}`.


# How the model holds a plan

The Lean model represents and evaluates a plan as follows.

- Positional schemas. Substrait field references are ordinals, so a schema is an arity, with a kind per column that the kind checker keeps (`Rel.kinds_sound` in `Kinds.lean`).

- Project appends, Emit narrows. This matches Substrait's `ProjectRel` + `RelCommon.emit`. Here `Emit` is its own node, and no rel carries an emit field.

- Bags as lists. `Rel.eval` returns a `List`, and plan equivalence is `List.Perm`. Several rewrites are stronger than that and hold as exact list equality.

- Semi joins and `DISTINCT` are their own operators. `Rel.semi` keeps the left rows with some (or, for anti joins, no) matching right row. `Rel.distinct` keeps the first occurrence of every row. It treats NULLs as equal and compares doubles by their codes as the portable semantics reads them, with one zero and one NaN. `DISTINCT` rows are a key (`Rel.keys`). The parser reads an aggregate with one empty grouping and no measures as `DISTINCT` of all columns.

- Aggregates have one grouping set. `Rel.aggregate` outputs one row per distinct grouping value, or exactly one row without grouping expressions, even on an empty input. NULLs group together, and doubles group by their codes, so -0.0 and 0.0 are one group.

  The measures compute what [Aggregates](#aggregates) gives.

  Contracts see:

  - `MIN`, `MAX`, an integer `AVG` and a decimal `AVG` within the values' bounds;
  - measures over a group of a column that is never NULL as never NULL;
  - `MIN ≤ MAX`.

  An `AVG` of doubles rounds, so it is some double. The grouping columns are a key of the result.

- Ill-typed calls evaluate to `null`. This keeps `eval` total. `Rel.WF` rules out out-of-range field references.

- Some operations are rewrites in the parser:

  - `IN` lists become `OR`s of equalities.
  - `COALESCE`, `NULLIF`, `GREATEST`, `LEAST` and `ABS` become conditionals. `ABS` of the smallest `BIGINT` is reported as an overflow.
  - `RIGHT JOIN` becomes a `LEFT JOIN` with its sides swapped.
  - `FULL OUTER JOIN` becomes the left join plus the anti join of the right side, padded with NULLs.
  - `x IN (subquery)` in a filter becomes a semi join on `=`.
  - `UNION` is `DISTINCT` of `UNION ALL`.
  - `IS NOT DISTINCT FROM` becomes a conditional.

  The rewrites are trusted code, checked against DuckDB by `python/tests/test_rewrites.py` and `python/tests/test_relations.py`.

- Overflow is an error at the declared width. `Rel.eval` computes exact integers, and [Safety.lean](https://github.com/AlexanderNenninger/sverify/blob/main/analysis/Sverify/Analysis/Safety.lean) reports every operation whose result may not fit its declared width (64 bits, or narrower integers; [Integers](#integers)). Where division, `POWER` or a cast fails, the value in the model is `NULL`.

- Strings are Unicode scalar values. [substring](../reference/sql.Dialect.md#sverify.sql.Dialect.substring), `strpos`, `LIKE`, `btrim`, `||`, `character_length`, [repeat](../reference/sql.Dialect.md#sverify.sql.Dialect.repeat), `reverse`, [replace](../reference/sql.Dialect.md#sverify.sql.Dialect.replace), `ascii` and `levenshtein` are computed exactly by Lean's `Text` functions (`Text.lean`), which take their meaning from Rust's string functions. `python/tests/test_text.py` checks them against DuckDB where DuckDB computes them so, and against Polars and DuckDB running Lean's plans everywhere. A [repeat](../reference/sql.Dialect.md#sverify.sql.Dialect.repeat) of more than 2³¹ - 1 bytes is an error.

  `ILIKE`, regular expressions, `md5` and `sha256` are black boxes (`opaque`), as [Strings](#strings) states. Lean's evaluator evaluates regular expressions with RE2's leftmost-first matching ([Regex.lean](https://github.com/AlexanderNenninger/sverify/blob/main/core/Sverify/Core/Regex.lean)) where RE2 and Rust agree, checked against DuckDB by `python/tests/test_regex.py`.

  A pattern is an error (for `regexp_match`) or refused (for `regexp_extract` and `regexp_replace`) unless `Text.simpleRegex` accepts it. `Text.simpleRegex` is a conservative subset of Rust's and RE2's syntax, tested to compile in both.

- Elementary functions follow Substrait, with errors outside their domains. `sqrt`, `exp`, `ln`, `log10`, `log2`, `logb`, the trigonometric functions and `atan2` are computed with C's libm ([Numeric.lean](https://github.com/AlexanderNenninger/sverify/blob/main/core/Sverify/Core/Numeric.lean)). Contracts treat each result as "some double". Outside a function's domain the result is an error, Substrait's `on_domain_error` = ERROR when a plan omits the option. These inputs are outside the domain:

  - `sqrt` of a negative;
  - the logarithm of zero or a negative;
  - `asin` and `acos` outside `[-1, 1]`;
  - `atan2(0, 0)`;
  - `logb` to a base that is not positive or is 1.

  NaN is in every domain. Bitwise operations are exact in 64-bit two's complement, and a shift count outside 0-63, which Substrait leaves open, is an error too. Polars and the SQL of DuckDB raise where the checker reports a domain error. Spark runs `sqrt` and the bitwise operations (its other functions are Java's `StrictMath`). Snowflake runs `&`, `|` and `^` only: its shifts are not 64-bit, and its libm is not documented. Checked by `python/tests/test_math.py`.

- A timestamp is microseconds since 1970-01-01, without a time zone. An instant (`timestampTz`, [D53](https://github.com/AlexanderNenninger/sverify/blob/main/docs/decisions.md#d53-a-timestamp-with-the-time-zone-utc-is-an-instant)) is a kind of its own, at UTC, and the nanosecond precisions are [D61](https://github.com/AlexanderNenninger/sverify/blob/main/docs/decisions.md#d61-timestamp-precisions)'s ([Temporal](#temporal)). [date_part](../reference/sql.Dialect.md#sverify.sql.Dialect.date_part) and [date_trunc](../reference/sql.Dialect.md#sverify.sql.Dialect.date_trunc) are computed exactly, checked against DuckDB and Python's calendar by `python/tests/test_time.py`, including at the ends of the nanosecond range.

- Integer `//` from Ibis is exact. Ibis compiles it through doubles (`CAST(FLOOR(CAST(a AS DOUBLE) / b) AS BIGINT)`), which is wrong beyond 2⁵³. Sverify compiles it to integer division.


# Trusted assumptions

A theorem about `Rel.eval` holds for the model. What links the model to a real run is trusted:

- the size hypothesis, an override of Substrait ([Overrides](#overrides));
- the frontends;
- black boxes as DuckDB's functions;
- the engines' match with their profiles;
- the printers and the parser;
- native `Float` for `pow`, `log` and the other libm functions (`+ − × ÷` are exact).

[What is trusted](https://github.com/AlexanderNenninger/sverify/blob/main/docs/proofs.md#what-is-trusted) states each, with its status.


# Related pages

- Why each choice was made, for contributors: [the decision log](https://github.com/AlexanderNenninger/sverify/blob/main/docs/decisions.md) and [The loose core](https://github.com/AlexanderNenninger/sverify/blob/main/docs/core-semantics.md).
- The core and the profiles: [The core and the profiles](../design/core-and-profiles.md).
- The engines sverify supports: [the engines](stability.md#engines).
- DuckDB's findings, judged against this page: [`engines/duckdb/facts/`](https://github.com/AlexanderNenninger/sverify/tree/main/engines/duckdb/facts).

## sql.Dialect


SQL syntax and semantics of one engine.


Usage

``` python
sql.Dialect(
    name,
    guards=True,
    issue_free=False,
    finite=True,
    orders_text=False,
    decimals=False
)
```


Every hook takes SQL text for its operands (each already self-contained, e.g. parenthesised) and returns SQL text. The defaults are ANSI SQL; subclasses override what their engine writes differently and raise [Unsupported](sql.Unsupported.md#sverify.sql.Unsupported) for what it cannot do.

Name a dialect where SQL is written (`"duckdb"`, `"snowflake"`, `"spark"`); [sverify.sql.dialect_of](sql.dialect_of.md#sverify.sql.dialect_of) gives its object, as each engine's plugin provides it ([EnginePlugin.dialect](engines.EnginePlugin.md#sverify.engines.EnginePlugin.dialect)). This is [sverify.engines.Dialect](engines.Dialect.md#sverify.engines.Dialect). Its fields ([name](io.Secret.md#sverify.io.Secret.name), [guards](sql.Dialect.md#sverify.sql.Dialect.guards), [finite](sql.Dialect.md#sverify.sql.Dialect.finite), [decimals](sql.Dialect.md#sverify.sql.Dialect.decimals)) are public; its SQL-writing methods change whenever a function lands, so they and subclassing are outside the 1.x promise (`docs/stability.md`).


## Attributes


`name: str`  
The engine's name, used in [Unsupported](sql.Unsupported.md#sverify.sql.Unsupported) messages.


## Attributes

| Name | Description |
|----|----|
| [asof_range](#asof_range) | The engine runs an as-of join's range join without comparing most of |
| [binds_in_arms](#binds_in_arms) | A `CASE` in a subquery computes each arm only on the rows that take it, wherever |
| [context_native](#context_native) | The engine's own function for each context column, at its native type, |
| [engine_plan](#engine_plan) | The engine's writer takes the plan the checker writes for the engine |
| [list_sort_keys](#list_sort_keys) | The engine orders lists as `Value.le` does, a NULL element greatest |
| [nan_orders](#nan_orders) | The engine compares and sorts doubles as `Value.le` does: NaN equal to |
| [native_asof](#native_asof) | The dialect writes an as-of join as one sorted pass of its engine |
| [not_yet](#not_yet) | What this dialect's refusals of what its writer does not write yet |
| [rows](#rows) | What it writes for the rows ([to_sql](sql.to_sql.md#sverify.sql.to_sql)'s [rows](io.Fact.md#sverify.io.Fact.rows)), and what a runner |
| [smallest_modes](#smallest_modes) | The engine has a `MODE` that keeps the smallest of the tied values |
| [spellings](#spellings) | The engine's own SQL of a function of the table (`sverify._functions`), |
| [two_stage_sums](#two_stage_sums) | Internal (ruling 212 C5): write a grouped double `SUM` or `AVG` in two |

------------------------------------------------------------------------


#### asof_range


The engine runs an as-of join's range join without comparing most of


`asof_range: bool = ``False`


its pairs (DuckDB's, \#1463), so an as-of join with a tolerance, which no engine's own as-of join takes, runs as the plan states it. A dialect without it refuses the plan (ruling 424, amendment E).


------------------------------------------------------------------------


#### binds_in_arms


A `CASE` in a subquery computes each arm only on the rows that take it, wherever


`binds_in_arms: bool = ``False`


the engine moves it, so the writer may compute an arm's operand once below (F681).


------------------------------------------------------------------------


#### context_native


The engine's own function for each context column, at its native type,


`context_native: Mapping[str, tuple[str, str]] = {}`


as `{column: (SQL, Arrow type)}` (`{"now": ("CURRENT_TIMESTAMP", "timestamp[us, tz=UTC]"), ...}`): [Report.to_sql](Report.to_sql.md#sverify.Report.to_sql) binds the context to them (ruling 395). Set only where the engine fact `_checker.EngineEntry.context_fact` names says the value is never NULL as well, as the context's knowledge does (ruling 391, M5). Empty: [to_sql](sql.to_sql.md#sverify.sql.to_sql) refuses a plan that reads the context for this dialect, as an out-of-tree dialect does until it brings its own evidence. That fact alone gates the run, which binds a literal.


------------------------------------------------------------------------


#### engine_plan


The engine's writer takes the plan the checker writes for the engine


`engine_plan: bool = ``False`


([sverify.engine.engine_plan](engines.plan.engine_plan.md#sverify.engines.plan.engine_plan): `Rel.aggShims`, then `Rel.writeSorts`), so the shims its proofs cover reach the SQL, as D77 states (ruling 331 F3-2). Off: the plan as stated (`sverify.engine.stated_plan`). The entry points to a writer choose (`sverify.engine.writer_plan`); the writer itself takes the plan it is given.


------------------------------------------------------------------------


#### list_sort_keys


The engine orders lists as `Value.le` does, a NULL element greatest


`list_sort_keys: bool = ``True`


(#209). Without it the writer refuses a sort key that holds a list (#3004).


------------------------------------------------------------------------


#### nan_orders


The engine compares and sorts doubles as `Value.le` does: NaN equal to


`nan_orders: bool = ``False`


NaN and above `+∞` (an engine fact, e.g. `duckdb-nan-order`). Then `=`, `<` and sort keys are the engine's own; else NaN is ranked apart ([float_rank](sql.Dialect.md#sverify.sql.Dialect.float_rank)).


------------------------------------------------------------------------


#### native_asof


The dialect writes an as-of join as one sorted pass of its engine


`native_asof: bool = ``False`


([asof_join](asof_join.md#sverify.asof_join)): the engine's own as-of join, or a form of its own operators that a fact probes (rulings 424 and 440). A dialect without one refuses the plan: sverify runs no as-of join it built as a pairwise join.


------------------------------------------------------------------------


#### not_yet


What this dialect's refusals of what its writer does not write yet


`not_yet: str = OPEN_COVERAGE`


name: the open coverage issues, or the dialect's own.


------------------------------------------------------------------------


#### rows


What it writes for the rows ([to_sql](sql.to_sql.md#sverify.sql.to_sql)'s [rows](io.Fact.md#sverify.io.Fact.rows)), and what a runner


`rows: Literal[``"sequence", `<span class="st">`"multiset"``]`</span>` = ``"sequence"`


that runs its SQL keeps: `"sequence"` carries Lean's row order in an ordinal column, so two statements over one input pick the same tied rows; `"multiset"` leaves ties and the rows of a `LIMIT` open, and each statement picks its own.


------------------------------------------------------------------------


#### smallest_modes


The engine has a `MODE` that keeps the smallest of the tied values


`smallest_modes: bool = ``False`


([smallest_mode](sql.Dialect.md#sverify.sql.Dialect.smallest_mode)): a measure sorted by its own value ascending first needs no row order (spark-first-last).


------------------------------------------------------------------------


#### spellings


The engine's own SQL of a function of the table (`sverify._functions`),


`spellings: Mapping[str, str] = {}`


by the function's name, with `{0}`, `{1}` for the operands: where it is not the table's (`Fn.sql`), or where the table has none.


------------------------------------------------------------------------


#### two_stage_sums


Internal (ruling 212 C5): write a grouped double `SUM` or `AVG` in two


`two_stage_sums: bool = ``False`


stages (`SqlWriter.aggregate`), where it is measured to pay on the engine and every `sum_order` behaviour of its table has a proof or a probed fact that a finite sum has finite values (`tests/test_two_stage_sums.py`).


## Methods

| Name | Description |
|----|----|
| [add_months()](#add_months) | `Time.addMonths`: the same day `months` months later, clamped to |
| [agg_filter()](#agg_filter) | `FILTER (WHERE keep)` of an aggregate, nothing without [keep](engines.Store.md#sverify.engines.Store.keep). |
| [as_time()](#as_time) | `UnFn.asTime`: the timestamp `us` microseconds after 1970-01-01. |
| [asof_join()](#asof_join) | The as-of join of `left` and `right` as a FROM clause (DuckDB's |
| [bare_limit()](#bare_limit) | A `LIMIT` with no `ORDER BY` and no `OFFSET`. |
| [bit_agg()](#bit_agg) | `AggFn.bit` (`bit_and`, `bit_or`, `bit_xor`) of the BIGINT column |
| [black_box()](#black_box) | The scalar black box `row` of `args` (`sverify.black_box`). |
| [black_box_agg()](#black_box_agg) | The aggregate black box `row` of the column `v`, NULLs skipped, |
| [bool_extreme()](#bool_extreme) | `AggFn.min`/`max` of the booleans of `v`, over the window `over` or the group: of |
| [canon_key()](#canon_key) | The key [expr](types.Issue.md#sverify.types.Issue.expr), a value of [kind](types.Issue.md#sverify.types.Issue.kind), in the form in which values the reference |
| [cardinality()](#cardinality) | `UnFn.cardinality`: the number of elements, NULL ones included. |
| [case_differs()](#case_differs) | Does `s` hold a scalar of `which`'s raise set (D51)? The one predicate of the |
| [case_when()](#case_when) | `t` when `c` is TRUE, else `e` (also when `c` is NULL). |
| [clamp_stat()](#clamp_stat) | The clamp shims of D30: a variance or deviation at least `0`, a |
| [collect()](#collect) | `AggFn.collect` (#94): the values of the column `v` as a list, in the |
| [covar()](#covar) | `AggFn.cov`/`corr` of the pairs `v` ([pair](sql.Dialect.md#sverify.sql.Dialect.pair)'s lists), the engine's own |
| [cte_hint()](#cte_hint) | The hint that a common table expression is computed once |
| [date_add_days()](#date_add_days) | `BinFn.dateAdd`: `n` days after the DATE `d`. |
| [date_days()](#date_days) | A DATE as days since 1970-01-01 (a BIGINT). |
| [date_diff_days()](#date_diff_days) | `BinFn.dateDiff`: the days from `b` to `a`. |
| [date_part()](#date_part) | `Time.datePart` of a timestamp: the proleptic Gregorian calendar, |
| [date_time()](#date_time) | `UnFn.dateTime`: a DATE as the TIMESTAMP of its midnight (#807). |
| [date_to_time()](#date_to_time) | The midnight of a DATE, for one in the portable profile's dates. |
| [date_trunc()](#date_trunc) | `Time.trunc`: rounded down to the unit, weeks from Monday. |
| [day_interval()](#day_interval) | `days` days, as a RANGE offset over a DATE. |
| [day_part()](#day_part) | `UnFn.dayPart`: the part of a DATE's midnight, for a date in the |
| [decimal_abs()](#decimal_abs) | `|a|` of a `DECIMAL` of type `k`, exactly. |
| [decimal_arith()](#decimal_arith) | `a op b` of decimals or integers (of kinds `kinds`), exactly, as a |
| [decimal_avg()](#decimal_avg) | `SUM(v) / COUNT(v)` at scale `a.s + 4` (`decimalAvgs`); NULL with |
| [decimal_cast()](#decimal_cast) | A decimal, integer or double (`src`) as a `DECIMAL(p, s)`, rounding |
| [decimal_compare()](#decimal_compare) | `a = b` or `a < b` ([op](types.Needed.md#sverify.types.Needed.op) is `eq` or `lt`) of decimals or integers, exactly, at |
| [decimal_div()](#decimal_div) | `a / b`, a decimal of scale `sa` by an integer, at scale `k.s`, |
| [decimal_lit()](#decimal_lit) | The `DECIMAL(p, s)` of unscaled value `m`. |
| [decimal_mod()](#decimal_mod) | `a % b` of decimals or integers, the remainder with the dividend's sign |
| [decimal_neg()](#decimal_neg) | `-a` of a `DECIMAL` of type `k`, exactly. |
| [decimal_pair()](#decimal_pair) | Called for a comparison, `GREATEST` or `LEAST` with a decimal operand, before |
| [decimal_to_float()](#decimal_to_float) | Correctly rounded: through the decimal's text. |
| [decimal_to_int()](#decimal_to_int) | `dtrunc`: truncated toward zero, a `BIGINT`; fails outside 64 bits. |
| [decimal_to_str()](#decimal_to_str) | A `DECIMAL(p, s)`'s text (D72): `-` for a negative value, the integer part with at |
| [decimal_to_wide()](#decimal_to_wide) | `dtrunc` in 128 bits, for a `narrow` that checks the 64-bit range after it |
| [epoch_us()](#epoch_us) | `UnFn.epochUs`: a timestamp's microseconds since 1970-01-01 (#809). |
| [fit_int()](#fit_int) | `overflow` = [mode](sql.Dialect.md#sverify.sql.Dialect.mode) (`SILENT` or `SATURATE`) of [op](types.Needed.md#sverify.types.Needed.op) (`+`, `-`, `*`, or |
| [float_abs()](#float_abs) | IEEE's absolute value (D57): a zero of either sign is `0.0`, NaN stays NaN. An |
| [float_ceil()](#float_ceil) | Exact; NaN/±inf stay. |
| [float_eq()](#float_eq) | Equality of doubles: NaN = NaN (IEEE has NaN \<\> NaN). |
| [float_extreme()](#float_extreme) | `AggFn.min`/`max` ([fn](sql.Dialect.md#sverify.sql.Dialect.fn) is `MIN` or `MAX`) of the doubles of `v`, over |
| [float_floor()](#float_floor) | Exact; NaN/±inf stay. |
| [float_lit()](#float_lit) | A double: NaN, ±inf, or a number; `-0.0` keeps its sign (D31). |
| [float_logb()](#float_logb) | `ln x / ln b`, for positive `x` and `b`, `b` not 1. |
| [float_lt()](#float_lt) | `<` of doubles: NaN is above everything else. |
| [float_mod()](#float_mod) | `BinFn.fmod`, C's `fmod`: the sign of `a`; NaN for a NaN or an |
| [float_neg()](#float_neg) | IEEE negation; NaN stays NaN, and `-0.0` is the portable profile's too (D31). |
| [float_pow()](#float_pow) | C's `pow`: IEEE results, no errors. |
| [float_rank()](#float_rank) | 1 for NaN, 0 for other doubles, NULL for NULL: NaN is above `inf`. |
| [float_round()](#float_round) | To an integer, halves away from zero; NaN/±inf stay. |
| [float_round_even()](#float_round_even) | `UnFn.froundEven` (D55): to an integer, halves to the even one; |
| [float_round_to()](#float_round_to) | `ROUND(x, d)` as `FloatCode.roundTo` (DuckDB 2.0's, \#335): with |
| [float_sum()](#float_sum) | `floatSumCR` (D25): the engine's own `SUM`, within the plan's bound |
| [float_to_int()](#float_to_int) | `CAST(x AS BIGINT)`: truncation toward zero; NaN, ±inf and values |
| [float_to_int_or_null()](#float_to_int_or_null) | `TRY_CAST(x AS BIGINT)` (`UnFn.ftoiOrNull`, \#58): truncation toward |
| [float_var()](#float_var) | `AggFn.var` of the doubles of `v` with the engine's own algorithm |
| [fn()](#fn) | The function [name](io.Secret.md#sverify.io.Secret.name) of `args` (SQL text), as this dialect spells it |
| [greatest()](#greatest) | `GREATEST(a, b)`, skipping NULLs. |
| [ilike()](#ilike) | `LIKE` ignoring case (ASCII text only), with [like](sql.Dialect.md#sverify.sql.Dialect.like)'s escapes. |
| [int_avg()](#int_avg) | `AggFn.iavg` of the BIGINT column `v` (over the window `over`, or |
| [int_div()](#int_div) | `BinFn.idiv`: truncating; division by zero raises (Lean: NULL), but |
| [int_lit()](#int_lit) | A BIGINT constant; `i` is in the 64-bit range. |
| [int_mod()](#int_mod) | `BinFn.imod`: the sign of `a`; by zero raises (Lean: NULL), by -1 is 0; |
| [int_pow()](#int_pow) | `BinFn.ipow` with a constant exponent: a negative exponent, or a |
| [int_pow_var()](#int_pow_var) | `BinFn.ipow` with an exponent column: as [int_pow](sql.Dialect.md#sverify.sql.Dialect.int_pow), row by row. |
| [int_product()](#int_product) | `a` multiplied `n` times (1 ≤ n ≤ 64), raising on 64-bit overflow. |
| [int_sum()](#int_sum) | `SUM` of the BIGINT column `v`, exactly; a sum outside 64 bits |
| [int_to_str()](#int_to_str) | Decimal digits with a leading `-` for negatives (Lean's `toString`). |
| [interval_micros()](#interval_micros) | The microseconds of an interval of days or less. New on DuckDB |
| [is_ascii()](#is_ascii) | Is every character of `s` ASCII? (Its UTF-8 bytes are its characters.) |
| [is_inf()](#is_inf) | TRUE for `±∞`, NULL for NULL. |
| [is_nan()](#is_nan) | TRUE for NaN, NULL for NULL. |
| [is_true()](#is_true) | TRUE when `a` is TRUE, FALSE when it is FALSE or NULL. |
| [join_term()](#join_term) | The conjunct `a` of a join's condition, or of an `EXISTS`'s, that is more than |
| [keeps_nulls()](#keeps_nulls) | Does the engine's own [fn](sql.Dialect.md#sverify.sql.Dialect.fn) keep a NULL value (`sverify._checker.keeps_nulls`)? |
| [least()](#least) | `LEAST(a, b)`, skipping NULLs. |
| [like()](#like) | `s LIKE pattern` with `\` as the escape character; the pattern has |
| [like_pattern()](#like_pattern) | [like_pattern](sql.Dialect.md#sverify.sql.Dialect.like_pattern) of a computed pattern: a backslash appended when `p` |
| [list_element()](#list_element) | `UnFn.listElement`: zero-based, from the end for a negative offset, |
| [list_fn()](#list_fn) | DuckDB's list functions (#810, \#812): `list_prepend`, |
| [list_lit()](#list_lit) | A list literal of the SQL items, of kind [kind](types.Issue.md#sverify.types.Issue.kind) (#94). |
| [list_lt()](#list_lt) | `Value.listLt3`: `a < b` of two lists, lexicographically; a proper |
| [lowered()](#lowered) | [fn](sql.Dialect.md#sverify.sql.Dialect.fn) of `args` as the engine's generated, proved lowering writes it |
| [mode()](#mode) | `AggFn.mode` (#53): the most frequent value of the column `v`, of the |
| [nan_count()](#nan_count) | The number of NaN values of `v` (in the frame `over`, for a window). |
| [nan_through()](#nan_through) | `body`, or NaN where a value of `v` is NaN, as in `varOf`: the |
| [narrow_or_null()](#narrow_or_null) | `TRY_CAST(x AS INT)` to `bits` bits (`UnFn.narrowOrNull`, \#58): `x`, |
| [no_row_order()](#no_row_order) | The refusal of [row_ordinal](sql.Dialect.md#sverify.sql.Dialect.row_ordinal) for an engine whose tables have no row |
| [not_distinct()](#not_distinct) | `a = b` with NULL equal to NULL, where the dialect has a form of |
| [not_finite()](#not_finite) | TRUE for NaN and `±∞`, NULL for NULL: the condition a double |
| [not_written()](#not_written) | The refusal of [what](types.Issue.md#sverify.types.Issue.what), a construct this dialect's writer does not |
| [ntile()](#ntile) | `NTILE(n) over` for a positive constant `n` of 64 bits. |
| [octet_length()](#octet_length) | The size of `s` in UTF-8 bytes. |
| [over_frame()](#over_frame) | `OVER (PARTITION BY … ORDER BY … frame)`. |
| [pair()](#pair) | `BinFn.pair`: the two doubles as a list, NULL if either is (#54). |
| [pair_item()](#pair_item) | The first (`i` = 1) or second double of the pair `v`. |
| [pick()](#pick) | `AggFn.pick` (#55): the first or last value of the column `v` in the |
| [quantile()](#quantile) | `AggFn.quantile` (#53) of the column `v` for the decimal literal `q`: |
| [raise_()](#raise_) | An expression of type [kind](types.Issue.md#sverify.types.Issue.kind) that fails at run time with [message](types.Issue.md#sverify.types.Issue.message) |
| [raise_always()](#raise_always) | [raise_](sql.Dialect.md#sverify.sql.Dialect.raise_) that fails on every row it's evaluated on, NULL `dep` |
| [range_key()](#range_key) | The ORDER BY key of a RANGE frame with offsets over `x` of [kind](types.Issue.md#sverify.types.Issue.kind), |
| [read_kind()](#read_kind) | Raise [Unsupported](sql.Unsupported.md#sverify.sql.Unsupported) if a table's column cannot have this kind, as `type_name` says. |
| [refuse_plan()](#refuse_plan) | Raise `ValueError` for a plan (Substrait JSON) this writer cannot write |
| [refused()](#refused) | The refusal of a function this dialect does not run. [to_sql](sql.to_sql.md#sverify.sql.to_sql) |
| [regex_extract()](#regex_extract) | `UnFn.regexExtract` (#50): group [group](group.md#sverify.group) of the first match of the |
| [regex_replace()](#regex_replace) | `UnFn.regexReplace` (#50): the first match of the constant `pattern` |
| [regex_search()](#regex_search) | Does the regular expression (a constant) match somewhere in `s`? |
| [repeat()](#repeat) | `s` `n` times, '' for `n ≤ 0`. |
| [replace()](#replace) | Every non-overlapping `pattern` (not empty) from the left. |
| [require_ordered()](#require_ordered) | Raise [Unsupported](sql.Unsupported.md#sverify.sql.Unsupported) for an ordering comparison of strings or |
| [result_kind()](#result_kind) | Raise [Unsupported](sql.Unsupported.md#sverify.sql.Unsupported) if a result column cannot have this kind. |
| [row_ordinal()](#row_ordinal) | An expression numbering a base table's rows in a fixed scan order, |
| [smallest_mode()](#smallest_mode) | `AggFn.mode` of the column `v` where the measure is sorted by its own |
| [sort_key()](#sort_key) | One ORDER BY key; [kind](types.Issue.md#sverify.types.Issue.kind) is what [expr](types.Issue.md#sverify.types.Issue.expr) is (a double's sort is |
| [stat_input()](#stat_input) | The values a `VAR_*` or `STDDEV_*` reads in place of `x`, the |
| [string_agg()](#string_agg) | `AggFn.concat` (#55): the strings of the column `v`, NULLs skipped, |
| [substring()](#substring) | Characters from 1-based [start](types.SourceRefresh.md#sverify.types.SourceRefresh.start) ≥ 1 on (`length` of them). |
| [time_add()](#time_add) | A time of day plus `0 ≤ micros` \< a day, wrapping around midnight |
| [time_add_micros()](#time_add_micros) | `ts ± us`, a count of microseconds from an expression. New on |
| [time_diff()](#time_diff) | `a - b` for timestamps, as an interval. |
| [time_micros()](#time_micros) | A timestamp as microseconds since 1970-01-01 (a BIGINT). |
| [time_of_day()](#time_of_day) | `Time.timeOfDay`: the TIME of a timestamp. |
| [time_part()](#time_part) | `Time.partOf` of a time of day, for its clock parts (`millisecond` |
| [time_trunc()](#time_trunc) | `Time.trunc` of a time of day, to a unit of an hour or less. |
| [to_date()](#to_date) | `UnFn.toDate`: the calendar day of a timestamp (rounding down). |
| [to_duckdb()](#to_duckdb) | A refusal of this dialect for [reason](types.Postcondition.md#sverify.types.Postcondition.reason), where DuckDB's writer |
| [to_instant()](#to_instant) | `UnFn.atUtc true`: the instant of a naive timestamp's wall clock in UTC, |
| [to_naive()](#to_naive) | `UnFn.atUtc false`: the naive timestamp of an instant's UTC wall clock. |
| [trim()](#trim) | Remove characters of the set `chars` from the start and/or end. |
| [trunc_div()](#trunc_div) | `a / b` rounded toward zero, for `b <> 0`; must raise on `MIN / -1`. |
| [trunc_mod()](#trunc_mod) | The remainder of [trunc_div](sql.Dialect.md#sverify.sql.Dialect.trunc_div), with the sign of `a`, for `b` not 0 or -1. |
| [union_all()](#union_all) | The branches, each a plain `SELECT`, in one flat `UNION ALL`: one |
| [unnest_from()](#unnest_from) | [source](io.Sink.md#sverify.io.Sink.source) joined with the elements of its list column `lst`, as |
| [values()](#values) | A FROM item with these rows (at least one) and column names. |
| [var_nan()](#var_nan) | A variance's `body` (over the window `over`, or the group with |
| [where()](#where) | The condition `a` of a filter, which keeps a row only when it is TRUE: |
| [window_float_sum()](#window_float_sum) | `floatSumCR` of the frame's doubles (D25): the engine's own `SUM`, |
| [window_int_sum()](#window_int_sum) | `SUM` of BIGINTs over a frame; must raise where it leaves 64 bits. |
| [window_pick()](#window_pick) | `AggFn.pick` over the frame `w` (#811): the frame's first or last value of |
| [window_string_agg()](#window_string_agg) | `AggFn.concat` over the frame `w` (#1915): the frame's non-NULL |
| [zero_pad()](#zero_pad) | The integer `n ≥ 0` in decimal, padded with zeros to `width` digits |

------------------------------------------------------------------------


#### add_months()


`Time.addMonths`: the same day `months` months later, clamped to


Usage

``` python
add_months(x, months, kind)
```


the end of that month ([kind](types.Issue.md#sverify.types.Issue.kind) is `date` or `time`).


------------------------------------------------------------------------


#### agg_filter()


`FILTER (WHERE keep)` of an aggregate, nothing without [keep](engines.Store.md#sverify.engines.Store.keep).


Usage

``` python
agg_filter(keep)
```


------------------------------------------------------------------------


#### as_time()


`UnFn.asTime`: the timestamp `us` microseconds after 1970-01-01.


Usage

``` python
as_time(us)
```


------------------------------------------------------------------------


#### asof_join()


The as-of join of `left` and `right` as a FROM clause (DuckDB's


Usage

``` python
asof_join(left, right, eqs, on, outer, *, aliases, kinds)
```


`left ASOF [LEFT] JOIN right ON l = r AND ... AND l.on >= r.on`): per left row the right row of its equality group with the greatest `r.on` at or before `l.on` (#1447, \#3824; rulings 162, 424 and 440).

Above it the writer reads a left column as `<left alias>.<column>` and a matched right column as `<right alias>.<column>`, NULL for a left row without a match. `aliases` are those two names, and `kinds` the kinds of the keys and then of `on`, the same on both sides: what a dialect needs to write the join as a relation of its own over both sides, and an engine's own join does not read.


------------------------------------------------------------------------


#### bare_limit()


A `LIMIT` with no `ORDER BY` and no `OFFSET`.


Usage

``` python
bare_limit(count)
```


------------------------------------------------------------------------


#### bit_agg()


`AggFn.bit` (`bit_and`, `bit_or`, `bit_xor`) of the BIGINT column


Usage

``` python
bit_agg(fn, v, over)
```


`v` (over the window `over`, or grouped for `''`): NULLs skipped, NULL without values (#53).


------------------------------------------------------------------------


#### black_box()


The scalar black box `row` of `args` (`sverify.black_box`).


Usage

``` python
black_box(row, args)
```


------------------------------------------------------------------------


#### black_box_agg()


The aggregate black box `row` of the column `v`, NULLs skipped,


Usage

``` python
black_box_agg(row, v)
```


`row.empty` without values.


------------------------------------------------------------------------


#### bool_extreme()


`AggFn.min`/`max` of the booleans of `v`, over the window `over` or the group: of


Usage

``` python
bool_extreme(fn, v, over)
```


1 and 0, FALSE below TRUE.


------------------------------------------------------------------------


#### canon_key()


The key [expr](types.Issue.md#sverify.types.Issue.expr), a value of [kind](types.Issue.md#sverify.types.Issue.kind), in the form in which values the reference


Usage

``` python
canon_key(expr, kind)
```


holds equal are one, for an engine that tells some apart where it sorts or partitions rows (Snowflake: `-0.0` and `0.0`).

The writer calls it on each column a window, a deduplication, the first row per value of a DISTINCT measure or a shift by the group's mean ([stat_input](sql.Dialect.md#sverify.sql.Dialect.stat_input)) partitions by, and on the value key of a sort; the NaN rank reads [expr](types.Issue.md#sverify.types.Issue.expr). Group keys, join keys and comparisons don't pass through it, and only the key is rewritten: the column a query returns stays raw.

An override's result is equal to [expr](types.Issue.md#sverify.types.Issue.expr) wherever the reference holds two values apart, keeps their order, and is NULL exactly when [expr](types.Issue.md#sverify.types.Issue.expr) is. An engine package outside this repository that relies on it needs a sverify that calls it (0.13 on).


------------------------------------------------------------------------


#### cardinality()


`UnFn.cardinality`: the number of elements, NULL ones included.


Usage

``` python
cardinality(x)
```


------------------------------------------------------------------------


#### case_differs()


Does `s` hold a scalar of `which`'s raise set (D51)? The one predicate of the


Usage

``` python
case_differs(s, which)
```


writers' guard (`_Writer.case_only`) and, negated, of the inferred precondition [Report.check_inputs](Report.check_inputs.md#sverify.Report.check_inputs) checks.


------------------------------------------------------------------------


#### case_when()


`t` when `c` is TRUE, else `e` (also when `c` is NULL).


Usage

``` python
case_when(c, t, e)
```


------------------------------------------------------------------------


#### clamp_stat()


The clamp shims of D30: a variance or deviation at least `0`, a


Usage

``` python
clamp_stat(fn, x)
```


correlation in `[-1, 1]`, NaN kept. The exact value lies in the interval, so clamping never moves the engine's value further from it (`Stat.clamp_near`, `FloatMoments.lean`).


------------------------------------------------------------------------


#### collect()


`AggFn.collect` (#94): the values of the column `v` as a list, in the


Usage

``` python
collect(v, order, keep=None)
```


order `order`. [keep](engines.Store.md#sverify.engines.Store.keep) as for [pick](sql.Dialect.md#sverify.sql.Dialect.pick): the filter's column where the engine keeps NULLs, so the plan's filter skips them; the checker's plan writes NULL for no values (`AggShimKind.collect`, ruling 330).


------------------------------------------------------------------------


#### covar()


`AggFn.cov`/`corr` of the pairs `v` ([pair](sql.Dialect.md#sverify.sql.Dialect.pair)'s lists), the engine's own


Usage

``` python
covar(fn, v)
```


algorithm (#54); NULL cases are the caller's.


------------------------------------------------------------------------


#### cte_hint()


The hint that a common table expression is computed once


Usage

``` python
cte_hint(materialized)
```


(`materialized`) or inlined where it is read, where the dialect has one.


------------------------------------------------------------------------


#### date_add_days()


`BinFn.dateAdd`: `n` days after the DATE `d`.


Usage

``` python
date_add_days(d, n)
```


------------------------------------------------------------------------


#### date_days()


A DATE as days since 1970-01-01 (a BIGINT).


Usage

``` python
date_days(d)
```


------------------------------------------------------------------------


#### date_diff_days()


`BinFn.dateDiff`: the days from `b` to `a`.


Usage

``` python
date_diff_days(a, b)
```


------------------------------------------------------------------------


#### date_part()


`Time.datePart` of a timestamp: the proleptic Gregorian calendar,


Usage

``` python
date_part(part, ts)
```


`week` the ISO week, `dow` from Sunday = 0, `millisecond` and `microsecond` within the minute. Outside the portable profile's timestamps the writer raises first (D32), so any value does there.


------------------------------------------------------------------------


#### date_time()


`UnFn.dateTime`: a DATE as the TIMESTAMP of its midnight (#807).


Usage

``` python
date_time(d)
```


------------------------------------------------------------------------


#### date_to_time()


The midnight of a DATE, for one in the portable profile's dates.


Usage

``` python
date_to_time(d)
```


------------------------------------------------------------------------


#### date_trunc()


`Time.trunc`: rounded down to the unit, weeks from Monday.


Usage

``` python
date_trunc(unit, ts)
```


------------------------------------------------------------------------


#### day_interval()


`days` days, as a RANGE offset over a DATE.


Usage

``` python
day_interval(days)
```


------------------------------------------------------------------------


#### day_part()


`UnFn.dayPart`: the part of a DATE's midnight, for a date in the


Usage

``` python
day_part(part, d)
```


portable profile's dates (the caller checks).


------------------------------------------------------------------------


#### decimal_abs()


`|a|` of a `DECIMAL` of type `k`, exactly.


Usage

``` python
decimal_abs(a, k=None)
```


------------------------------------------------------------------------


#### decimal_arith()


`a op b` of decimals or integers (of kinds `kinds`), exactly, as a


Usage

``` python
decimal_arith(op, a, b, sa, k, kinds=None)
```


`DECIMAL(p, s)`. A product widens `a` (of scale `sa`) to 38 digits first, so that the engine's own result type cannot overflow before the portable profile's (duckdb-decimal-int-literal-digits).


------------------------------------------------------------------------


#### decimal_avg()


`SUM(v) / COUNT(v)` at scale `a.s + 4` (`decimalAvgs`); NULL with


Usage

``` python
decimal_avg(v, a, k)
```


no values.


------------------------------------------------------------------------


#### decimal_cast()


A decimal, integer or double (`src`) as a `DECIMAL(p, s)`, rounding


Usage

``` python
decimal_cast(a, k, src=None)
```


half away from zero to a smaller scale; a double as `round(x · 10ˢ)` in doubles (`FloatCode.toDecimal?`).


------------------------------------------------------------------------


#### decimal_compare()


`a = b` or `a < b` ([op](types.Needed.md#sverify.types.Needed.op) is `eq` or `lt`) of decimals or integers, exactly, at


Usage

``` python
decimal_compare(op, a, ka, b, kb, lits=(None, None))
```


any scales (#27). The engine's own comparison casts both sides to one type, which raises where a value does not fit it (#1498; DuckDB's `DECIMAL(38, s)`, duckdb-coerce-int-decimal); a dialect that does so writes the comparison without the cast. `lits` says which side is a constant, as its unscaled value and scale (`_literal`).


------------------------------------------------------------------------


#### decimal_div()


`a / b`, a decimal of scale `sa` by an integer, at scale `k.s`,


Usage

``` python
decimal_div(a, b, sa, k)
```


rounded half away from zero (`roundDivInt?`), in 128-bit integers; NULL for `b = 0` (`BinFn.ddiv`).


------------------------------------------------------------------------


#### decimal_lit()


The `DECIMAL(p, s)` of unscaled value `m`.


Usage

``` python
decimal_lit(m, k)
```


------------------------------------------------------------------------


#### decimal_mod()


`a % b` of decimals or integers, the remainder with the dividend's sign


Usage

``` python
decimal_mod(a, b, k)
```


(D62), as a `DECIMAL(p, s)`. The engine's own result type may be wider: the cast never raises, as the remainder fits the portable profile's type.


------------------------------------------------------------------------


#### decimal_neg()


`-a` of a `DECIMAL` of type `k`, exactly.


Usage

``` python
decimal_neg(a, k=None)
```


------------------------------------------------------------------------


#### decimal_pair()


Called for a comparison, `GREATEST` or `LEAST` with a decimal operand, before


Usage

``` python
decimal_pair(what, ka, kb)
```


the engine brings the two to one type. A dialect whose common type rounds an operand (Spark, past 38 digits, \#1484) refuses the pair here; an operand of unknown kind (a `NULL` literal) is not checked. Default: nothing.


------------------------------------------------------------------------


#### decimal_to_float()


Correctly rounded: through the decimal's text.


Usage

``` python
decimal_to_float(a)
```


------------------------------------------------------------------------


#### decimal_to_int()


`dtrunc`: truncated toward zero, a `BIGINT`; fails outside 64 bits.


Usage

``` python
decimal_to_int(a)
```


------------------------------------------------------------------------


#### decimal_to_str()


A `DECIMAL(p, s)`'s text (D72): `-` for a negative value, the integer part with at


Usage

``` python
decimal_to_str(a, p, s)
```


least one digit, then `.` and exactly `s` digits (none for `s = 0`).


------------------------------------------------------------------------


#### decimal_to_wide()


`dtrunc` in 128 bits, for a `narrow` that checks the 64-bit range after it


Usage

``` python
decimal_to_wide(a)
```


(ruling 284's X2); None where the dialect writes [decimal_to_int](sql.Dialect.md#sverify.sql.Dialect.decimal_to_int) instead.


------------------------------------------------------------------------


#### epoch_us()


`UnFn.epochUs`: a timestamp's microseconds since 1970-01-01 (#809).


Usage

``` python
epoch_us(ts)
```


------------------------------------------------------------------------


#### fit_int()


`overflow` = [mode](sql.Dialect.md#sverify.sql.Dialect.mode) (`SILENT` or `SATURATE`) of [op](types.Needed.md#sverify.types.Needed.op) (`+`, `-`, `*`, or


Usage

``` python
fit_int(mode, bits, op, args)
```


`-` negating one argument) at `bits` bits (`UnFn.fit`, \#241).


------------------------------------------------------------------------


#### float_abs()


IEEE's absolute value (D57): a zero of either sign is `0.0`, NaN stays NaN. An


Usage

``` python
float_abs(a)
```


engine whose own `ABS` gives it, by a fact, writes that.


------------------------------------------------------------------------


#### float_ceil()


Exact; NaN/±inf stay.


Usage

``` python
float_ceil(x)
```


------------------------------------------------------------------------


#### float_eq()


Equality of doubles: NaN = NaN (IEEE has NaN \<\> NaN).


Usage

``` python
float_eq(a, b)
```


------------------------------------------------------------------------


#### float_extreme()


`AggFn.min`/`max` ([fn](sql.Dialect.md#sverify.sql.Dialect.fn) is `MIN` or `MAX`) of the doubles of `v`, over


Usage

``` python
float_extreme(fn, v, over)
```


the window `over` or the group: by their codes, NaN above `+∞` (#371).


------------------------------------------------------------------------


#### float_floor()


Exact; NaN/±inf stay.


Usage

``` python
float_floor(x)
```


------------------------------------------------------------------------


#### float_lit()


A double: NaN, ±inf, or a number; `-0.0` keeps its sign (D31).


Usage

``` python
float_lit(f)
```


------------------------------------------------------------------------


#### float_logb()


`ln x / ln b`, for positive `x` and `b`, `b` not 1.


Usage

``` python
float_logb(x, b)
```


------------------------------------------------------------------------


#### float_lt()


`<` of doubles: NaN is above everything else.


Usage

``` python
float_lt(a, b)
```


------------------------------------------------------------------------


#### float_mod()


`BinFn.fmod`, C's `fmod`: the sign of `a`; NaN for a NaN or an


Usage

``` python
float_mod(a, b)
```


infinite `a`, and `a` for an infinite `b`. By zero it raises, as [int_mod](sql.Dialect.md#sverify.sql.Dialect.int_mod), but `NULL % 0.0` is NULL. The edge cases are written out, so that engines agree on them (Spark's ANSI `%` raises on zero, DuckDB gives NaN); only finite operands reach the engine's `%`.


------------------------------------------------------------------------


#### float_neg()


IEEE negation; NaN stays NaN, and `-0.0` is the portable profile's too (D31).


Usage

``` python
float_neg(a)
```


------------------------------------------------------------------------


#### float_pow()


C's `pow`: IEEE results, no errors.


Usage

``` python
float_pow(a, b)
```


------------------------------------------------------------------------


#### float_rank()


1 for NaN, 0 for other doubles, NULL for NULL: NaN is above `inf`.


Usage

``` python
float_rank(x)
```


------------------------------------------------------------------------


#### float_round()


To an integer, halves away from zero; NaN/±inf stay.


Usage

``` python
float_round(x)
```


------------------------------------------------------------------------


#### float_round_even()


`UnFn.froundEven` (D55): to an integer, halves to the even one;


Usage

``` python
float_round_even(x)
```


NaN/±inf stay. A dialect writes it once its engine's facts say how.


------------------------------------------------------------------------


#### float_round_to()


`ROUND(x, d)` as `FloatCode.roundTo` (DuckDB 2.0's, \#335): with


Usage

``` python
float_round_to(x, digits)
```


`m = 10^|d|`, `round(x · m) / m` for `d ≥ 0` and `round(x / m) · m` for `d < 0`, `x` where that is not finite; 0 for `d < 0` when `m` is `±∞`. `±∞` and NaN stay.


------------------------------------------------------------------------


#### float_sum()


`floatSumCR` (D25): the engine's own `SUM`, within the plan's bound


Usage

``` python
float_sum(v, o)
```


of the correctly rounded sum (`epsilon_sum_cr`). `o`, the row's ordinal, is not needed.


------------------------------------------------------------------------


#### float_to_int()


`CAST(x AS BIGINT)`: truncation toward zero; NaN, ±inf and values


Usage

``` python
float_to_int(x)
```


outside 64 bits must raise (Lean: NULL).


------------------------------------------------------------------------


#### float_to_int_or_null()


`TRY_CAST(x AS BIGINT)` (`UnFn.ftoiOrNull`, \#58): truncation toward


Usage

``` python
float_to_int_or_null(x)
```


zero, NULL for NaN, ±inf and values outside 64 bits.


------------------------------------------------------------------------


#### float_var()


`AggFn.var` of the doubles of `v` with the engine's own algorithm


Usage

``` python
float_var(fn, v)
```


(#54): `VAR_SAMP`, `VAR_POP`, `STDDEV_SAMP` or `STDDEV_POP`.


------------------------------------------------------------------------


#### fn()


The function [name](io.Secret.md#sverify.io.Secret.name) of `args` (SQL text), as this dialect spells it


Usage

``` python
fn(name, *args)
```


([spellings](sql.Dialect.md#sverify.sql.Dialect.spellings)) or else as the function table does (`sverify._functions`). Refused where its engine's plugin refuses it ([EnginePlugin.refuses](engines.EnginePlugin.md#sverify.engines.EnginePlugin.refuses)), also where the plan calls it by another name (a logarithm to a base is written with `ln`).


------------------------------------------------------------------------


#### greatest()


`GREATEST(a, b)`, skipping NULLs.


Usage

``` python
greatest(a, b)
```


------------------------------------------------------------------------


#### ilike()


`LIKE` ignoring case (ASCII text only), with [like](sql.Dialect.md#sverify.sql.Dialect.like)'s escapes.


Usage

``` python
ilike(s, pattern)
```


------------------------------------------------------------------------


#### int_avg()


`AggFn.iavg` of the BIGINT column `v` (over the window `over`, or


Usage

``` python
int_avg(v, over)
```


grouped for `''`): the exact mean, truncated toward zero; NULL without values (#209).


------------------------------------------------------------------------


#### int_div()


`BinFn.idiv`: truncating; division by zero raises (Lean: NULL), but


Usage

``` python
int_div(a, b)
```


`NULL / 0` is NULL, as in `Safety.lean` (only integers divide).


------------------------------------------------------------------------


#### int_lit()


A BIGINT constant; `i` is in the 64-bit range.


Usage

``` python
int_lit(i)
```


------------------------------------------------------------------------


#### int_mod()


`BinFn.imod`: the sign of `a`; by zero raises (Lean: NULL), by -1 is 0;


Usage

``` python
int_mod(a, b)
```


`NULL % 0` is NULL.


------------------------------------------------------------------------


#### int_pow()


`BinFn.ipow` with a constant exponent: a negative exponent, or a


Usage

``` python
int_pow(a, b)
```


result outside 64 bits, raises (Lean: NULL); NULL stays NULL.


------------------------------------------------------------------------


#### int_pow_var()


`BinFn.ipow` with an exponent column: as [int_pow](sql.Dialect.md#sverify.sql.Dialect.int_pow), row by row.


Usage

``` python
int_pow_var(a, b)
```


------------------------------------------------------------------------


#### int_product()


`a` multiplied `n` times (1 ≤ n ≤ 64), raising on 64-bit overflow.


Usage

``` python
int_product(a, n)
```


------------------------------------------------------------------------


#### int_sum()


`SUM` of the BIGINT column `v`, exactly; a sum outside 64 bits


Usage

``` python
int_sum(v)
```


raises (DataFusion wraps around, Lean's sum is the true one).


------------------------------------------------------------------------


#### int_to_str()


Decimal digits with a leading `-` for negatives (Lean's `toString`).


Usage

``` python
int_to_str(a)
```


------------------------------------------------------------------------


#### interval_micros()


The microseconds of an interval of days or less. New on DuckDB


Usage

``` python
interval_micros(iv)
```


only (#271).


------------------------------------------------------------------------


#### is_ascii()


Is every character of `s` ASCII? (Its UTF-8 bytes are its characters.)


Usage

``` python
is_ascii(s)
```


------------------------------------------------------------------------


#### is_inf()


TRUE for `±∞`, NULL for NULL.


Usage

``` python
is_inf(x)
```


------------------------------------------------------------------------


#### is_nan()


TRUE for NaN, NULL for NULL.


Usage

``` python
is_nan(x)
```


------------------------------------------------------------------------


#### is_true()


TRUE when `a` is TRUE, FALSE when it is FALSE or NULL.


Usage

``` python
is_true(a)
```


------------------------------------------------------------------------


#### join_term()


The conjunct `a` of a join's condition, or of an `EXISTS`'s, that is more than


Usage

``` python
join_term(a)
```


a comparison of columns: as it stands, or in a form that the engine evaluates only there (DuckDB). Both keep a pair of rows only when `a` is TRUE.


------------------------------------------------------------------------


#### keeps_nulls()


Does the engine's own [fn](sql.Dialect.md#sverify.sql.Dialect.fn) keep a NULL value (`sverify._checker.keeps_nulls`)?


Usage

``` python
keeps_nulls(fn)
```


Only a writer of the checker's plan ([engine_plan](engines.plan.engine_plan.md#sverify.engines.plan.engine_plan)) asks: that plan's filter skips the NULLs (`AggShimKind.nulls`), so the writer writes the filter as a `FILTER` (ruling 347).


------------------------------------------------------------------------


#### least()


`LEAST(a, b)`, skipping NULLs.


Usage

``` python
least(a, b)
```


------------------------------------------------------------------------


#### like()


`s LIKE pattern` with `\` as the escape character; the pattern has


Usage

``` python
like(s, pattern)
```


no trailing lone backslash ([like_pattern](sql.Dialect.md#sverify.sql.Dialect.like_pattern)).


------------------------------------------------------------------------


#### like_pattern()


[like_pattern](sql.Dialect.md#sverify.sql.Dialect.like_pattern) of a computed pattern: a backslash appended when `p`


Usage

``` python
like_pattern(p)
```


ends with an odd number of them.


------------------------------------------------------------------------


#### list_element()


`UnFn.listElement`: zero-based, from the end for a negative offset,


Usage

``` python
list_element(x, offset)
```


NULL out of range (#94).


------------------------------------------------------------------------


#### list_fn()


DuckDB's list functions (#810, \#812): `list_prepend`,


Usage

``` python
list_fn(name, args)
```


`list_concat`, `list_contains`, `list_position` (`BinFn` of the same names) and `flatten` (`UnFn.flatten`). New functions run on DuckDB only (#271).


------------------------------------------------------------------------


#### list_lit()


A list literal of the SQL items, of kind [kind](types.Issue.md#sverify.types.Issue.kind) (#94).


Usage

``` python
list_lit(items, kind)
```


------------------------------------------------------------------------


#### list_lt()


`Value.listLt3`: `a < b` of two lists, lexicographically; a proper


Usage

``` python
list_lt(a, b)
```


prefix is smaller, two NULL elements are equal, and a NULL element against a value makes the result NULL (#207).


------------------------------------------------------------------------


#### lowered()


[fn](sql.Dialect.md#sverify.sql.Dialect.fn) of `args` as the engine's generated, proved lowering writes it


Usage

``` python
lowered(fn, args, kind, consts=())
```


(`sverify.sql.lowering`, \#241), or None where there is none and the printer writes it by hand. [kind](types.Issue.md#sverify.types.Issue.kind) is the result's. `consts`: each argument's value where it is a literal, so the guards that cannot fire for it are left out.


------------------------------------------------------------------------


#### mode()


`AggFn.mode` (#53): the most frequent value of the column `v`, of the


Usage

``` python
mode(v, order)
```


values that tie the first in the order `order`; NULL without values.


------------------------------------------------------------------------


#### nan_count()


The number of NaN values of `v` (in the frame `over`, for a window).


Usage

``` python
nan_count(v, over="")
```


[nan_through](sql.Dialect.md#sverify.sql.Dialect.nan_through) and a statistic's `agg_finite` check write the same text, so an engine computes the aggregate once.


------------------------------------------------------------------------


#### nan_through()


`body`, or NaN where a value of `v` is NaN, as in `varOf`: the


Usage

``` python
nan_through(v, over, body)
```


NaN guard of DD-3 (`Stat.nanGuard_varStat`).


------------------------------------------------------------------------


#### narrow_or_null()


`TRY_CAST(x AS INT)` to `bits` bits (`UnFn.narrowOrNull`, \#58): `x`,


Usage

``` python
narrow_or_null(x, bits)
```


or NULL where it does not fit.


------------------------------------------------------------------------


#### no_row_order()


The refusal of [row_ordinal](sql.Dialect.md#sverify.sql.Dialect.row_ordinal) for an engine whose tables have no row


Usage

``` python
no_row_order(engine)
```


order, naming the two ways on.


------------------------------------------------------------------------


#### not_distinct()


`a = b` with NULL equal to NULL, where the dialect has a form of


Usage

``` python
not_distinct(a, b)
```


its own; None writes it out as a `CASE`.


------------------------------------------------------------------------


#### not_finite()


TRUE for NaN and `±∞`, NULL for NULL: the condition a double


Usage

``` python
not_finite(x)
```


aggregate's checks read (ruling 200 A4(3), ruling 212 C1).


------------------------------------------------------------------------


#### not_written()


The refusal of [what](types.Issue.md#sverify.types.Issue.what), a construct this dialect's writer does not


Usage

``` python
not_written(what, issue=None)
```


write yet ([to_duckdb](sql.Dialect.md#sverify.sql.Dialect.to_duckdb)).


------------------------------------------------------------------------


#### ntile()


`NTILE(n) over` for a positive constant `n` of 64 bits.


Usage

``` python
ntile(n, over)
```


------------------------------------------------------------------------


#### octet_length()


The size of `s` in UTF-8 bytes.


Usage

``` python
octet_length(s)
```


------------------------------------------------------------------------


#### over_frame()


`OVER (PARTITION BY … ORDER BY … frame)`.


Usage

``` python
over_frame(partition, order, frame)
```


------------------------------------------------------------------------


#### pair()


`BinFn.pair`: the two doubles as a list, NULL if either is (#54).


Usage

``` python
pair(a, b)
```


------------------------------------------------------------------------


#### pair_item()


The first (`i` = 1) or second double of the pair `v`.


Usage

``` python
pair_item(v, i)
```


------------------------------------------------------------------------


#### pick()


`AggFn.pick` (#55): the first or last value of the column `v` in the


Usage

``` python
pick(fn, v, order, keep=None)
```


order `order`; NULL without values. Where the engine skips NULLs (`sverify._checker.keeps_nulls`), the measure's filter reaches `v` as a NULL mask; where it keeps them, [keep](engines.Store.md#sverify.engines.Store.keep) is the filter's column, written as the aggregate's `FILTER`, and the plan's filter skips the NULLs (`AggShimKind.nulls`, ruling 347).


------------------------------------------------------------------------


#### quantile()


`AggFn.quantile` (#53) of the column `v` for the decimal literal `q`:


Usage

``` python
quantile(cont, v, q)
```


the value at position `⌈n·q⌉` (`quantile_disc`), or the linear interpolation of the doubles at `⌊(n−1)·q⌋` and `⌈(n−1)·q⌉` (`quantile_cont`); NULLs skipped, NULL without values.


------------------------------------------------------------------------


#### raise\_()


An expression of type [kind](types.Issue.md#sverify.types.Issue.kind) that fails at run time with [message](types.Issue.md#sverify.types.Issue.message)


Usage

``` python
raise_(message, dep, kind, issue)
```


when evaluated (and is NULL when `dep` is NULL). Only evaluated in a `CASE` branch that needs it. [issue](types.Needed.md#sverify.types.Needed.issue) is the [Issue](types.Issue.md#sverify.types.Issue) of `Safety.lean` the raise enforces: written SQL raises only where Safety reports one (`tests/test_guards_issues.py`).


------------------------------------------------------------------------


#### raise_always()


[raise_](sql.Dialect.md#sverify.sql.Dialect.raise_) that fails on every row it's evaluated on, NULL `dep`


Usage

``` python
raise_always(message, dep, kind, issue)
```


included: Lean's `UnFn.raise` (`Lowering.ref_raise`), which the lowered templates and the plan's `raise` render (#4511). Its dependency is never NULL and still reads `dep`, so the engine cannot fold it.


------------------------------------------------------------------------


#### range_key()


The ORDER BY key of a RANGE frame with offsets over `x` of [kind](types.Issue.md#sverify.types.Issue.kind),


Usage

``` python
range_key(x, kind)
```


for a dialect whose own bound arithmetic differs from the plan's: an integer, rewritten to `int` order, or a timestamp's microseconds, which takes the `int` offset. None orders by `x` itself.


------------------------------------------------------------------------


#### read_kind()


Raise [Unsupported](sql.Unsupported.md#sverify.sql.Unsupported) if a table's column cannot have this kind, as `type_name` says.


Usage

``` python
read_kind(kind)
```


A dialect that reads a type it doesn't write overrides this.


------------------------------------------------------------------------


#### refuse_plan()


Raise `ValueError` for a plan (Substrait JSON) this writer cannot write


Usage

``` python
refuse_plan(plan)
```


for its engine, which the route check reports before anything runs (`sverify.routes`, ruling 456 W1): a route that is not refused claims the plan can be written. The default writes it and turns the writer's [Unsupported](sql.Unsupported.md#sverify.sql.Unsupported) into the refusal (#4359). It refuses only what no run could write: a refusal that depends on the report (its checks, its ties, what its result observes) is [to_sql](sql.to_sql.md#sverify.sql.to_sql)'s. A plan the writer cannot read is refused too: every run reads it first.

It writes a plain run's SQL first, which [to_sql](sql.to_sql.md#sverify.sql.to_sql) keeps for the run, and where that fails the other runs': the same without ties, and without checks, the rows as a multiset, with and without ties.


------------------------------------------------------------------------


#### refused()


The refusal of a function this dialect does not run. [to_sql](sql.to_sql.md#sverify.sql.to_sql)


Usage

``` python
refused(fn)
```


raises it before writing anything (`sverify._support`); the hooks of those functions raise it too, for a dialect the table misses.


------------------------------------------------------------------------


#### regex_extract()


`UnFn.regexExtract` (#50): group [group](group.md#sverify.group) of the first match of the


Usage

``` python
regex_extract(s, pattern, group)
```


constant `pattern` in `s`, `''` where there is none.


------------------------------------------------------------------------


#### regex_replace()


`UnFn.regexReplace` (#50): the first match of the constant `pattern`


Usage

``` python
regex_replace(s, pattern, replacement, every)
```


in `s`, or every match, replaced (`\1` is a group).


------------------------------------------------------------------------


#### regex_search()


Does the regular expression (a constant) match somewhere in `s`?


Usage

``` python
regex_search(s, pattern)
```


Regular expressions are black boxes in Lean; each engine has its own dialect, which agrees with Rust's on simple patterns.


------------------------------------------------------------------------


#### repeat()


`s` `n` times, '' for `n ≤ 0`.


Usage

``` python
repeat(s, n)
```


------------------------------------------------------------------------


#### replace()


Every non-overlapping `pattern` (not empty) from the left.


Usage

``` python
replace(s, pattern, replacement)
```


------------------------------------------------------------------------


#### require_ordered()


Raise [Unsupported](sql.Unsupported.md#sverify.sql.Unsupported) for an ordering comparison of strings or


Usage

``` python
require_ordered(kind)
```


booleans unless the dialect has [orders_text](sql.Dialect.md#sverify.sql.Dialect.orders_text).


------------------------------------------------------------------------


#### result_kind()


Raise [Unsupported](sql.Unsupported.md#sverify.sql.Unsupported) if a result column cannot have this kind.


Usage

``` python
result_kind(kind)
```


------------------------------------------------------------------------


#### row_ordinal()


An expression numbering a base table's rows in a fixed scan order,


Usage

``` python
row_ordinal()
```


used where Lean's list order matters (below FETCH and windows).


------------------------------------------------------------------------


#### smallest_mode()


`AggFn.mode` of the column `v` where the measure is sorted by its own


Usage

``` python
smallest_mode(v)
```


value ascending first: of the values that tie, the smallest ([smallest_modes](sql.Dialect.md#sverify.sql.Dialect.smallest_modes)).


------------------------------------------------------------------------


#### sort_key()


One ORDER BY key; [kind](types.Issue.md#sverify.types.Issue.kind) is what [expr](types.Issue.md#sverify.types.Issue.expr) is (a double's sort is


Usage

``` python
sort_key(expr, desc, nulls_first, kind=None)
```


already split into rank and value keys).


------------------------------------------------------------------------


#### stat_input()


The values a `VAR_*` or `STDDEV_*` reads in place of `x`, the


Usage

``` python
stat_input(x, partition)
```


measure's argument over the group `partition` (its keys as [canon_key](sql.Dialect.md#sverify.sql.Dialect.canon_key) writes them), or None for `x` itself. A shift by a constant per group keeps the portable profile's value (`momentNum_shift`).


------------------------------------------------------------------------


#### string_agg()


`AggFn.concat` (#55): the strings of the column `v`, NULLs skipped,


Usage

``` python
string_agg(v, sep, order)
```


in the order `order`, joined by `sep`; NULL without values.


------------------------------------------------------------------------


#### substring()


Characters from 1-based [start](types.SourceRefresh.md#sverify.types.SourceRefresh.start) ≥ 1 on (`length` of them).


Usage

``` python
substring(s, start, length)
```


------------------------------------------------------------------------


#### time_add()


A time of day plus `0 ≤ micros` \< a day, wrapping around midnight


Usage

``` python
time_add(t, micros)
```


(`Time.timeOfDay` of the sum).


------------------------------------------------------------------------


#### time_add_micros()


`ts ± us`, a count of microseconds from an expression. New on


Usage

``` python
time_add_micros(ts, us, sub)
```


DuckDB only (#271).


------------------------------------------------------------------------


#### time_diff()


`a - b` for timestamps, as an interval.


Usage

``` python
time_diff(a, b)
```


------------------------------------------------------------------------


#### time_micros()


A timestamp as microseconds since 1970-01-01 (a BIGINT).


Usage

``` python
time_micros(ts)
```


------------------------------------------------------------------------


#### time_of_day()


`Time.timeOfDay`: the TIME of a timestamp.


Usage

``` python
time_of_day(ts)
```


------------------------------------------------------------------------


#### time_part()


`Time.partOf` of a time of day, for its clock parts (`millisecond`


Usage

``` python
time_part(part, t)
```


and `microsecond` within the minute).


------------------------------------------------------------------------


#### time_trunc()


`Time.trunc` of a time of day, to a unit of an hour or less.


Usage

``` python
time_trunc(unit, t)
```


------------------------------------------------------------------------


#### to_date()


`UnFn.toDate`: the calendar day of a timestamp (rounding down).


Usage

``` python
to_date(ts)
```


------------------------------------------------------------------------


#### to_duckdb()


A refusal of this dialect for [reason](types.Postcondition.md#sverify.types.Postcondition.reason), where DuckDB's writer


Usage

``` python
to_duckdb(reason, issue=None, rewrite="")
```


writes the construct: the exit is `rewrite` (a change to the plan), when there is one, or `engine="duckdb"`; [issue](types.Needed.md#sverify.types.Needed.issue) tracks this dialect's ([not_yet](sql.Dialect.md#sverify.sql.Dialect.not_yet) by default).


------------------------------------------------------------------------


#### to_instant()


`UnFn.atUtc true`: the instant of a naive timestamp's wall clock in UTC,


Usage

``` python
to_instant(ts)
```


the same microseconds; no session zone is read.


------------------------------------------------------------------------


#### to_naive()


`UnFn.atUtc false`: the naive timestamp of an instant's UTC wall clock.


Usage

``` python
to_naive(instant)
```


------------------------------------------------------------------------


#### trim()


Remove characters of the set `chars` from the start and/or end.


Usage

``` python
trim(s, chars, left, right)
```


------------------------------------------------------------------------


#### trunc_div()


`a / b` rounded toward zero, for `b <> 0`; must raise on `MIN / -1`.


Usage

``` python
trunc_div(a, b)
```


------------------------------------------------------------------------


#### trunc_mod()


The remainder of [trunc_div](sql.Dialect.md#sverify.sql.Dialect.trunc_div), with the sign of `a`, for `b` not 0 or -1.


Usage

``` python
trunc_mod(a, b)
```


------------------------------------------------------------------------


#### union_all()


The branches, each a plain `SELECT`, in one flat `UNION ALL`: one


Usage

``` python
union_all(*branches)
```


operator throughout, so no engine reads it nested otherwise.


------------------------------------------------------------------------


#### unnest_from()


joined with the elements of its list column `lst`, as


Usage

``` python
unnest_from(source, lst, alias)
```


`alias(e, i)`: element and 1-based position, no row for a NULL or empty list (`Rel.unnest`, \#94).


------------------------------------------------------------------------


#### values()


A FROM item with these rows (at least one) and column names.


Usage

``` python
values(rows, columns)
```


------------------------------------------------------------------------


#### var_nan()


A variance's `body` (over the window `over`, or the group with


Usage

``` python
var_nan(v, over, body)
```


`""`) where a value of `v` may be NaN: [nan_through](sql.Dialect.md#sverify.sql.Dialect.nan_through), unless the engine's profile states its `agg.var` `stat_algo` row without that shim, its own `VAR_*` giving NaN there (spark-var-pop-one-nan). A dialect without a profile keeps the guard.


------------------------------------------------------------------------


#### where()


The condition `a` of a filter, which keeps a row only when it is TRUE:


Usage

``` python
where(a)
```


`is_true(a)`, or `a` itself (Snowflake), which says the same in a `WHERE`.


------------------------------------------------------------------------


#### window_float_sum()


`floatSumCR` of the frame's doubles (D25): the engine's own `SUM`,


Usage

``` python
window_float_sum(v, over, moving)
```


within the plan's bound where its window algorithm sums the frame's own values (`window_sum_algo`, \#1032). `moving`: rows leave the frame (`frame_moves`), where an engine that slides subtracts the rows that leave it.


------------------------------------------------------------------------


#### window_int_sum()


`SUM` of BIGINTs over a frame; must raise where it leaves 64 bits.


Usage

``` python
window_int_sum(v, over)
```


------------------------------------------------------------------------


#### window_pick()


`AggFn.pick` over the frame `w` (#811): the frame's first or last value of


Usage

``` python
window_pick(fn, v, w, ignore_nulls)
```


`v` in the window's order. With `ignore_nulls`, which the plan states by `null_handling: IGNORE_NULLS` (ruling 353), its first or last non-NULL value, NULL without one (`FIRST_VALUE(v IGNORE NULLS)`). New on DuckDB only (#271).


------------------------------------------------------------------------


#### window_string_agg()


`AggFn.concat` over the frame `w` (#1915): the frame's non-NULL


Usage

``` python
window_string_agg(v, sep, order, w, in_order=True)
```


strings ordered by `order` (the node's order of its rows), joined by `sep`; NULL without values. `in_order`: `w`'s own ORDER BY is `order`, which a dialect that cannot order the inputs itself needs. New on DuckDB only (#271).


------------------------------------------------------------------------


#### zero_pad()


The integer `n ≥ 0` in decimal, padded with zeros to `width` digits


Usage

``` python
zero_pad(n, width)
```


(`lpad` would cut a longer one).

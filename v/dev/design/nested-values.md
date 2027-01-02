# Nested values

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

Sverify's Lean model has lists and structs, and two operations over them. [collect](../reference/sql.Dialect.md#sverify.sql.Dialect.collect) builds a list from a group's rows (Ibis `ArrayCollect`, Polars `implode`). `unnest` turns a list into rows (Ibis `TableUnnest`, Polars `explode`). Maps and JSON are out of scope ([Follow-ups](#follow-ups)).


# Values

``` lean
inductive Value where
  | null | bool (b : Bool) | int (i : Int) | str (s : String)
  | list (vs : List Value)
```

- `Value` has one nested constructor, and a list is `.list vs`. A struct is the list of its fields, in order, since the model is positional everywhere: rows are lists of values, and columns are ordinals. The type ([Kind](../reference/sql.Kind.md#sverify.sql.Kind)) in the parser and the writer says whether a column holds a list or a struct. A map would be a list of two-field structs. Lists of lists nest.

- Equality is structural. Its `DecidableEq` instance is written by hand, since `deriving` does not handle the nested inductive. Two lists are equal when they have the same length and equal elements, with NULL elements equal to NULL. DuckDB gives the same for `=`, `GROUP BY` and `DISTINCT` on lists (`[1, NULL] = [1, NULL]` is TRUE).

- `Value.le` is the order that `ORDER BY`, windows and `MIN`/`MAX` use. Lists compare lexicographically: a prefix comes first, and NULL elements come after every other value. DuckDB sorts `[] < [1] < [1, 2] < [1, NULL] < [NULL]`. NULL moves to the end of the type order (booleans \< integers \< strings \< lists \< NULL).

  That position applies only to nested NULLs. Sort keys place top-level NULLs by `NULLS FIRST/LAST` before comparing values, and `MIN`/`MAX` skip them. `Value.le` stays a total order, proved by mutual recursion over values and lists (`Value.le_trans`, `Value.le_total`, `Value.le_antisymm`).

- The comparison operators `<` and `<=` on lists are three-valued. `MIN` and `MAX` of lists order them as `ORDER BY` does ([Nested lists and structs](../semantics/portable-semantics.md#nested-lists-and-structs)). In DuckDB, `[1, NULL] < [1, 2]` and `[NULL] < [1]` are FALSE.


# Abstract values

`AVal` describes a column by kind, for contracts, runtime errors and keys. It records whether the column may be NULL, and which numbers, booleans, strings, lists and structs it may hold. Numbers are of a kind (`nk`) within an interval (`int`).

A list is described by its length (`card`, an interval) and by one abstract value for all its elements (`elems`). A struct is described by one abstract value per field ([fields](../reference/io.Secret.md#sverify.io.Secret.fields)). Membership, `AVal.Mem`, goes by the value's constructor (`analysis/Sverify/Analysis/Contracts/Lattice.lean`):

- `.list vs` is a member when `list` is set, `vs.length` is in `card` and every element is in `elems`.
- `.struct vs` is a member when `struct` is set and its fields are in [fields](../reference/io.Secret.md#sverify.io.Secret.fields), one each.

A function of scalars gives NULL on a list or a struct. Every scalar abstraction says so through `nonInt`, `nonBool` and `nonStr`, which include `nested`.

The checker proves three kinds of fact on lists. The soundness lemma of each step is in `Contracts/TransferSound.lean`, `Contracts/Refine.lean` and `Contracts/Sound.lean`.

- Element bounds and NOT NULL elements. These come from the declared element type, since `list<i64>` gives elements in the 64-bit range. They also come from a lambda's body over an element ([transform](../reference/transform.md#sverify.transform), `HoFn.abs_sound`), and from a precondition `all_match(l, x -> p)` (`Expr.refineL`'s lambda case).
- Length bounds. A precondition on `cardinality(l)` gives one (`refineCard`). `filter` keeps at most the list's length, and [transform](../reference/transform.md#sverify.transform) keeps the length. [collect](../reference/sql.Dialect.md#sverify.sql.Dialect.collect) gives at least one value.
- Reads of nested values. Through `UNNEST`, an element takes the column's place (`EnvMem.set_elem`). A list element may be NULL, unless the length puts it in range (`AVal.elementAbs_sound`). [cardinality](../reference/sql.Dialect.md#sverify.sql.Dialect.cardinality) gets the length bound (`AVal.cardAbs_sound`). A struct field gets its field's description (`AVal.fieldAbs_sound`), and `flatten` gets the inner lists' elements.

The abstraction does not describe relations between the elements of one list (sorted, distinct, the first larger than the last). It describes nothing of a list's elements past one level of `elems` through `flatten`. The other list functions (`list_prepend`, `list_concat`, `list_contains` and `list_position`) and [pair](../reference/sql.Dialect.md#sverify.sql.Dialect.pair) give `AVal.top`.

`=` on two lists is their structural equality (`BinFn.apply .eq`).


# Collect

`AggFn.collect` gives the list of a group's non-NULL values, or NULL when there are none. It matches Ibis's [collect()](../reference/sql.Dialect.md#sverify.sql.Dialect.collect), which is `ARRAY_AGG(x) FILTER (WHERE x IS NOT NULL)`. In DuckDB, `ARRAY_AGG` of no rows is NULL. `collect(include_null=True)` is `flatten` of the collected `[x]`, which is never NULL. Sverify refuses `distinct=True`.

A list built from rows is determined only when the aggregate orders the rows. Substrait orders them with `AggregateFunction.sorts`, and Ibis with `collect(order_by=…)`. In the model, `Measure` gains `sort : List SortKey` (columns of the input). The group's rows are sorted stably before they are collected.

Without a sort, `Rel.eval` collects in list order, which is the deterministic profile's order. The portable semantics allows every order ([tie order](../semantics/portable-semantics.md#tie-order-and-determinism)). Such a plan still checks, and its postconditions are proved for every order. The abstract value of the result says nothing about its elements, so no fact about element order is proved.

The differential tests compare unordered collects as multisets. The report marks the result as not [deterministic](../reference/types.Route.md#sverify.types.Route.deterministic) and names the aggregate in `tie_places`.

Ibis writes `array_agg` with the filter `x IS NOT NULL`. The model's measure skips NULLs, as every other measure does. DuckDB's `list(x)` keeps NULLs, and the SQL lift reads it as `flatten(array_agg([x]))` ([NULLs and order](../semantics/portable-semantics.md#nulls-and-order)). [collect](../reference/sql.Dialect.md#sverify.sql.Dialect.collect) is not decomposable, so it is neither sharded nor maintained incrementally.


# Unnest

Substrait has no standard relation for unnest (`table_functions.md` is unfinished). In the plan it is an `ExtensionSingleRel` with sverify's own detail:

``` json
{"extensionSingle": {"input": …, "detail": {
  "@type": "type.googleapis.com/sverify.Unnest", "column": 3, "keepEmpty": false}}}
```

In the model it is `Rel.unnest (input : Rel) (col : Nat)`. Each input row gives one output row per element of its list in column `col`. The element takes that column's place, as Ibis's `t.unnest("xs")` keeps the column where it was. An empty list or NULL gives no rows, as `UNNEST` does in DuckDB. Polars's `explode` gives one row of NULL for both, so the Polars engine filters those rows first.

`keep_empty=True` becomes a project in front of the unnest. The project replaces an empty or NULL list by `[NULL]` (ruling 181). The row keeps its other columns, and the input is read once. Sverify refuses `offset=`.

The unnest is a new `Rel` constructor, so every analysis gets a case:

- Arity: the input's.
- Well-formedness: `col` is in range, and the parser also checks that it is a list.
- Keys and facts: none, since an element can repeat.
- Abstract values: the input's, with `col` an element of its list (`EnvMem.set_elem`).
- Runtime errors: none of its own. An engine may push filters on the other columns below an `UNNEST`, onto rows whose lists may be empty. So `Rel.loose` of an unnest is the unnested loose input together with the loose input itself.
- Guard elimination: does not pass through it (`looseSub` is false).
- Incremental maintenance and sharding: none. The unnest is linear (`unnest (a ++ b) = unnest a ++ unnest b`). So `Rel.weighted_eval` and `Rel.shardSplit_sound` could extend to it, with weights copied to each element's row.

The differential test compares with DuckDB running Ibis's DuckDB SQL.


# Field and element access

The rules follow Substrait's spec and the backends (DuckDB, Polars, Spark):

- A struct field is `UnFn.structField i`, Substrait's `StructField` reference segment. A struct is the list of its fields, so this is element `i` of it. A NULL struct's fields are NULL.
- A list element is `UnFn.listElement off`, Substrait's `ListElement` segment. The offset is zero-based, and a negative offset counts from the end (`-1` is the last element). Out of range in either direction, the element is NULL, without wrapping (`Value.listElement`). The offset is a constant, so Ibis's `a[i]` needs a literal `i`. SQL's one-based `l[i]` is `i - 1`.
- `cardinality(l)` (`functions_list.yaml`) counts NULL elements. A NULL list gives NULL, and `[]` gives 0.
- `contains` is not a function of its own. Substrait has `any_match(l, x -> p)`, which ORs the predicate's results in Kleene logic. The frontend chooses the predicate. Ibis's `contains` is `x IS NOT DISTINCT FROM v`, so a NULL element matches nothing. `contains(NULL)` is refused: Ibis on DuckDB gives NULL for a non-empty list ([\#4352](https://github.com/AlexanderNenninger/sverify/issues/4352)). SQL functions keep their engine's meaning: Spark's `array_contains` is `x = v`.

The parser reads two kinds of reference. One points into the input row with nested segments (`structField` with a `child`). The other points into an expression's value (`"expression": …` with a segment). A struct field outside the struct makes an invalid plan, so the parser refuses it. The writer writes both kinds as references into the value.

The abstraction reads a list's elements and a struct's fields ([Abstract values](#abstract-values)). An element or a field is described by its list's or struct's description, and a cardinality by its length.


# Struct casts

Sverify refuses a cast to a type that holds a struct: a struct or a list of structs (`casts of structs are not supported`). The core cannot build a struct from expressions. The three engines also pair a struct cast's fields differently: DuckDB by name ([DuckDB](https://github.com/AlexanderNenninger/sverify/blob/main/engines/duckdb/facts/duckdb-struct-cast-by-name.json)), Polars by position with the same names in the same order ([Polars](https://github.com/AlexanderNenninger/sverify/blob/main/engines/polars/facts/polars-struct-cast-by-name-2.json)), and Spark by position ([Spark](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/facts/spark-struct-cast-by-position.json)).

To change a struct's field types, cast its fields and read them with `s.a`. Or build the struct in SQL, `{'a': CAST(s.a AS BIGINT), 'b': s.b}`. Pairing a cast by name is planned after 1.0 ([\#2503](https://github.com/AlexanderNenninger/sverify/issues/2503)). The design is ruling 269: pair by name when the frontend reads the plan, then write positional Substrait.


# Lambdas

`Expr.hof f l body` is a higher-order function of the list `l` (`functions_list.yaml`). The functions are `any_match`, `all_match`, [transform](../reference/transform.md#sverify.transform) and `filter`. `any_match` and `all_match` OR and AND the predicate's results in Kleene logic, and give `FALSE` and `TRUE` for `[]`. `filter` keeps the elements the predicate is `TRUE` for. Each function is `NULL` for a NULL list (`HoFn.apply`).

Lambdas have lexical scope ([lexical scope](../semantics/portable-semantics.md#nested-lists-and-structs)). The body is evaluated on `x :: row`. It reads its parameter as field 0 and the row's column `i` as field `i + 1`. A nested lambda reads its own parameter as 0 and the outer one as 1.

The functions that renumber a row's columns also renumber a body under one binder (`mapFields`, `shift`, `subst`, `dropCols`). The analyses read a body over the element in front of the row, that is, over the list's elements, without facts. Ibis's `contains(v)` still takes a constant `v`. Polars runs lambdas that read only their parameter, since `pl.element()` refers to nothing else, and refuses the others.

- Errors: the body runs on every element, so its issues on any element are the row's (`Expr.issues`, `Expr.mayIssues_sound`). [verify](../reference/verify.md#sverify.verify) reports `x -> x * 2` as possibly wrapping around, and Polars raises where it does.
- Contracts: `any_match` and `all_match` give a boolean or NULL. They give TRUE only where the body may be TRUE, and FALSE likewise. [transform](../reference/transform.md#sverify.transform) gives a list of the body's values over an element. `filter` gives a list of the elements, no longer than the list (`HoFn.abs`).
- Plans: a lambda is Substrait's `Lambda` with one parameter. Its body's references are `lambdaParameterReference`s and `rootReference`s, with `steps_out` for an outer lambda's parameter. The parser reads them into `x :: row` (`Parse.openBody`). The writer writes them back (`Write.closeRefs`).
- Kinds: `Expr.kindT` types a body under the element's kind in front of the row's (`Rel.kinds_sound`, `Kinds.lean`).


# Engines

Polars runs lists, [collect](../reference/sql.Dialect.md#sverify.sql.Dialect.collect) and `UNNEST`. It sorts each group's rows when the measure is ordered, and filters empty and NULL lists before `explode`.

DuckDB's SQL runs these:

- list columns and literals;
- list elements, as `l[i + 1]`, and `l[i]` for a negative offset;
- [cardinality](../reference/sql.Dialect.md#sverify.sql.Dialect.cardinality), as `len`;
- [collect](../reference/sql.Dialect.md#sverify.sql.Dialect.collect), as `list(x ORDER BY …) FILTER (WHERE …)` with the plan's filter, which skips NULLs. The ordinal breaks ties as the model's list order does.
- `UNNEST`, as a lateral `UNNEST(l) WITH ORDINALITY`. An order-dependent operation above it then sees each row's elements in order.

Spark's SQL runs list literals, list elements (`try_element_at`), [cardinality](../reference/sql.Dialect.md#sverify.sql.Dialect.cardinality), [collect](../reference/sql.Dialect.md#sverify.sql.Dialect.collect) (`collect_list`) and `UNNEST` (`posexplode`), as [its dialect](https://github.com/AlexanderNenninger/sverify/blob/main/engines/spark/src/sverify_spark/dialect.py) writes them. Snowflake refuses them, and the message points to the [open coverage issues](https://github.com/AlexanderNenninger/sverify/issues?q=is%3Aopen+label%3Acoverage).

Polars also runs struct fields, list elements, [cardinality](../reference/sql.Dialect.md#sverify.sql.Dialect.cardinality) and the higher-order functions. It runs a body on `pl.element()` in `list.eval`, and a body's errors are checked over every element. The SQL dialects refuse struct columns and struct fields. They refuse lambdas too, DuckDB's included.


# Types in plans

[Kind](../reference/sql.Kind.md#sverify.sql.Kind) (`Value.lean`) has `list (k : Kind)`, Substrait's `List` type. With it, the writer can type list literals, empty lists and NULLs. `struct (ks : List Kind)` is Substrait's `Struct` type, positional. Its `DecidableEq` is written by hand, as `Value`'s is.

A plan writes nested literals in three shapes:

- a list literal is `{"literal": {"list": {"values": […]}}}`;
- an empty list is `{"emptyList": {"type": …}}`;
- a struct literal is `{"literal": {"struct": {"fields": […]}}}`.

A table's `NamedStruct` names its struct columns' fields too, depth first. The plan's root keeps one name per output column, since sverify reads them as the columns. So the plan has no field names for a struct that the query builds from constants. Polars takes them from a table's struct that it meets, as in `t.s.fill_null(...)`, and refuses a result without any.


# Follow-ups

Struct field access, list elements and [cardinality](../reference/sql.Dialect.md#sverify.sql.Dialect.cardinality) are done. So are lambdas with `any_match`, `all_match`, [transform](../reference/transform.md#sverify.transform) and `filter` on Polars, and lambdas that read the row and outer parameters in the model. The open work, DuckDB's lambdas and list functions among it, is tracked in [issue \#1019](https://github.com/AlexanderNenninger/sverify/issues/1019). Maps and JSON are out of scope.

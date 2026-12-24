# The core and the profiles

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

Sverify proves things about an idealised machine, the core. Every real system sverify knows is that machine with its options narrowed, and such a narrowed machine is a profile. The portable semantics, each engine and Substrait each have one. [The portable semantics](../semantics/portable-semantics.md) states what each option does under the portable semantics. [Terminology](https://github.com/AlexanderNenninger/sverify/blob/v0.12.0/docs/core-semantics.md#terminology) states each term of the design in full.


# What the core is

The core runs no plan. It is a specification of every behaviour sverify admits. Every point where engines or Substrait differ is an option, and the core allows every value of every option at once. In the core, integer overflow may raise, wrap or saturate. `-0.0` and `0.0` may be one value or two, and a sum of doubles may add in any order.

The core is a Lean specification in `core/`, on the full value space ([Terminology](https://github.com/AlexanderNenninger/sverify/blob/v0.12.0/docs/core-semantics.md#terminology)). It holds no engine's shims, quirks or versions.


# What a profile chooses

A profile picks, for each option, the behaviours it allows, such as whether `-0.0` is a value of its own (`zero_sign`), how NaN compares (`nan_equality`, `nan_order`) or what a sum of doubles may return (`sum_order`). Every result a profile allows, the core allows, and a Lean theorem proves it ([the proofs](https://github.com/AlexanderNenninger/sverify/blob/v0.12.0/docs/proofs.md)), so a fact proved under the core holds under every profile.

Some options stay open in a profile too. The portable semantics fixes no order among tied rows (`tie_order`, `tie_pick`) and no order of a sum of doubles (`sum_order`). A result under the portable semantics is any one the open options allow. Sverify proves that a result is among the allowed ones, and a contract over a plan with open options holds for every one of them.


# Portable profile

The portable semantics is the profile plans are verified under by default. It belongs to no engine.

- It is strict where engines disagree, and raises in each of these cases ([the raise set](rejections.md) lists every case): integer overflow, division by zero, a domain error, a double operation that overflows to `±∞` or creates a NaN, an out-of-range cast or date. A proved plan's preconditions, stated or inferred, rule these out, so the plan never reaches them on any engine.
- Where it picks a value, it picks one every engine gives natively or with a cheap shim: one zero; one NaN, which equals itself and sorts above every number; NULLs last in both directions, where a sort key states no NULL order; and truncating integer division.

Because the portable semantics is strict, one proof carries to every engine. Sverify writes the plan for each engine with a shim wherever the engine's value differs from the portable profile's, and the shims are proved ([Verifying: the two paths](verifying.md)). For Polars and Spark, sverify proves that the plan as written computes the portable profile's result on data that meets the contract's preconditions. What the engine does on that data comes from its facts and tests.


# Engine profiles

Each engine has a profile of its own. The profile states what that engine computes, and is built from the engine's facts ([the ledgers](../ledgers/)). The engine profiles are siblings, and no engine profile refines another or the portable semantics.

| Profile | What it computes | Facts |
|----|----|----|
| DuckDB's | The portable profile's functions, except where DuckDB 2.0 was probed to differ on doubles and integers, under DuckDB's settings | [`engines/duckdb/facts/`](https://github.com/AlexanderNenninger/sverify/tree/v0.12.0/engines/duckdb/facts) |
| Polars's | The portable profile's functions, except integer `//` and `%`, which floor; `round` and `ceil`, which give `-0.0` for a negative value that rounds to zero; and a decimal cast to a smaller scale and a double cast to a decimal, which round half to even ([the profile's list](https://github.com/AlexanderNenninger/sverify/blob/v0.12.0/engines/polars/Sverify/Polars/Profile.lean)) | [`engines/polars/facts/`](https://github.com/AlexanderNenninger/sverify/tree/v0.12.0/engines/polars/facts) |
| Spark's | The portable profile's functions, except where Spark's facts differ: `∞ - ∞`, `0 · ∞` and `∞ / ∞` are NaN; `<<` and `>>` take the count modulo 64; the elementary functions give NaN or NULL outside their domains; `power(±1, ±∞)` is NaN; and a double cast to a decimal rounds half up ([the profile's list](https://github.com/AlexanderNenninger/sverify/blob/v0.12.0/engines/spark/Sverify/Spark/Profile.lean)) | [`engines/spark/facts/`](https://github.com/AlexanderNenninger/sverify/tree/v0.12.0/engines/spark/facts) |

Snowflake's profile comes with the `sverify-snowflake` package (the `snowflake` extra), which registers it with its settings, translation, dialect and runtime ([`sverify_snowflake`](https://github.com/AlexanderNenninger/sverify/blob/v0.12.0/engines/snowflake/src/sverify_snowflake/__init__.py)). With the package installed, `semantics="snowflake"` verifies under it.

`semantics="duckdb"`, `"polars"` or `"spark"` verifies a plan under that engine's profile. Under `"polars"` and `"spark"`, the report gives the verdict on that profile as `Report.meaning`, and runs take the portable route, `translated` ([routes](../examples/how-to-engines-and-sql.md#routes-classes-and-profiles)).

Under DuckDB's profile, sverify checks that an integer `SUM` fits 64 bits, where DuckDB sums to a HUGEINT ([\#350](https://github.com/AlexanderNenninger/sverify/issues/350)). The report lists "SUM overflow" among its assumptions, and a run whose sum leaves 64 bits raises.


# Substrait's profile

Substrait's profile states Substrait's semantics as its extension YAMLs give them. Where a YAML lists the values of an option, the profile takes the plan's choice among them, or any of them where the plan states none. It has IEEE's two zeros and signed NaNs, and the core's looseness wherever the YAMLs say nothing.

The profile is a sibling of the portable semantics. The portable semantics overrides Substrait in places ([Overrides](../semantics/portable-semantics.md#overrides)), so neither refines the other. A Lean theorem proves that Substrait's profile refines the core ([the proofs](https://github.com/AlexanderNenninger/sverify/blob/v0.12.0/docs/proofs.md)). `semantics="substrait"` verifies a plan under this profile. The [spec-gap ledger](../ledgers/spec-gaps.md) lists the options Substrait leaves open.


# Where engine behaviour lives

An engine's behaviour is stated once, in its profile and its facts. The translation from the portable profile to an engine lives in that engine's lowering, and a compensation lives in its shims. The core never mentions an engine, so adding one adds a profile and its facts and changes no proof about the core.

[The trusted base](trusted-base.md) lists what each result rests on. [Engine profiles](engine-profiles.md) has each engine's translation and shims.

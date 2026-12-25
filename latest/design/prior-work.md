# Prior work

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

Sverify builds on the projects it runs on, the ideas behind its design and the research it learned from. [Related tools](#related-tools) places sverify next to tools that do similar work. The survey reflects what we found in November 2026; corrections are welcome.


# What sverify builds on


## Platforms and formats

- [Substrait](https://substrait.io), the cross-language specification of relational plans that sverify gives a formal meaning to.
- Lean 4: L. de Moura, S. Ullrich, "The Lean 4 Theorem Prover and Programming Language", CADE-28, 2021. [lean-lang.org](https://lean-lang.org)
- Mathlib: The mathlib Community, "The Lean Mathematical Library", CPP 2020. Sverify's float error bounds (`float-bounds/`) are proved with it. [mathlib4](https://github.com/leanprover-community/mathlib4)
- DuckDB: M. Raasveldt, H. Mühleisen, "DuckDB: an Embeddable Analytical Database", SIGMOD 2019. [duckdb.org](https://duckdb.org)
- sqllogictest, by D. R. Hipp for SQLite, and DuckDB's suite of it, which sverify replays to characterize DuckDB. [sqlite.org/sqllogictest](https://sqlite.org/sqllogictest), [DuckDB's tests](https://github.com/duckdb/duckdb/tree/main/test)
- [SQLGlot](https://github.com/tobymao/sqlglot), which parses the DuckDB SQL that sverify lifts.
- [Ibis](https://ibis-project.org), the dataframe API sverify verifies.
- Apache Arrow and [Arrow Flight](https://arrow.apache.org/docs/format/Flight.html), the data sverify moves between engines. [arrow.apache.org](https://arrow.apache.org)
- Delta Lake: M. Armbrust et al., "Delta Lake: High-Performance ACID Table Storage over Cloud Object Stores", PVLDB 13(12), 2020, and [delta-rs](https://github.com/delta-io/delta-rs).
- [Apache Iceberg](https://iceberg.apache.org) and [pyiceberg](https://github.com/apache/iceberg-python).
- The engines sverify profiles: DuckDB; [Polars](https://pola.rs); Spark SQL (M. Armbrust et al., SIGMOD 2015); and Snowflake.
- Apache DataFusion (A. Lamb et al., SIGMOD 2024), whose Substrait producer wrote the `df_*.json` golden fixtures and whose bugs sverify recorded (`docs/upstream/bugs/DF-*.json`).


## Engine testing

Sverify's replay and its differential oracle check an engine against a reference, an idea they take from this work:

- P. Guagliardo, L. Libkin, "A Formal Semantics of SQL Queries, Its Validation, and Applications", PVLDB 11(1), 2017, which validates a formal semantics against real engines by random testing.
- M. Rigger, Z. Su: "Testing Database Engines via Pivoted Query Synthesis", OSDI 2020; "Detecting Optimization Bugs in Database Engines via Non-Optimizing Reference Engine Construction", ESEC/FSE 2020; "Finding Bugs in Database Systems via Query Partitioning", OOPSLA 2020. [SQLancer](https://github.com/sqlancer/sqlancer)
- S. Zhong, M. Rigger, SQLancer++, ASPLOS 2026. [arXiv 2503.21424](https://arxiv.org/abs/2503.21424)


## SQL semantics and query equivalence

Sverify found no formal semantics of Substrait; the closest work formalizes SQL or relational algebra, most of it in Coq.

- S. Chu, K. Weitz, A. Cheung, D. Suciu, "HoTTSQL: Proving Query Rewrites with Univalent SQL Semantics", PLDI 2017, and the Cosette prover: queries denoted as K-relations using univalence. [arXiv 1607.04822](https://arxiv.org/abs/1607.04822), [PLDI page](https://pldi17.sigplan.org/event/pldi-2017-papers-hottsql-proving-query-rewrites-with-univalent-sql-semantics), [Cosette](https://github.com/uwdb/Cosette)
- V. Benzaken, É. Contejean, "A Coq Mechanised Formal Semantics for Realistic SQL Queries", CPP 2019 (SQLCert): realistic SQL with nulls, aggregates and correlated subqueries, an extended bag algebra, and proofs of common optimizer rewrites. [HAL 01487062](https://hal.archives-ouvertes.fr/hal-01487062), [HAL 01955433](https://hal.archives-ouvertes.fr/hal-01955433)
- W. Ricciotti, J. Cheney, "A Formalization of SQL with Nulls", JAR 2022: three-valued logic, set and bag operations, lateral joins and nested subqueries. [arXiv 2003.11331](https://arxiv.org/abs/2003.11331), [PMC9637088](https://www.ncbi.nlm.nih.gov/pmc/articles/PMC9637088/)
- J. Auerbach, M. Hirzel, L. Mandel, A. Shinnar, J. Siméon, "Q\*cert: A Platform for Implementing and Verifying Query Compilers", SIGMOD 2017: a proved query compiler built around the nested relational algebra (NRA<sup>e</sup>), the closest analogue to a proved IR for queries. [querycert.github.io](https://querycert.github.io)
- Q. Zhou, J. Arulraj, S. Navathe, W. Harris, J. Wu, "SPES: A Symbolic Approach to Proving Query Equivalence Under Bag Semantics". [arXiv 2004.00481](https://arxiv.org/abs/2004.00481)
- H. Ding et al., "Proving Query Equivalence Using Linear Integer Arithmetic" (SQLSolver), SIGMOD 2024. [SQLSolver](https://github.com/SJTU-IPADS/SQLSolver)
- Y. He, P. Zhao, X. Wang, Y. Wang, "VeriEQL: Bounded Equivalence Verification for Complex SQL Queries with Integrity Constraints", OOPSLA 2024. [VeriEQL](https://github.com/michaelmior/VeriEQL)
- S. Wang, S. Pan, A. Cheung, "QED: A Powerful Query Equivalence Decider for SQL", PVLDB 17(11), 2024. [qed-solver](https://github.com/qed-solver)


## In Lean 4

- RelationalAlgebra (Rickerd): relational algebra ≡ first-order logic, built on Mathlib. [Reservoir](https://reservoir.lean-lang.org/@Rickerd1234/RelationalAlgebra)
- provenance (Senellart): semantics for ProvSQL with semiring provenance, a route to K-relation semantics in Lean. [Reservoir](https://reservoir.lean-lang.org/@PierreSenellart/provenance)
- Emergence AI's [Lean SQL equivalence write-up](https://www.emergence.ai/blog/formal-verification-of-sql-queries-in-lean-for-enhanced-accuracy), and the typed-queries chapter of [*Functional Programming in Lean*](https://lean-lang.org/functional_programming_in_lean/Programming-with-Dependent-Types/Worked-Example___-Typed-Queries/).


## Incremental view maintenance and streaming

- M. Budiu, T. Chajed, F. McSherry, L. Ryzhyk, V. Tannen, "DBSP: Automatic Incremental View Maintenance for Rich Query Languages", PVLDB 16(7), 2023, with its [proofs in Lean](https://github.com/tchajed/database-stream-processing-theory). Sverify's delta rules and Z-set view of changes follow it.
- F. McSherry, D. G. Murray, R. Isaacs, M. Isard, "Differential Dataflow", CIDR 2013.
- A. Gupta, I. S. Mumick, V. S. Subrahmanian, "Maintaining Views Incrementally", SIGMOD 1993.
- T. Akidau et al., "The Dataflow Model", PVLDB 8(12), 2015, and "Watermarks in Stream Processing Systems", PVLDB 14(12), 2021, for watermarks and lateness.


## Numerics

- N. J. Higham, *Accuracy and Stability of Numerical Algorithms*, 2nd ed., SIAM, 2002: the standard model of rounding and the summation bounds in `float-bounds/`.
- B. P. Welford, "Note on a Method for Calculating Corrected Sums of Squares and Products", Technometrics 4(3), 1962.
- T. F. Chan, G. H. Golub, R. J. LeVeque, "Algorithms for Computing the Sample Variance: Analysis and Recommendations", The American Statistician 37(3), 1983.
- E. Schubert, M. Gertz, "Numerically Stable Parallel Computation of (Co-)Variance", SSDBM 2018: the co-moment updates and merges the engines use.
- S. Boldo, G. Melquiond, "Flocq: A Unified Library for Proving Floating-Point Algorithms in Coq", ARITH 2011.
- For the planned approximate quantiles: M. Greenwald, S. Khanna, "Space-Efficient Online Computation of Quantile Summaries", SIGMOD 2001; T. Dunning, O. Ertl, "Computing Extremely Accurate Quantiles Using t-Digests", [arXiv 1902.04023](https://arxiv.org/abs/1902.04023).


## Program analysis

- P. Cousot, R. Cousot, "Abstract Interpretation: A Unified Lattice Model for Static Analysis of Programs by Construction or Approximation of Fixpoints", POPL 1977: the range analysis behind contracts.
- E. W. Dijkstra, "Guarded Commands, Nondeterminacy and Formal Derivation of Programs", CACM 18(8), 1975: weakest preconditions, behind the inferred bounds and suggestions.
- C. A. R. Hoare, "An Axiomatic Basis for Computer Programming", CACM 12(10), 1969: pre- and postconditions, behind [requires](../reference/ContractedTransform.md#sverify.ContractedTransform.requires) and `ensures`.


# The loose core's design

The design of the loose core ([core-semantics.md](https://github.com/AlexanderNenninger/sverify/blob/v0.12.1/docs/core-semantics.md)) follows five lines of work, and departs from each where SQL engines need it. Full references are at the end of this section.


## Loose specifications and profiles

In CASL, a specification denotes the class of all its models, kept as large as possible to leave room for implementations \[CASL, §3.1\], and a refinement is correct when every model of the refined specification is a model of the original \[MST04, §3\]. The core is such a loose specification, a profile adds constraints, and `Allowed_P ⊆ Allowed_core` is model-class inclusion. The models here are the results of one evaluator per input, so the inclusion is a check over finite choice tables (`decide`), with no general theorem proving.

WebAssembly's spec is the closest precedent for profiles of one language \[Wasm, Profiles\]. Its full profile holds every behaviour: a NaN result is any element of a set the spec defines (`nans_N`). Wasm's deterministic profile removes the rules that allow more than one, so that every NaN an operation creates is the positive canonical one, and every profile is a subset of the full one. The core is the full profile. The portable semantics fixes the values Wasm's deterministic profile fixes, NaNs among them, and leaves the order of ties open; sverify proves a plan's result determined where no order is left open ([D24](https://github.com/AlexanderNenninger/sverify/blob/v0.12.1/docs/decisions.md#d24-tie-order-is-open-and-determinism-is-proved)), up to the member of each class of doubles ([D48](https://github.com/AlexanderNenninger/sverify/blob/v0.12.1/docs/decisions.md#d48-a-result-is-determined-up-to-the-classes-its-observation-reads)). The portable semantics goes further on zeros: Wasm keeps `-0` and `+0` apart, and its `fmin(-0, +0)` is `-0`, while the portable semantics has one zero (#89). D4's NaN codes by sign follow Wasm's treatment of the sign as a choice; IEEE 754 does not interpret a NaN's sign and only recommends that payloads propagate \[IEEE754, 6.3, 6.2.3\].


## Refinement of programs

CompCert proves that every behaviour of the compiled program is one of the source's (backward simulation), for sources that cannot go wrong, and that correct passes compose \[Leroy09, Defs. 2-3, Thm. 2\]. `⊑` is the same inclusion, input by input, and composes for the same reason. LLVM's refinement allows a transformation to remove non-determinism and never to add it \[Alive2, §1\], which is how a profile narrows the core.

Sverify departs in what an error allows. In CompCert a source that goes wrong constrains the target not at all, and in LLVM undefined behaviour allows any result \[Leroy09, §2.1; Alive2, §5.1\]. In sverify an error means "may raise": where `P` may raise, a translated plan may raise or return a result `P` allows, and nothing else, and it may raise only where `P` may. This is Alive2's check that the target has undefined behaviour only where the source does \[Alive2, §5.3\], read for raises. Poison and `undef` \[Lee17, §2-4\] have no counterpart: the core's open choices are sets of defined values.


## Translation validation

Pnueli, Siegel and Singerman validate each run of a translator, so that the translator itself can change without a new proof \[PSS98\], and Necula validates every pass of GCC this way \[Necula00\]; Alive2 does it per function, with bounded unrolling. CompCert mixes both: an unverified translator followed by a verified validator is a verified translator \[Leroy09, Thm. 1\], and register allocation is checked this way \[Leroy09, §8.2.4\]. Sverify's lowering and lift searches are of this kind at the granularity of table entries: an unproved search proposes an entry; the entry carries its lemma, which the build checks, and `Lowering.lower_correct` composes the entries. Single plans are checked only for translations sverify does not own (D7).


## Institutions

An institution comorphism translates sentences forward and models back, so that a sentence holds of a translated model exactly when its translation holds \[GR02\], and comorphisms compose; within one logic, a refinement is a theory morphism \[GB92\]. A translation `T : P → Q` has this shape: plans go forward, `Q`'s results are read back as results of `P`, and a theorem about `Allowed_P(r)` holds of what `Q` returns for `T r`. Sverify uses only the preorder: every profile shares the core's values, so the map back is the identity, or `canon` where `Q` keeps two zeros. A translation into a profile with other values (DuckDB's `HUGEINT` sums) reads them back by a cast in the written plan.


## Formal semantics of SQL

Guagliardo and Libkin give SQL's queries one semantics, with bags and three-valued logic but without aggregation, `ORDER BY` or `LIMIT`, and test it on 100,000 random queries against PostgreSQL and Oracle, with a variant for each where they differ \[GL17, §4\]. Benzaken and Contejean mechanise SQL with grouping and aggregates in Coq, with functions and aggregates as fixed interpretations passed as parameters \[BC19, §3.2\]. HoTTSQL and its successor U-semiring model relations as K-relations and prove rewrites, leaving functions uninterpreted, without NULLs \[HoTTSQL, §7; UDP, §6.4\], and Ricciotti and Cheney mechanise SQL with NULLs over two- and three-valued logic \[RC22\].

Sverify follows them in bags, three-valued logic and NULLs equal in grouping, and in taking each function's meaning as a parameter (here, the profile). None of them gives an engine's choice a set of outcomes, and none models `ORDER BY` with ties, `LIMIT`, floating point, NaN or `-0.0`. Guagliardo and Libkin's engine variants are separate semantics; here they are profiles of one core, so translations between them can be stated. Their random differential testing against two engines is the closest precedent for sverify's engine facts.

Substrait's own function tests record one result per call, `<!ERROR>`, or `<!UNDEFINED>` for any result, and run an omitted option under each of its values ([Substrait's test format](https://github.com/substrait-io/substrait/blob/main/tests/README.md)). Sverify reads `<!UNDEFINED>` as the core's whole set and an omitted option as the option left open ([Substrait's test cases](https://github.com/AlexanderNenninger/sverify/blob/v0.12.1/docs/core-semantics.md#substraits-test-cases)).


## References

- \[Alive2\] N. P. Lopes, J. Lee, C.-K. Hur, Z. Liu, J. Regehr. Alive2: Bounded Translation Validation for LLVM. PLDI 2021. [doi:10.1145/3453483.3454030](https://doi.org/10.1145/3453483.3454030)
- \[BC19\] V. Benzaken, É. Contejean. A Coq Mechanised Formal Semantics for Realistic SQL Queries. CPP 2019. [doi:10.1145/3293880.3294107](https://doi.org/10.1145/3293880.3294107)
- \[CASL\] E. Astesiano, M. Bidoit, H. Kirchner, B. Krieg-Brückner, P. D. Mosses, D. Sannella, A. Tarlecki. CASL: The Common Algebraic Specification Language. TCS 286(2), 2002. [doi:10.1016/S0304-3975(01)00368-1](https://doi.org/10.1016/S0304-3975(01)00368-1)
- \[GB92\] J. A. Goguen, R. M. Burstall. Institutions: Abstract Model Theory for Specification and Programming. JACM 39(1), 1992. [doi:10.1145/147508.147524](https://doi.org/10.1145/147508.147524)
- \[GL17\] P. Guagliardo, L. Libkin. A Formal Semantics of SQL Queries, Its Validation, and Applications. PVLDB 11(1), 2017. [doi:10.14778/3136610.3136613](https://doi.org/10.14778/3136610.3136613)
- \[GR02\] J. Goguen, G. Roșu. Institution Morphisms. Formal Aspects of Computing 13, 2002. [doi:10.1007/s001650200013](https://doi.org/10.1007/s001650200013)
- \[HoTTSQL\] S. Chu, K. Weitz, A. Cheung, D. Suciu. HoTTSQL: Proving Query Rewrites with Univalent SQL Semantics. PLDI 2017. [doi:10.1145/3062341.3062348](https://doi.org/10.1145/3062341.3062348)
- \[IEEE754\] IEEE Standard for Floating-Point Arithmetic, IEEE 754-2019. [doi:10.1109/IEEESTD.2019.8766229](https://doi.org/10.1109/IEEESTD.2019.8766229). Clauses 6.3 and 6.2.3 as quoted in [C++ LWG issue 4101](https://cplusplus.github.io/LWG/issue4101) and on LLVM's forum; the standard itself was not read.
- \[Lee17\] J. Lee, Y. Kim, Y. Song, C.-K. Hur, S. Das, D. Majnemer, J. Regehr, N. P. Lopes. Taming Undefined Behavior in LLVM. PLDI 2017. [doi:10.1145/3062341.3062343](https://doi.org/10.1145/3062341.3062343)
- \[Leroy09\] X. Leroy. A Formally Verified Compiler Back-end. JAR 43(4), 2009. [doi:10.1007/s10817-009-9155-4](https://doi.org/10.1007/s10817-009-9155-4)
- \[MST04\] T. Mossakowski, D. Sannella, A. Tarlecki. A Simple Refinement Language for CASL. WADT 2004, LNCS 3423.
- \[Necula00\] G. C. Necula. Translation Validation for an Optimizing Compiler. PLDI 2000. [doi:10.1145/349299.349314](https://doi.org/10.1145/349299.349314)
- \[PSS98\] A. Pnueli, M. Siegel, E. Singerman. Translation Validation. TACAS 1998, LNCS 1384. [doi:10.1007/BFb0054170](https://doi.org/10.1007/BFb0054170)
- \[RC22\] W. Ricciotti, J. Cheney. A Formalization of SQL with Nulls. JAR 66, 2022. [doi:10.1007/s10817-022-09632-4](https://doi.org/10.1007/s10817-022-09632-4)
- \[UDP\] S. Chu, B. Murphy, J. Roesch, A. Cheung, D. Suciu. Axiomatic Foundations and Algorithms for Deciding Semantic Equivalences of SQL Queries. PVLDB 11(11), 2018. [vldb.org](https://www.vldb.org/pvldb/vol11/p1482-chu.pdf)
- \[Wasm\] WebAssembly Core Specification, 3.0: [NaN propagation](https://webassembly.github.io/spec/core/exec/numerics.html#nan-propagation) and [Profiles](https://webassembly.github.io/spec/core/appendix/profiles.html).


# Related tools

As far as we found, no other project combines a mechanized semantics of plans with proved contracts, translations to engines (DuckDB's lowering proved against a model of its functions, the Polars and Spark translations tested), incremental maintenance and float bounds, and none formalizes Substrait. Each neighbour covers one part:

| Tool | What it does | Relation to sverify |
|----|----|----|
| [QED](https://github.com/qed-solver), Cosette, SPES, SQLSolver, VeriEQL, Polygon | Decide or refute whether two queries are equivalent | Sverify checks one query against a contract; these tools fit its planned translation validation |
| Logos ([arXiv 2608.15709](https://arxiv.org/abs/2608.15709)) | Proofs of query equivalence in Rocq, with runtime errors and engine scalar semantics | Closest in spirit for semantics that include errors |
| SQLCert, Q\*cert | Mechanized SQL semantics, verified query compilers | Verified compilation, without contracts or today's engines |
| Grain-aware transformations (Karayannidis, [arXiv 2601.00995](https://arxiv.org/abs/2601.00995)) | Proves join and aggregation grain in Lean 4 | The nearest "prove the pipeline before data runs" work, for grain |
| [DBSP / Feldera](https://www.feldera.com) | Incremental view maintenance with a proved theory, in its own engine | Sverify proves per-plan deltas, retention and engine SQL |
| Materialize, Differential Dataflow | Incremental views at scale | Not proved |
| Great Expectations, Soda, Deequ | Check rules on data while or after it runs | Sverify proves before data runs and checks only what it can't prove |
| dbt model contracts, Gable | Check schemas and contracts statically | Schema level; sverify reasons about values |
| Ibis, Narwhals, SQLGlot | One API or SQL across engines | Best effort; sverify proves each engine's expression lowering against a model of its functions, and tests the SQL it writes |
| [substrait-validator](https://github.com/substrait-io/substrait-validator) | Checks that a plan is well formed | Sverify gives the plan its meaning |
| SQLancer, SQLancer++ | Find engine bugs with metamorphic oracles | Sverify's oracle compares engines with its proved portable semantics |
| "Bounded, Indeterminate, or a Bug" (Mandarapu, Kunkunuru, [arXiv 2609.00381](https://arxiv.org/abs/2609.00381)) | Tests SUM, AVG and VARIANCE across 8 engines against exact results and condition-number bounds | The closest neighbour to sverify's float bounds, which are machine-checked |

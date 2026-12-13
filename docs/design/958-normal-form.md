# #958 plan equivalence: a proved normal form for join regions

Design note for the theory advisor, accepted with corrections by ruling 429
(2026-12-12): the raise gate covers every expression of a changed region,
projections included; one verdict vocabulary (ruling 428's four codes); the
third move is not built; the exact lens is refused. After 1.0;
nothing in the 1.0 milestone waits on it, and it takes no 1.0 build or test
slot. Read against main at `d6cce8fdc` (2026-12-12). Nothing was built, run or
measured for this note. Where a claim is argued from the definitions and not
proved, it says so.

Read: #958 and its three comments (the maintainer's "value unclear" of
2026-11-21, U-2026-12-05-same-composes-with-lenses, ruling 390 Q8); #2245;
F125 (`fable-epic-proven-optimizations.md`); F428 and its census reading
(`fable-ruling-428-2245-optimizer-plugins.md`); `2245-optimizer-plugins-design.md`;
`2245-join-order-census.md`. Lean: `core/Sverify/Core/Rel.lean` (`Rel`,
`Rel.eval`, `Rel.Equiv`), `core/Sverify/Core/Allowed.lean` (`Rel.Allowed`,
`Rel.RefinesUpTo`, `RefinesBag`), `core/Sverify/Core/Profile.lean`
(`Rel.Raises`), `core/Sverify/Core/Rewrites.lean`,
`analysis/Sverify/Analysis/Semantic.lean` (`Same`, `Rel.refines_of_same`),
`analysis/Sverify/Analysis/AllowedAnalysis.lean` (`Rel.detPlan`).

## What this is for

F428 lands replay: an optimizer that writes a script of sverify's own moves
gets its plan confirmed. An existing optimizer (a cost-based planner, an
e-graph) returns a bare plan and no script, and F125 and F428 Q5 refuse a bare
plan until #958. This note is the first slice of #958 that lifts that
refusal, for the region where join order lives. It is also the core of
`sv.same` later, but `sv.same` as a public call is not in this slice: the
maintainer's comment of 2026-11-21 asks for a user need first, and the
plug-in is that need.

## The fragment and the normal form

### Fragment

A join region is a maximal subtree built from `read`, `values`, `cross`,
`join … .inner on`, `filter`, `project` and `emit`. Everything else in a plan
is outside the region.

A region's normal form:

```lean
structure Normal where
  scans : List Rel      -- the region's leaves, each a read, a values or an opaque subtree
  atoms : List Expr     -- conjuncts, over the columns of crossRows of the scans
  out   : List Expr     -- the output columns, over the same columns
```

Meaning: `n.toRel = project (filter (cross* scans) (and* atoms)) out` followed
by an `emit` of the projected columns, so `n.toRel` evaluates to
`(crossRows* scans).filter (all atoms true) |>.map (out.map eval)`.

### Normalisation

`Rel.normal : Rel → Option Normal`, bottom-up:

- `read t`, `values …`: one scan, no atoms, `out` the identity.
- `cross a b`: scans concatenated; `b`'s atoms and `out` shifted by `a`'s
  width.
- `join a b .inner on`: as `cross`, and `on` (rewritten through both sides'
  `out`) split at `and` into atoms.
- `filter r c`: `c` rewritten through `r`'s `out` (`Expr.subst`, with
  `Expr.eval_subst` at `core/Sverify/Core/Expr.lean:1113`) and split into atoms.
- `project r es`, `emit r m`: `out` extended or permuted by substitution.
- Anything else: an opaque scan. Its subtree is kept as it is, and compared
  for syntactic equality (`Rel` derives `BEq`). Normalising below an opaque
  operator is a later slice (open question 6).

### What it quotients by

- Join order: commutation and association of inner joins and crosses, with
  the column permutation. The scans are a list compared up to a permutation,
  and atoms and outputs refer to scan columns, not to positions in a tree.
- Filter placement: a conjunct anywhere in the region, in a `filter` or in a
  join's `on`, is one atom. This also covers F428's "third move" for TPC-H
  q02, q05, q09 and q20: a conjunct over three tables needs no move once the
  tree is flat.
- Projection pruning and `emit` placement: intermediate projections are
  substituted away, and only `out` is compared.
- Conjunct order and duplicates: atoms are compared as sets. A filter keeps a
  row exactly when every conjunct is true under 3VL, so neither order nor
  repetition changes `filter` (argued from `Rel.eval`'s `isTrue` filter;
  `filter_filter` in `Rewrites.lean` is the two-conjunct case).
- `x = y` and `y = x`: the one commutative atom in the first slice. Every
  further commutative function needs its symmetry lemma first.

No 3VL to 2VL translation is needed for this fragment. Only conjunctions are
split, and a conjunction is true exactly when every conjunct is true, so the
atoms keep their 3VL meaning. The Guagliardo–Libkin translation comes in
when `OR`, `NOT`, `NOT IN` or outer joins enter the fragment.

### Size

`scans` and `atoms` are linear in the region. `out` can grow under
substitution: a projected expression used `k` times is copied `k` times. The
normaliser refuses when the normal form exceeds a fixed multiple of the
region's size (proposed: 8×; open question 5). The census's largest region,
TPC-H q09 with 6 scans, is far below that (argued from its text, not
measured).

## Deciding equivalence

`Normal.iso : Normal → Normal → Option (List Nat)` returns a permutation `π`
of the scans with:

- `b.scans[π i] == a.scans[i]` (syntactic `Rel` equality);
- `a.atoms`, renamed through `π`'s column map, and `b.atoms` equal as sets
  (sorted and deduplicated by `Expr`'s `DecidableEq`);
- `a.out`, renamed, equal to `b.out` as lists.

The search only permutes scans of the same table or the same opaque subtree,
so its cost is the product of the factorials of the scans' multiplicities.
Each such product in the census is small: q21 reads `lineitem` three times,
so 3! = 6. A product over a fixed limit (proposed: 5,040, which is 7!) is
refused, never guessed. Bag equivalence of conjunctive queries is
isomorphism (Chaudhuri and Vardi, PODS 1993), so this check is complete for
plain conjunctive queries. Soundness doesn't depend on that.

## The statement

Three layers. The first is eval-level and exists as a name today.

1. `Rel.normal_sound : r.normal = some n → r.WF cat → (n.toRel.eval cat).Perm (r.eval cat) ∧ n.toRel.arity cat = r.arity cat`.
2. `Normal.iso_sound : a.iso b = some π → ∀ cat, (a.toRel.eval cat).Perm (b.toRel.eval cat)`.
   Together: `Rel.sameBag r s = true → r ≈ᵣ s` on well-formed plans.
   `Rel.Equiv` (`Rel.lean:183`) is the existing name for this, and its one
   user so far is `unionAll_comm`.
3. The refinement the plug-in needs. F125 says refinement is the statement, so
   the plug-in's theorem is `s.RefinesUpTo o {} cat r` under the caller's lens
   `o`. It follows in two ways:
   - Under any lens whose rows are a multiset, from `Rel.refines_of_perm`
     (the lemma `refines_of_same` already uses) with `s.detPlan`. That is the
     default lens. Coarser lenses follow by `Rel.RefinesUpTo_mono`, so the
     verdict is monotone in the lens, as U-2026-12-05 asks.
   - Possibly under the exact lens too. `Rel.Allowed` of `cross` and `join`
     is already any permutation of their rows (`Allowed.lean:226`), so a
     region at the root, with no `orderBy` above it, allows every order of its
     rows, and a bag-equal rewrite then refines exactly (`Rel.Refines`). This
     is argued from the definitions and not proved; the first slice claims
     only the multiset statement.

For `sv.same` later: "equal under `o`" is refinement under `o` in both
directions, and slice 1 gives both from the one `Perm`.

### Raises

`Same` and `Rel.Equiv` speak of `Rel.eval`, which is total and doesn't say
where a plan raises. Reordering changes which pairs each atom is evaluated on
(F428 Q2: association), so the rewritten plan can raise where the original
doesn't. The confirm step takes F428's gate: it accepts only where the issue
analysis that `check_run_plan_sound` uses finds no possible raise in the
atoms of either plan. Where it can't show that, the proposal is `refused`
with that reason. Ruling out raises with the analysis is a check the checker
already runs, not a new assumption.

### Above the region

A region under an operator still gives a whole-plan result, by congruence,
when that operator maps permuted inputs to permuted outputs:

- `filter`, `project`, `emit`: always (`List.Perm.filter`, `List.Perm.map`).
- `orderBy keys`: under a multiset lens always; under the exact lens only
  where the keys are proved total, which `Rel.seqTotal` already decides.
- `aggregate`, where every measure ignores input order on exact types:
  `count`, and `sum`, `min`, `max` over integers and decimals. Most of the
  census's 28 plans group over their joins, with decimal sums in TPC-H.
  `aggregate_perm_congr` is a new lemma. Its premise that group order is a
  permutation is argued from `aggregateEval`'s first-occurrence grouping and
  not checked. A double `sum` or `avg` is refused: the reference pins
  `sum_order` (F125, "float bounds come from `r`").
- `unionAll`: by congruence on each side.
- `distinct`, `fetch`, `window`, outer joins, `semi`, `unnest`: refused when
  the region below them changed. The representative, the cut or the frame
  depends on input order.

The checker walks from the root down to the regions, applies the congruence
at each step, and refuses at the first operator that has none.

## What it refuses

Every refusal is a verdict, `refused`, with its reason in words beside it:

- A region that differs between the two plans and sits under an operator
  without a permutation congruence (the list above).
- Plans whose opaque scans differ in any way, including below them.
- A possible raise in either plan's atoms (the gate).
- The exact lens (`rows="sequence"`) without proved-total sort keys above the
  region.
- A self-join permutation search over the limit, or a normal form over the
  size limit.
- `OR`, `NOT`, `IN` and outer joins inside a region: not normalised in slice 1,
  so they make the region end there.
- A plan that isn't well-formed, or whose arity differs.

## The counterexample side

`counterexample.search` gets a pair mode (#958 step 4): small tables, with
NULLs, duplicates and boundary values forced in, each candidate evaluated by
the checker's `Rel.eval` on both plans under the same lens.

- A hit is `refuted`, `proved_by: "Rel.eval"`, with the rows that differ. This
  refutation is final and doesn't depend on trusting the search.
- No hit is `unconfirmed`, with the `k` the search reached. It is never run,
  written, or called confirmed or proved (F125, F428 Q4).
- It runs only after the normal form didn't confirm, as the reason a refused
  or unconfirmed proposal shows the proposer.

## The first slice

1. `analysis/Sverify/Analysis/Normal.lean` (new): `Normal`, `Rel.normal`,
   `Normal.iso`, `normal_sound`, `iso_sound`, `Rel.sameBag_equiv`. The proofs
   are new lemmas on `crossRows`: associativity up to a column re-indexing, and
   `Perm` congruence in both arguments. With them come the existing
   `join_inner_eq_filter_cross`, `filter_filter` and `Expr.eval_subst`. No
   core change, no new axiom, no `native_decide`. Estimate: 600 to 900 lines.
2. The confirm path for a bare plan: F428's `--confirm` with kind `rewrite`
   takes a plan without a script, normalises both plans, applies the
   congruences above the region and the raise gate, and answers
   `{verdict, proved_by: "normal-form", reason, plan}`, with the accepted plan
   or the original. It reuses F428's `Kind`, `Verdict`, `--confirm` and
   `Proposal` (session local_0b1f7c14); its names are settled through the
   coordinator.
3. Tests on the census's 28 plans with three or more inputs:
   - Each plan's join tree is permuted at random, and the conjuncts moved
     between `on` and `filter`. Each case should be `confirmed`, including
     q02, q05, q09 and q20.
   - Mutants (an atom dropped, two columns of one table swapped, a self-join
     side swapped) should each be `refuted` by the pair search, or `refused`.
   - A property test: `sameBag r s = true` implies `Perm` of `Rel.eval` on
     random catalogs.

Not in slice 1: `sv.same` (needs a user need, #958's first comment); keys and
bag-set semantics (#958 step 3); OR, NOT and outer joins (the 2VL
translation); the Cohen–Nutt–Sagiv rule for comparing two aggregates (slice 1
only carries a region through an aggregate unchanged); windows (#958 step 5).

Cost: one Lean module, and the checker's other requests don't change. The
normalisation is linear apart from the bounded self-join search. Wiring a
confirmed plan into `Report.run` waits, like F428's O3, for 1.0's work in
`report.py` and `RunPlan.lean` (#3853, #3812).

## Open questions for the theory advisor

1. Statement. Is "`Rel.Equiv` on the region, the raise gate, then
   `RefinesBag` through `refines_of_perm` and `detPlan`" the right shape for
   slice 1? Or should the theorems state refinement directly now, which is
   ruling 390 Q8, so that open plans below the region are covered without a
   second theorem? I propose the first, with direct refinement when the
   opaque-scan recursion (question 6) needs it.
2. Bare plans. Does a confirmed join-region normal form satisfy F125 and F428
   Q5's "refuse a bare plan until #958", for plans whose changes stay in join
   regions, while everything else stays refused?
3. Vocabulary. F428 gives proposals `confirmed`, `refuted`, `unconfirmed` and
   `refused`. #958 names `sv.same`'s verdicts `Equal`, `Different(db)`,
   `EqualUpTo(k)` and `Unknown`. I propose one set: F428's codes for both,
   with `sv.same` reporting `confirmed` as "equal under lens o".
4. Raises. Is refusing whenever the gate can't rule out a raise in the atoms
   right? The alternative is to prove that the rewritten plan raises only
   where the original does, which in general isn't true (F428 Q2).
5. Limits. Are a 5,040 self-join permutation bound and an 8× normal-form
   size bound acceptable as refusal limits (F428 O4)? Or should they be the
   checker's options?
6. Opaque subtrees. Slice 1 compares them syntactically. Should slice 2
   normalise below an opaque operator that has a permutation congruence
   (a join region inside an aggregate's input that is itself joined)? Or
   wait for a measured case?
7. F428's third move. The normal form makes a "move a conjunct" script step
   unnecessary for bare plans. Should the script move still be built for
   script-writing proposers, or does `proved_by: "normal-form"` cover them?
8. D-number. I read this as needing none: no reference change, no new option,
   only `Rel.Equiv`, which exists. Do you agree?

## Not verified

- That `aggregateEval` over a permuted input gives a permutation of its
  output for exact-type measures. This is argued from its first-occurrence
  grouping, and `aggregate_perm_congr` is the lemma to prove.
- That an SPJ region at the root allows every order of its rows under
  `Rel.Allowed`, which would give exact `Refines`. Argued from
  `Allowed.lean:226`.
- The census figures (28 plans; q21's three `lineitem` scans; q09's six
  scans) are read from the query texts; I didn't normalise any plan.
- That the issue analysis's raise gate is precise enough to accept the
  census's atoms, which are equalities on keys. I didn't run it.

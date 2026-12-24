import Lean
import Sverify.Frontend.Parse
import Sverify.Frontend.SubstraitJson
import Sverify.Engines.LiftProof
import Sverify.Engines.LiftHint

/-!
# The lift generator, for any SQL surface (#866)

A SQL surface's functions lift to Substrait expressions over their arguments:
for each, a template the parser (`Parse.parseExpr`) reads, with the proof that
it means what the surface's function means under a semantics. This module is
the search and the proofs' shape, for any surface (`LiftSurface`); an engine's
module gives its functions, their meaning, the simp sets its proofs need and
the text its generated modules print (`LiftGen.Spec`). DuckDB's is
`engines/duckdb/Sverify/DuckDB/LiftSearch.lean`, which documents the search.

The search runs the lowering search (`engines/Sverify/Engines/LoweringSearch.lean`)
backwards. For each function it builds templates around a core (a Substrait
call on the arguments, a cast, or a constant of the result's type), under a
chain of up to four guards built greedily on sample rows; an aggregate lifts
to measures and an expression that finishes them. Each candidate is read by
the parser, evaluated on the samples under the reference, and compared with
the surface's meaning; the first that agrees on all of them is proved for
every argument of the function's types.

Trusted: that the parser's output for an entry's JSON is the template the
proof is about. The parser is `partial`, so the kernel cannot run it; the
generator runs it (compiled, as `substrait-check` does) and records the
result, and each generated table's `Guards` module checks it again with a
`#guard` per entry.

An entry and its proof tactic are in `engines/Sverify/Engines/LiftProof.lean`,
which the generated entries import: this module, with the parser, is the
search's and the `Guards` modules' (#3392).
-/

namespace Substrait

namespace LiftSurface

variable {Fn Ty Agg Sem : Type} (L : LiftSurface Fn Ty Agg Sem)

variable [Boxes.Ambient]

open Lean (Json toJson)
open SubstraitJson

/-! ## Candidates -/

variable [BEq Ty]

/-- What a guard may give: the result type's constants (`NULL`; NaN and `±∞`
for a double; `-1`, `0`, `1` for an integer) and the arguments of the result's
type. -/
def values (f : Fn) : List Json :=
  let t := L.substrait (L.result f)
  let consts := if L.isDouble (L.result f) then [nullJ t, litJ t "nan", litJ t "inf", litJ t "-inf"]
    else [nullJ t, litJ t (toJson (0 : Int)), litJ t (toJson (-1 : Int)), litJ t (toJson (1 : Int))]
  consts ++ ((L.args f).zipIdx.filter (·.1 == L.result f)).map (fieldJ ·.2)

/-- The cores a template is built around: calls of the right arity on the
arguments, as they are or cast to the result's type, with every option
assignment the parser accepts; for one argument of another type, the cast
to the result's; and the result type's constants. -/
def cores (f : Fn) : List (String × Json × List (String × String)) :=
  let n := (L.args f).length
  let res := L.result f
  let out := L.substrait res
  -- Substrait's `modulus` has no `fp64` signature: the remainder of doubles is
  -- sverify's own `sverify_fmod` (#256).
  let names := if n == 1 then FMath.all.map (·.name)
    else binaryNames.filter fun m => !(m == "modulus" && L.isDouble res)
  let asIs := (List.range n).map fieldJ
  let cast := ((L.args f).zip asIs).map fun (t, a) => if t == res then a else castJ out a
  -- Substrait's signatures for these functions take and give one type: an
  -- `i64` divide gives an `i64`, so a `fp64` result needs `fp64` arguments.
  let argss := [(asIs, L.args f), (cast, (L.args f).map fun _ => res)].filter
    (fun (_, ts) => ts.all (· == res)) |>.eraseDups
  let callsOf := names.flatMap fun name => argss.flatMap fun (args, ts) =>
    let full := s!"{name}:{"_".intercalate (ts.map L.substrait)}"
    (optionChoices name (L.isDouble res)).filterMap fun opts =>
      (callJ? full args opts out).map fun j => (name, j, opts)
  let casts := if n == 1 && L.args f != [res] then [("cast", castJ out (fieldJ 0), [])] else []
  let consts := ((L.values f).filter fun j => (j.getObjVal? "selection").toOption.isNone).map
    fun j => ("constant", j, [])
  casts ++ callsOf ++ consts

/-- Tests of the arguments a guard is built from: `IS [NOT] NULL` and
comparisons with `0`; for a double also with `±1`, `isnan`, infinite, and
"a finite fraction" (`floor(x) <> x`). A double's comparison also comes
guarded, `NOT isnan(x) AND …` and `NOT isnan(x) AND NOT infinite AND …`: a
proof cannot see what a native function gives for NaN or `±∞`, and Kleene
`AND` with a false first operand is false whatever follows. Each atom also
comes negated, but for the guarded comparisons. -/
def atomsOf (f : Fn) (i : Nat) : List Json :=
  match (L.args f)[i]? with
  | none => []
  | some t =>
  let x := fieldJ i
  let ty := L.substrait t
  let num (k : Int) := if L.isDouble t then litJ ty (Json.num k) else litJ ty (toJson k)
  let cmp (k : Int) := [callJ "equal:any_any" [x, num k], callJ "lt:any_any" [x, num k],
    callJ "lt:any_any" [num k, x]]
  let base := [callJ "is_null:any" [x], callJ "is_not_null:any" [x]] ++ cmp 0
  if L.isDouble t then
    let isNan := callJ "is_nan:fp64" [x]
    let isInf := callJ "or:bool" [callJ "equal:any_any" [x, litJ ty "inf"],
      callJ "equal:any_any" [x, litJ ty "-inf"]]
    let notNan := callJ "not:bool" [isNan]
    let notInf := callJ "not:bool" [isInf]
    let cmps := cmp 0 ++ cmp 1 ++ cmp (-1)
    let frac := callJ "and:bool" [notNan, notInf,
      callJ "not:bool" [callJ "equal:any_any" [callJ? "floor:fp64" [x] [] "fp64" |>.getD .null, x]]]
    let simple := base ++ cmp 1 ++ cmp (-1) ++ [isNan, isInf, frac]
    simple ++ simple.map (fun a => callJ "not:bool" [a]) ++
      cmps.map (fun c => callJ "and:bool" [notNan, c]) ++
      cmps.map (fun c => callJ "and:bool" [notNan, notInf, c])
  else base ++ base.map fun a => callJ "not:bool" [a]

/-- The guards: each argument's atoms, and pairs of atoms joined by `AND`, of
different arguments (`x < 0 AND y is a finite fraction`), or of the one
argument of a unary function. -/
def guards (f : Fn) : List Json :=
  let byArg := (List.range (L.args f).length).map (L.atomsOf f)
  let pairs := match byArg with
    | [as] => as.zipIdx.flatMap fun (a, i) => (as.drop (i + 1)).map fun b => callJ "and:bool" [a, b]
    | _ => byArg.zipIdx.flatMap fun (as, i) => (byArg.drop (i + 1)).flatMap fun bs =>
        as.flatMap fun a => bs.map fun b => callJ "and:bool" [a, b]
  byArg.flatten ++ pairs

/-! ## Samples -/

def sampleRows : List Ty → List Row
  | [] => [[]]
  | t :: ts => (L.samples t).flatMap fun v => (sampleRows ts).map (v :: ·)

/-! ## The search -/

/-- Read a candidate as the parser does. -/
def parse (f : Fn) (j : Json) : Option Expr :=
  let cols := (L.args f).map fun t => if L.isDouble t then Kind.float else .int
  (Parse.parseExpr fns cols ((L.args f).map fun _ => 64) j).toOption

/-- The rows (by index) where a predicate holds, as a bit mask. -/
def mask (bs : List Bool) : Nat :=
  bs.zipIdx.foldl (fun m (b, i) => if b then m ||| (1 <<< i) else m) 0

def popcount (m : Nat) : Nat := (Nat.toDigits 2 m).count '1'

/-- The candidates, in order, that agree with the function on the samples: a
core, under a chain of up to four guards. Guards and what they give are read
once, and a chain is built greedily on masks of the sample rows: a guard may
fire only on rows no earlier guard caught and where what it gives is right,
and the chain must catch every row the core gets wrong. A guard that fixes no
row may go first to shield a later one (`x IS NaN` before `0 < x`). -/
def survivors (s : Sem) (f : Fn) : List (Json × Expr × String) := Id.run do
  let rows := L.sampleRows (L.args f)
  let want := rows.map (L.eval s f)
  let good (e : Expr) : Nat :=
    mask ((rows.zip want).map fun (r, w) => LoweringSearch.Outcome.agreeB (e.evalP Profile.reference r) w)
  let all := (1 <<< rows.length) - 1
  -- A core that is right alone needs no guards: most functions, and every
  -- one under the reference's semantics. Guards are read only otherwise.
  let direct := (L.cores f).filterMap fun (name, j, opts) => (L.parse f j).bind fun e =>
    if good e == all then some (j, e, s!"{name} {opts}") else none
  if !direct.isEmpty then return direct.take 12
  let gs := (L.guards f).filterMap fun j => (L.parse f j).map fun e =>
    (j, e, mask (rows.map fun r => match e.evalP Profile.reference r with
      | .ok v => v.isTrue | .error _ => false))
  let vs := (L.values f).filterMap fun j => (L.parse f j).map fun e => (j, e, good e)
  let base := gs.flatMap fun (gj, ge, gm) => vs.map fun (vj, ve, vm) => (gj, ge, gm, vj, ve, vm)
  -- Right wherever it fires among the rows `rem`.
  let ok (rem gm vm : Nat) := gm &&& rem &&& (all ^^^ vm) == 0
  let mut found := #[]
  for (name, j, opts) in L.cores f do
    let some e := L.parse f j | continue
    let label := s!"{name} {opts}"
    let mut rem := all
    let ge0 := good e
    let mut bad := all ^^^ ge0
    -- A guard may also give the core itself: a shield that keeps rows the
    -- core gets right from a later guard (`x is infinite` before `x < 0`).
    let shields := gs.map fun (gj, ge, gm) => (gj, ge, gm, j, e, ge0)
    let pairs := base
    let mut chain : Array (Json × Expr × Json × Expr) := #[]
    for _ in [0:6] do
      if bad == 0 then break
      -- The guard that fixes most of the rows still wrong.
      let fixes := pairs.filter fun (_, _, gm, _, _, vm) => ok rem gm vm && gm &&& bad != 0
      let best := fixes.foldl (fun acc p => match acc with
        | none => some p
        | some q =>
          -- Most rows fixed; then fewest rows caught, the narrower test.
          let (fp, fq) := (popcount (p.2.2.1 &&& bad), popcount (q.2.2.1 &&& bad))
          if fp > fq || (fp == fq && popcount (p.2.2.1 &&& rem) < popcount (q.2.2.1 &&& rem)) then some p
          else acc) none
      match best with
      | some (gj, ge, gm, vj, ve, _) =>
        chain := chain.push (gj, ge, vj, ve); rem := rem &&& (all ^^^ gm); bad := bad &&& (all ^^^ gm)
      | none =>
        -- A shield: right where it fires, and once its rows are caught, some
        -- guard fixes rows.
        let shield := shields.find? fun (_, _, gm, _, _, vm) =>
          ok rem gm vm && gm &&& rem != 0 &&
            pairs.any fun (_, _, gm2, _, _, vm2) =>
              ok (rem &&& (all ^^^ gm)) gm2 vm2 && gm2 &&& bad &&& (all ^^^ gm) != 0
        match shield with
        | some (gj, ge, gm, vj, ve, _) =>
          chain := chain.push (gj, ge, vj, ve); rem := rem &&& (all ^^^ gm); bad := bad &&& (all ^^^ gm)
        | none => break
    if bad == 0 then
      -- Drop the guards the chain does not need: one that, left out, leaves
      -- every sample row right (each row takes the first guard that fires).
      let masks : Array (Nat × Nat) := chain.map fun (_, ge, _, ve) =>
        let gm := mask (rows.map fun r => match ge.evalP Profile.reference r with
          | .ok v => v.isTrue | .error _ => false)
        let vm := good ve
        (gm, if ve == e then ge0 else vm)
      let right (keep : List Nat) : Bool := Id.run do
        let mut caught := 0
        for i in keep do
          let (gm, vm) := masks[i]!
          if gm &&& (all ^^^ caught) &&& (all ^^^ vm) != 0 then return false
          caught := caught ||| gm
        return (all ^^^ caught) &&& (all ^^^ ge0) == 0
      let mut keep := List.range chain.size
      for i in List.range chain.size do
        let fewer := keep.erase i
        if right fewer then keep := fewer
      chain := keep.toArray.map (chain[·]!)
      let tj := chain.foldr (fun (gj, _, vj, _) acc => ifJ gj vj acc) j
      let te := chain.foldr (fun (_, ge, _, ve) acc => Expr.ifThen ge ve acc) e
      -- Fewer guards first: a long chain may fit the samples by accident. On a
      -- tie a constant core, which states the function by cases, before a
      -- call the guards hide.
      found := found.push (2 * chain.size + (if name == "constant" then 0 else 1), tj, te, label)
  return ((found.toList.zipIdx.mergeSort fun (a, i) (b, j) => a.1 < b.1 || (a.1 == b.1 && i ≤ j)).map
    (·.1.2)).take 12

/-! ## Aggregates -/

/-- The candidates for an aggregate: one measure (`avg` or `sum`, of the
argument as it is or cast to the result's type, with the result's or the
argument's type), or the exact `sum` and the `count`, finished by dividing
the one by the other as doubles (with each `on_division_by_zero`). Each is
the measures' JSON, the finishing expression's, and what kinds the measures
give. -/
def aggCandidates (g : Agg) : List (List Json × Json × List Kind) :=
  let t := L.substrait (L.aggArg g)
  let r := L.substrait (L.aggResult g)
  let x := fieldJ 0
  let kindOf (ty : String) := if ty == "fp64" then Kind.float else .int
  let single := ["avg", "sum"].flatMap fun name => [(x, t), (castJ r x, r)].flatMap fun (a, ta) =>
    [r, t].filterMap fun out => (measureJ? s!"{name}:{ta}" a out).map fun m => ([m], fieldJ 0, [kindOf out])
  let pair := match measureJ? s!"sum:{t}" x t, measureJ? "count:any" x "i64" with
    | some sm, some cm => (optionChoices "divide" true).filterMap fun opts =>
      (callJ? "divide:fp64_fp64" [castJ "fp64" (fieldJ 0), castJ "fp64" (fieldJ 1)] opts r).map
        fun fin => ([sm, cm], fin, [kindOf t, .int])
    | _, _ => []
  -- `SUM` and `AVG` of doubles with no domain error (#341): the guarded measure never makes a NaN,
  -- and the extremes say which non-finite value the group holds (DuckDB's `SumGuard`).
  let guarded := if t == "fp64" then
      ["sum", "avg"].filterMap fun name =>
        let inf := litJ "fp64" "inf"
        let isNan (a : Json) := callJ "equal:any_any" [a, litJ "fp64" "nan"]
        let guardArg := ifJ (callJ "lt:any_any" [x, inf]) x (nullJ "fp64")
        match measureJ? s!"{name}:fp64" guardArg "fp64", measureJ? "max:fp64" x "fp64",
            measureJ? "min:fp64" x "fp64" with
        | some sm, some hi, some lo =>
          let bothInf := callJ "and:bool" [callJ "equal:any_any" [fieldJ 1, inf],
            callJ "equal:any_any" [fieldJ 2, litJ "fp64" "-inf"]]
          let fin := ifJ (isNan (fieldJ 1)) (litJ "fp64" "nan")
            (ifJ bothInf (litJ "fp64" "nan")
              (ifJ (callJ "equal:any_any" [fieldJ 1, inf]) inf (fieldJ 0)))
          some ([sm, hi, lo], fin, [Kind.float, .float, .float])
        | _, _, _ => none
    else []
  single ++ pair ++ guarded

def aggSampleGroups (t : Ty) : List (List Value) :=
  let vs := L.samples t
  -- A number of the type: a double's code for `DOUBLE` (#923).
  let n (i : Int) : Value := if L.isDouble t then .float (FloatCode.ofInt i) else .int i
  -- Large integers whose sum rounds as doubles: `2⁵³ + 1 + 1`.
  let nonFinite : List (List Value) := if L.isDouble t then
      [[.float FloatCode.posInf, .float FloatCode.negInf], [.float FloatCode.posInf, n 1],
       [.float FloatCode.negInf, n 1], [.float FloatCode.nan, n 1],
       [.float FloatCode.nan, .float FloatCode.posInf], [.float FloatCode.posInf, .float FloatCode.posInf],
       [.float FloatCode.negInf, .float FloatCode.negInf, .null],
       [.float (FloatCode.ofFloat 1e308), .float (FloatCode.ofFloat 1e308)]]
    else []
  [[], [.null], [n 1], [n 1, n 2], [n (-5), n 3, .null], [n (2 ^ 53), n 1, n 1],
   [n (2 ^ 62), n (-(2 ^ 62)), n 3]] ++ nonFinite ++ vs.map ([·])

/-- Read an aggregate candidate as the parser does. -/
def parseAgg (g : Agg) (ms : List Json) (fin : Json) (kinds : List Kind) :
    Option (List Measure × Expr) := do
  let cols := [if L.isDouble (L.aggArg g) then Kind.float else .int]
  let measures ← ms.mapM fun mj => ((Parse.parseMeasure fns cols [64] mj).toOption.map (·.1))
  let finish ← (Parse.parseExpr fns kinds (kinds.map fun _ => 64) fin).toOption
  return (measures, finish)

end LiftSurface

namespace LiftGen

open Lean Meta Elab Command Term
open LoweringSearch (prove simpArgs)
open SubstraitJson

unsafe def evalHintsImpl (n : Name) : TermElabM (List LiftHint) := do
  Meta.evalExpr (List LiftHint) (← mkAppM ``List #[Lean.mkConst ``LiftHint]) (Lean.mkConst n)
/-- The hints of a cache, the constant `n : List LiftHint`. -/
@[implemented_by evalHintsImpl] opaque evalHints (n : Name) : TermElabM (List LiftHint)

/-- The rows `generate` reads: semantics, construct, template and source. -/
def hintRows (hints : List LiftHint) : List (String × String × String × String) :=
  hints.map fun h => (h.semantics, h.construct, h.template, h.source)

/-! ## Turning a template into a Lean term

Special double codes become their constants (`FloatCode.nan`, …), so the
proofs reason about them rather than about their digits. -/

def valueTerm : Value → MetaM Lean.Expr
  | .null => pure (Lean.mkConst ``Value.null)
  | .bool b => pure (mkApp (Lean.mkConst ``Value.bool) (toExpr b))
  | .str s => pure (mkApp (Lean.mkConst ``Value.str) (toExpr s))
  | .int i => pure (mkApp (Lean.mkConst ``Value.int) (toExpr i))
  | .float i =>
    let c := if i == FloatCode.nan then Lean.mkConst ``FloatCode.nan
      else if i == FloatCode.posInf then Lean.mkConst ``FloatCode.posInf
      else if i == FloatCode.negInf then Lean.mkConst ``FloatCode.negInf
      else if i == FloatCode.one then Lean.mkConst ``FloatCode.one
      else if i == FloatCode.negOne then Lean.mkConst ``FloatCode.negOne
      else toExpr i
    pure (mkApp (Lean.mkConst ``Value.float) c)
  | .date i => pure (mkApp (Lean.mkConst ``Value.date) (toExpr i))
  | .ts i => pure (mkApp (Lean.mkConst ``Value.ts) (toExpr i))
  | .tod i => pure (mkApp (Lean.mkConst ``Value.tod) (toExpr i))
  | .dec s i => pure (mkApp2 (Lean.mkConst ``Value.dec) (toExpr s) (toExpr i))
  | .list _ | .struct _ => throwError "list literals in a lift template are not supported"

-- One type a line: a list derives only its first.
deriving instance Lean.ToExpr for FMath
deriving instance Lean.ToExpr for BitOp
deriving instance Lean.ToExpr for ListOp
deriving instance Lean.ToExpr for Time.DatePart
deriving instance Lean.ToExpr for Time.TimeUnit
deriving instance Lean.ToExpr for OverflowMode
deriving instance Lean.ToExpr for NumKind
deriving instance Lean.ToExpr for IntWidth
deriving instance Lean.ToExpr for UnFn
deriving instance Lean.ToExpr for BinFn
deriving instance Lean.ToExpr for HoFn
deriving instance Lean.ToExpr for AggFn

partial def exprTerm : Substrait.Expr → MetaM Lean.Expr
  | .lit v => return mkApp (Lean.mkConst ``Substrait.Expr.lit) (← valueTerm v)
  | .field i => return mkApp (Lean.mkConst ``Substrait.Expr.field) (toExpr i)
  | .un f a => return mkApp2 (Lean.mkConst ``Substrait.Expr.un) (toExpr f) (← exprTerm a)
  | .bin f a b => return mkApp3 (Lean.mkConst ``Substrait.Expr.bin) (toExpr f) (← exprTerm a) (← exprTerm b)
  | .ifThen c t e =>
    return mkApp3 (Lean.mkConst ``Substrait.Expr.ifThen) (← exprTerm c) (← exprTerm t) (← exprTerm e)
  | .hof f l b => return mkApp3 (Lean.mkConst ``Substrait.Expr.hof) (toExpr f) (← exprTerm l) (← exprTerm b)

def measureTerm (m : Measure) : MetaM Lean.Expr := do
  unless m.filter.isNone && m.sort.isEmpty do throwError "only plain measures are lifted"
  return mkAppN (Lean.mkConst ``Measure.mk) #[toExpr m.fn, ← exprTerm m.arg, toExpr m.distinct,
    mkApp (Lean.mkConst ``Option.none [Level.zero]) (Lean.mkConst ``Substrait.Expr),
    ← mkListLit (Lean.mkConst ``SortKey) []]

/-! ## A surface's generator -/

/-- What the generator needs of a surface beyond its meaning: the names its
statements are built from, its tactics, and the text its generated modules
print. -/
structure Spec (Fn Ty Agg Sem : Type) where
  surface : LiftSurface Fn Ty Agg Sem
  /-- The surface as a term (`duckSurface`). -/
  surfaceE : Lean.Expr
  /-- The function, aggregate and semantics types (`DuckFn`, `DuckAgg`, `Semantics`). -/
  fnType : Name
  aggType : Name
  semType : Name
  /-- The surface's names for its meaning (`DuckFn.args`, `DuckFn.eval`, `DuckType.Has`,
  `DuckAgg.arg`, `DuckAgg.eval`, `DuckFn.refused`) and its native semantics (`Semantics.duckdb`). -/
  argsName : Name
  evalName : Name
  hasName : Name
  aggArgName : Name
  aggEvalName : Name
  refusedName : Name
  nativeName : Name
  /-- The types and constructors the generated declarations are stated with (`LiftEntry`,
  `AggEntry`, `Lift`, `LiftEntry.of₁`, `LiftEntry.of₂`), and the parser the `#guard`s call. -/
  entryName : Name
  aggEntryName : Name
  tableName : Name
  of₁ : Name
  of₂ : Name
  parseName : Name
  /-- Definitions whose equation lemmas the proofs need, made once up front. -/
  eqns : List Name
  /-- Lean's evaluation of the surface's terms while it elaborates. -/
  evalFn : Lean.Expr → TermElabM Fn
  evalAgg : Lean.Expr → TermElabM Agg
  evalSem : Lean.Expr → TermElabM Sem
  tyE : Ty → Lean.Expr
  aggE : Agg → Lean.Expr
  /-- Why the surface reads a function under a semantics no further, the band D52 marks an
  aggregate with, the semantics' name, whether it is the native one, and the SQL names. -/
  refused : Sem → Fn → Option String
  mark : Sem → Agg → Option Nat
  semName : Sem → String
  native : Sem → Bool
  fnSql : Fn → String
  aggSql : Agg → String
  /-- The proof tactics. -/
  liftTac : Nat → Array Name → TermElabM Syntax
  aggTac : TermElabM Syntax
  noNanTac : TermElabM Syntax
  /-- The generated module an entry of a function's constructor goes to. -/
  areaOf : Name → String
  /-- The generated modules' text: the generator's file, the module the entries import
  (the surface's entries and tactics, without the parser), the module their `Guards` import
  (the search, for `parseName`), the lines that open the surface's scopes, and the tactics'
  syntax (`lift_template`, `lift_agg`, `lift_noNan`). -/
  generator : String
  proofModule : String
  searchModule : String
  opens : String
  templateTac : String
  aggTacSrc : String
  noNanTacSrc : String

variable {Fn Ty Agg Sem : Type} [BEq Ty] [Boxes.Ambient] (S : Spec Fn Ty Agg Sem)

/-- The sink's key for an area's `#guard`s, which go to the table's `Guards` module. -/
def guardsSuffix : String := "/guards"

def guardsOf (area : String) : String := area ++ guardsSuffix

/-- Search for and emit the entry of `f` under `s`; how it lifts, or why not.
`hint?` is the cache's template and its source. -/
def liftOne (tbl : Name) (s : Sem) (sE : Lean.Expr) (extra : Array Name)
    (k : LoweringSearch.Construct) (f : Fn) (hint? : Option (String × String))
    (sink : Option LoweringSearch.Sink := none) : TermElabM (Except String String) := do
  let L := S.surface
  let short := k.short
  let fE := mkAppN (Lean.mkConst k.ctor) (k.args.map Lean.mkConst)
  let n := (L.args f).length
  if let some why := S.refused s f then return .error s!"refused: {why}"
  let tac ← S.liftTac n extra
  let firstWhy ← IO.mkRef (none : Option String)
  let liftCand (j : Json) (e : Substrait.Expr) (label : String) (mult : Nat := 1) :
      TermElabM (Option String) := do
    -- The parser reads the whole candidate as its parts combined.
    unless L.parse f j == some e do return none
    let tmpl ← exprTerm e
    let argTs := (L.args f).map S.tyE
    let ty ← withLocalDeclD `x (Lean.mkConst ``Value) fun x => withLocalDeclD `y (Lean.mkConst ``Value) fun y => do
      let xs := if n == 1 then #[x] else #[x, y]
      let row ← mkListLit (Lean.mkConst ``Value) xs.toList
      let lhs ← mkAppM ``Expr.evalP #[(← mkAppOptM ``Profile.reference #[none]), row, tmpl]
      let rhs ← mkAppM S.evalName #[sE, fE, row]
      let body ← mkAppM ``Outcome.Agree #[lhs, rhs]
      let hs ← (xs.zip argTs.toArray).mapM fun (v, t) => mkAppM S.hasName #[t, v]
      let body ← hs.foldrM (fun h b => mkArrow h b) body
      mkForallFVars xs body
    let pf ← match ← LoweringSearch.proveE ty tac with
      | .ok pf => pure pf
      | .error why =>
        -- The breadcrumb: why the first candidate failed.
        if (← firstWhy.get).isNone then firstWhy.set (some s!"{label}: {why}")
        return none
    let agreeName := tbl ++ short.appendAfter "_agree"
    addDecl <| .thmDecl { name := agreeName, levelParams := [], type := ty, value := pf }
    let hf ← mkEqRefl (← mkAppM S.argsName #[fE])
    let of := if n == 1 then S.of₁ else S.of₂
    let agree ← mkAppM of #[hf, Lean.mkConst agreeName]
    let entry ← mkAppOptM ``LiftSurface.Entry.mk
      #[none, none, none, none, some S.surfaceE, none, some sE, some fE, some (toExpr j.compress),
        some tmpl, some agree]
    -- Stated with the surface's own name for its entries, as the generated module states it.
    let entryTy := mkApp2 (Lean.mkConst S.entryName) sE fE
    addAndCompile <| .defnDecl {
      name := tbl ++ short, levelParams := [], safety := .safe, hints := .abbrev
      type := entryTy, value := entry }
    if let some out := sink then
      out.modify (·.push (S.areaOf k.ctor,
        -- The check elaborates the statement too: twice the search's budget.
        s!"set_option maxHeartbeats {800000 * mult} in\n" ++
        s!"theorem {agreeName} : {← LoweringSearch.ppSource ty} := by\n  lift_tac{n}\n\n" ++
        s!"abbrev {tbl ++ short} : {← LoweringSearch.ppSource entryTy} :=\n" ++
        s!"  ⟨{repr j.compress}, {← LoweringSearch.ppSource tmpl},\n" ++
        s!"    {of} rfl {agreeName}⟩\n\n"))
      -- The parser still reads the JSON as the template the proof is about
      -- (`sverify.sql_lift` writes the JSON): checked by the build, in the
      -- table's `Guards` module (`guardsOf`), so that the entries' modules
      -- import no parser and an edit to it checks no proof again (#3392).
      out.modify (·.push (guardsOf (S.areaOf k.ctor),
        s!"#guard {S.parseName} ({← LoweringSearch.ppSource fE})\n" ++
        s!"  ((Lean.Json.parse ({tbl ++ short}).json).toOption.getD Lean.Json.null) ==\n" ++
        s!"    some ({tbl ++ short}).tmpl\n\n"))
    return some s!"{label}: {j.compress}"
  -- The cache's template first, if it still agrees on the samples.
  if let some (template, source) := hint? then
    let some j := (Json.parse template).toOption.bind anchored | pure ()
    let some e := L.parse f j | pure ()
    let rows := L.sampleRows (L.args f)
    if rows.all fun r => LoweringSearch.Outcome.agreeB (e.evalP Profile.reference r) (L.eval s f r) then
      let src := if source.startsWith "seeded" then "seeded" else "cached"
      -- A cached template is one a search proved before: if its proof runs
      -- out of time, it gets four times the budget (`power`), as it is one
      -- proof where the search tries many.
      for mult in [1, 4] do
        let budget (ctx : Core.Context) := { ctx with maxHeartbeats := ctx.maxHeartbeats * mult }
        if let some r ← withTheReader Core.Context budget
            (withCurrHeartbeats (liftCand j e s!"{src}" mult)) then return .ok r
  let cands := L.survivors s f
  for (j, e, label) in cands do
    -- Evaluating and proving count as heartbeats; each candidate starts afresh.
    let some r ← withCurrHeartbeats (liftCand j e label) | continue
    return .ok r
  let why := ((← firstWhy.get).map fun w => s!"; the first failed with {(w.take 1500)}").getD ""
  return .error s!"missing: {cands.length} candidates passed the samples, none proved{why}"

/-- Search for and emit the entry of the aggregate `g` under `s`. -/
def liftAgg (tbl : Name) (s : Sem) (sE : Lean.Expr) (c : Name) (g : Agg)
    (sink : Option LoweringSearch.Sink := none) : TermElabM (Except String String) := do
  let L := S.surface
  let short := c.componentsRev.head!
  let rows := L.aggSampleGroups (L.aggArg g)
  let mut passed := 0
  for (ms, fin, kinds) in L.aggCandidates g do
    -- D52: where the engine's construct is a set around the plan's value, the finish carries the mark.
    let fin := match S.mark s g with
      | some k => (callJ? "sverify_approx:fp64_i64" [fin, litJ "i64" (toJson (toString k))] []
          "fp64").getD fin
      | none => fin
    let some (measures, finish) := L.parseAgg g ms fin kinds | continue
    let ok := rows.all fun vs => LoweringSearch.Outcome.agreeB
      (finish.evalP Profile.reference (measures.map (·.eval (vs.map ([·]))))) (.ok (L.aggEval s g vs))
    -- Under the engine's semantics no measure has a domain error: no `AggFn.makesNan` on any sample group.
    let noNan := !S.native s || rows.all fun vs =>
      measures.all fun m => !(m.fn.makesNan (m.inputs (vs.map ([·]))))
    unless ok && noNan do continue
    passed := passed + 1
    let r ← withCurrHeartbeats do
      let mTerm ← mkListLit (Lean.mkConst ``Measure) (← measures.mapM fun m => do return ← measureTerm m)
      let fTerm ← exprTerm finish
      let gT := S.aggE g
      let argF := mkIdent S.aggArgName
      let evalF := mkIdent S.aggEvalName
      let ty ← Term.elabType (← `(∀ vs : List Value, (∀ v ∈ vs, ($argF $(← Term.exprToSyntax gT)).Has v) →
        (Expr.evalP Profile.reference (($(← Term.exprToSyntax mTerm) : List Measure).map
          (·.eval (vs.map ([·])))) $(← Term.exprToSyntax fTerm)).Agree
          (.ok ($evalF $(← Term.exprToSyntax sE) $(← Term.exprToSyntax gT) vs))))
      Term.synthesizeSyntheticMVarsNoPostponing
      let ty ← instantiateMVars ty
      if ty.hasMVar then return none
      let some pf ← prove ty (← S.aggTac) | return none
      let agreeName := tbl ++ short.appendAfter "_agree"
      let qty ← Term.elabType (← `(($(← Term.exprToSyntax sE) = $(mkIdent S.nativeName)) →
        ∀ vs : List Value, (∀ v ∈ vs, ($argF $(← Term.exprToSyntax gT)).Has v) →
          (($(← Term.exprToSyntax mTerm) : List Measure).all
            (fun m => !m.fn.makesNan (m.inputs (vs.map ([·]))))) = true))
      Term.synthesizeSyntheticMVarsNoPostponing
      let qty ← instantiateMVars qty
      let some qpf ← prove qty (← S.noNanTac) | return none
      -- Both theorems are declared once both are proved: a candidate whose `_noNan`
      -- fails leaves no `_agree` behind for the next candidate's to collide with.
      addDecl <| .thmDecl { name := agreeName, levelParams := [], type := ty, value := pf }
      let noNanName := tbl ++ short.appendAfter "_noNan"
      addDecl <| .thmDecl { name := noNanName, levelParams := [], type := qty, value := qpf }
      let json := Json.mkObj [("measures", Json.arr ms.toArray), ("finish", fin)]
      let entry ← mkAppOptM ``LiftSurface.AggEntry.mk
        #[none, none, none, none, some S.surfaceE, none, some sE, some gT, some (toExpr json.compress),
          some mTerm, some fTerm, some (Lean.mkConst agreeName), some (Lean.mkConst noNanName)]
      let eTy := mkApp2 (Lean.mkConst S.aggEntryName) sE gT
      addAndCompile <| .defnDecl {
        name := tbl ++ short, levelParams := [], safety := .safe, hints := .abbrev
        type := eTy, value := entry }
      if let some out := sink then
        out.modify (·.push ("Aggregates",
          s!"theorem {agreeName} : {← LoweringSearch.ppSource ty} := by\n  {S.aggTacSrc}\n\n" ++
          s!"theorem {noNanName} : {← LoweringSearch.ppSource qty} := by\n  {S.noNanTacSrc}\n\n" ++
          s!"abbrev {tbl ++ short} : {← LoweringSearch.ppSource eTy} :=\n" ++
          s!"  ⟨{repr json.compress}, {← LoweringSearch.ppSource mTerm},\n" ++
          s!"    {← LoweringSearch.ppSource fTerm}, {agreeName}, {noNanName}⟩\n\n"))
      return some json.compress
    if let some j := r then return .ok j
  return .error s!"missing: {passed} candidates passed the samples, none proved"

/-- The body of a surface's `generate_lift L : s using [lemmas] cache c
(writing dir)?`: the lift table `L`, with `L.coverage` and, when every function
has an entry, `L.total`; with `writing`, the generated modules that check what
was found. `hints` are the cache's rows: semantics, construct, template and
source. -/
def generate (short : Name) (sStx : Term) (extra : Array Name)
    (hints : List (String × String × String × String)) (writeDir : Option String) :
    CommandElabM Unit := do
  let tbl := (← getCurrNamespace) ++ short
  let sink : Option LoweringSearch.Sink ← if writeDir.isSome then some <$> IO.mkRef #[] else pure none
  let ctors := (← getConstInfoInduct S.fnType).ctors
  let results ← liftTermElabM do
    -- Equation lemmas once, outside the attempts (a failed one discards them).
    for d in S.eqns do
      discard <| Meta.getEqnsFor? d
      discard <| Meta.getUnfoldEqnFor? d (nonRec := true)
    let sE ← instantiateMVars (← elabTermEnsuringType sStx (Lean.mkConst S.semType))
    let s ← S.evalSem sE
    -- A constructor with finite parameters (`elementary f`): one per value.
    let ks ← ctors.flatMapM fun c => do
      return (← LoweringSearch.instances c false).getD [⟨c, false, #[]⟩]
    ks.mapM fun k => withCurrHeartbeats do
      let f ← S.evalFn (mkAppN (Lean.mkConst k.ctor) (k.args.map Lean.mkConst))
      let t0 ← IO.monoMsNow
      let hint? := (hints.find? fun (sem, c, _, _) => sem == S.semName s && c == S.fnSql f).map
        fun (_, _, t, src) => (t, src)
      let r ← liftOne S tbl s sE extra k f hint? sink
      return (k, f, r, (← IO.monoMsNow) - t0)
  let aggCtors := (← getConstInfoInduct S.aggType).ctors
  let aggResults ← liftTermElabM do
    let sE ← instantiateMVars (← elabTermEnsuringType sStx (Lean.mkConst S.semType))
    let s ← S.evalSem sE
    aggCtors.mapM fun c => withCurrHeartbeats do
      let g ← S.evalAgg (Lean.mkConst c)
      let t0 ← IO.monoMsNow
      let r ← liftAgg S tbl s sE c g sink
      return (c, g, r, (← IO.monoMsNow) - t0)
  let aggAlts ← aggResults.toArray.mapM fun (c, _, r, _) => do
    let rhs ← match r with
      | .ok _ => `(some $(mkIdent (tbl ++ c.componentsRev.head!)))
      | .error _ => `(none)
    `(Lean.Parser.Term.matchAltExpr| | $(mkIdent c) => $rhs)
  let alts ← results.toArray.mapM fun (k, _, r, _) => do
    let rhs ← match r with
      | .ok _ => `(some $(mkIdent (tbl ++ k.short)))
      | .error _ => `(none)
    let pats ← k.args.mapM fun a => `($(mkIdent a):ident)
    `(Lean.Parser.Term.matchAltExpr| | $(mkIdent k.ctor) $pats* => $rhs)
  -- A surface with no aggregates (Spark's first slice): `nomatch`.
  let aggFn ← if aggAlts.isEmpty then `(fun g => nomatch g)
    else `(fun g => match g with $aggAlts:matchAlt*)
  elabCommand (← `(def $(mkIdent short) : $(mkIdent S.tableName) $sStx :=
    ⟨fun f => match f with $alts:matchAlt*, $aggFn⟩))
  let summary : List (String × Except String String × Nat) :=
    results.map (fun ((_, f, r, ms) : LoweringSearch.Construct × Fn × Except String String × Nat) =>
      (S.fnSql f, r, ms)) ++
      aggResults.map (fun ((_, g, r, ms) : Name × Agg × Except String String × Nat) => (S.aggSql g, r, ms))
  let rows ← summary.toArray.mapM fun (sql, r, ms) => do
    let how := match r with | .ok h => h | .error e => e
    `(($(quote sql), $(quote how), $(quote ms)))
  elabCommand (← `(def $(mkIdent (short ++ `coverage)) : List (String × String × Nat) := [$rows,*]))
  let missing := summary.filterMap fun (sql, r, _) => match r with
    | .error e => if e.startsWith "refused: " then none else some s!"{sql} ({e})"
    | .ok _ => none
  let refused := mkIdent S.refusedName
  if missing.isEmpty then
    elabCommand (← `(theorem $(mkIdent (short ++ `total)) :
        ∀ f, ($refused $sStx f).isNone → (($(mkIdent tbl)).entry f).isSome :=
      fun f h => by
        cases f <;> (try (rename_i a; cases a)) <;> first | rfl | simp [$refused:ident] at h))
  else
    logError m!"no lift found for {missing}"
  -- The generated modules (`writing`): what was found, to be checked by a
  -- build instead of searched for again.
  let some dir := writeDir | return
  let some sink := sink | return
  unless missing.isEmpty do return
  let sSrc ← liftTermElabM do
    LoweringSearch.ppSource (← instantiateMVars (← elabTermEnsuringType sStx (Lean.mkConst S.semType)))
  let chunks ← sink.get
  let modOf (area : String) : String := LoweringSearch.moduleOfDir dir ++ "." ++ area
  let env ← getEnv
  let moduleOf (n : Name) : Option Name :=
    (env.getModuleIdxFor? n).map fun i => env.header.moduleNames[i.toNat]!
  let deps := (extra.filterMap moduleOf).toList.eraseDups
  let names := ", ".intercalate (extra.toList.map toString)
  let header (imports : List String) (what : String) : String :=
    "\n".intercalate (imports.map (s!"import {·}")) ++ "\n\n" ++
    s!"/-!\n# {what}\n\nGenerated by `generate_lift … writing` (`{S.generator}`): do not edit. To regenerate,\n" ++
    "run `poe regen-lift` from `python/` (`docs/proofs.md`, \"Generated modules\"). A build\n" ++
    "checks these entries; it does not search for them.\n-/\n\ngenerated_entries\n\nopen Substrait\n\n" ++
    S.opens ++
    s!"local macro \"lift_tac1\" : tactic => `(tactic| {S.templateTac} 1 [{names}])\n" ++
    s!"local macro \"lift_tac2\" : tactic => `(tactic| {S.templateTac} 2 [{names}])\n\n"
  let base := [S.proofModule] ++ deps.map toString
  let areas := (chunks.toList.map (·.1)).eraseDups.filter (!·.endsWith guardsSuffix)
  IO.FS.createDirAll dir
  let of (key : String) := String.join ((chunks.toList.filter (·.1 == key)).map (·.2))
  for area in areas do
    IO.FS.writeFile s!"{dir}/{area}.lean" (header base s!"{tbl}: {area}" ++ of area)
  -- The `#guard`s, in a module of their own: it imports the search (the parser), the
  -- entries' modules do not.
  let guards :=
    "\n".intercalate (([S.searchModule] ++ areas.map modOf).map (s!"import {·}")) ++ "\n\n" ++
    s!"/-!\n# {tbl}: the parser reads each entry's JSON as its template\n\n" ++
    s!"Generated by `generate_lift … writing` (`{S.generator}`): do not edit. To regenerate,\n" ++
    "run `poe regen-lift` from `python/` (`docs/proofs.md`, \"Generated modules\"). The entries'\n" ++
    "modules import no parser, so an edit to it checks these `#guard`s again and no proof.\n-/\n\n" ++
    "open Substrait\n\n" ++ S.opens ++
    String.join (areas.map fun area => of (guardsOf area))
  IO.FS.writeFile s!"{dir}/Guards.lean" guards
  let alts := "\n".intercalate (results.map fun (k, _, r, _) =>
    let pats := " ".intercalate (k.args.toList.map toString)
    let rhs := match r with | .ok _ => s!"some {tbl ++ k.short}" | .error _ => "none"
    s!"    | {k.ctor} {pats} => {rhs}")
  let aggAlts := "\n".intercalate (aggResults.map fun (c, _, r, _) =>
    let rhs := match r with | .ok _ => s!"some {tbl ++ c.componentsRev.head!}" | .error _ => "none"
    s!"    | {c} => {rhs}")
  let covRows := summary.map fun (sql, r, _) =>
    s!"  ({repr sql}, {repr (match r with | .ok h => h | .error e => e)}, 0)"
  let table :=
    header (base ++ areas.map modOf) s!"{tbl}: the table" ++
    s!"def {tbl} : {S.tableName} ({sSrc}) :=\n  ⟨fun f => match f with\n{alts},\n" ++
    (if aggResults.isEmpty then "   fun g => nomatch g⟩\n\n"
      else s!"   fun g => match g with\n{aggAlts}⟩\n\n") ++
    s!"/-- How each function lifts (`--lift-table`, the cache). -/\n" ++
    s!"def {tbl}.coverage : List (String × String × Nat) := [\n{",\n".intercalate covRows}]\n\n" ++
    s!"theorem {tbl}.total :\n    ∀ f, ({S.refusedName} ({sSrc}) f).isNone → (({tbl}).entry f).isSome :=\n" ++
    "  fun f h => by\n" ++
    s!"    cases f <;> (try (rename_i a; cases a)) <;> first | rfl | simp [{S.refusedName}] at h\n"
  IO.FS.writeFile s!"{dir}/Table.lean" table
  logInfo m!"wrote {dir}: {areas}, Guards, Table"

end LiftGen
end Substrait

import Sverify.Engines.LoweringExport

/-!
# Entries of the functions with a parameter (#5013)

`round(x, d)`, a decimal cast by its scale and `substring` by its length are families: one entry
for each value of the parameter, which no finite table lists. A `Family` states them as cases.
Each case holds for a range of the parameter and gives the engine's own function, a template or a
refusal. A template may have holes, and a hole is `p + c` or `c - p` for the parameter `p` and a
constant `c`. That is the whole language: what it can't express is a `Rendering`.

`Family.entryAt` picks the case and fills the holes. Each engine proves that this is the entry its
lowering uses, for every function with a parameter (`Lowering.polars_families`). The writers get
the cases as JSON (`Family.json`) and fill the holes with one function,
`sverify.sql.lowering.entry`.
-/

namespace Substrait

/-- A number that depends on a family's parameter `p`: `p + plus`, or `plus - p` where `neg`. -/
structure Hole where
  neg : Bool := false
  plus : Int := 0
  deriving Repr, DecidableEq

/-- The parameter itself. -/
def Hole.p : Hole := {}

def Hole.at (h : Hole) (p : Int) : Int := if h.neg then h.plus - p else p + h.plus

/-- An expression with holes, over the call's arguments. A hole stands for an integer literal, or
for the integer parameter of a function. -/
inductive Template where
  /-- An expression without a hole. -/
  | expr (e : Expr)
  | hole (h : Hole)
  | un (f : UnFn) (a : Template)
  | bin (f : BinFn) (a b : Template)
  | ifThen (c t e : Template)
  | froundTo (d : Hole) (a : Template)
  | dtrunc (k : Hole) (a : Template)
  | dround (k : Hole) (a : Template)
  | substr (n : Hole) (wrap : Bool) (a b : Template)
  deriving Repr, DecidableEq

/-- The template at the parameter `p`. A parameter that is a natural number is never below 0 over
its case (`Template.naturals`). -/
def Template.fill (p : Int) : Template → Expr
  | .expr e => e
  | .hole h => .lit (.int (h.at p))
  | .un f a => .un f (a.fill p)
  | .bin f a b => .bin f (a.fill p) (b.fill p)
  | .ifThen c t e => .ifThen (c.fill p) (t.fill p) (e.fill p)
  | .froundTo d a => .un (.froundTo (d.at p)) (a.fill p)
  | .dtrunc k a => .un (.dtrunc (k.at p).toNat) (a.fill p)
  | .dround k a => .un (.dround (k.at p).toNat) (a.fill p)
  | .substr n w a b => .bin (.substr (some (n.at p).toNat) w) (a.fill p) (b.fill p)

/-- The holes that stand for a natural number. -/
def Template.naturals : Template → List Hole
  | .expr _ | .hole _ => []
  | .un _ a | .froundTo _ a => a.naturals
  | .bin _ a b => a.naturals ++ b.naturals
  | .ifThen c t e => c.naturals ++ t.naturals ++ e.naturals
  | .dtrunc k a | .dround k a => k :: a.naturals
  | .substr n _ a b => n :: (a.naturals ++ b.naturals)

/-- The parameter's values a case holds for. -/
inductive Values where
  /-- Every value, of a parameter of any kind. -/
  | any
  /-- No value given, as `substring` without a length. -/
  | absent
  /-- From `lo` to `hi`, both included; without `hi`, every value from `lo` on. -/
  | range (lo : Int) (hi : Option Int)
  deriving Repr, DecidableEq

/-- Does the case hold for the parameter `p`, none where the call gives no number? -/
def Values.has : Values → Option Int → Bool
  | .any, _ => true
  | .absent, p => p.isNone
  | .range lo hi, p => p.any fun p => decide (lo ≤ p) && hi.all fun hi => decide (p ≤ hi)

/-- Do two cases share no value? -/
def Values.disjoint : Values → Values → Bool
  | .any, _ | _, .any | .absent, .absent => false
  | .absent, .range .. | .range .., .absent => true
  | .range lo hi, .range lo' hi' =>
    hi.any (fun h => decide (h < lo')) || hi'.any (fun h => decide (h < lo))

/-- Is `h` a natural number over all of `v`? It is linear, so the ends decide it. -/
def Hole.natural (h : Hole) : Values → Bool
  | .any | .absent => false
  | .range lo hi =>
    if h.neg then hi.any fun hi => decide (0 ≤ h.at hi) else decide (0 ≤ h.at lo)

/-- How an engine computes a function: its own function, a template over the call's arguments, or
not at all. `exact` and `onDbl` are the entry's (`UnEntry`). `Expr` is the template of a function
without a parameter, `Template` that of a family's case. -/
inductive Form (T : Type) where
  | native (exact onDbl : Bool)
  | template (tmpl : T) (exact onDbl : Bool)
  /-- `reason` is none where Lean states none: Python's texts move here with #5012. -/
  | refused (reason : Option String)
  deriving Repr, DecidableEq

structure Family.Case where
  values : Values
  form : Form Template
  deriving Repr, DecidableEq

/-- The entries of a function with a parameter. A value in no case is refused, as a function
without an entry is. -/
structure Family where
  /-- The function by the export's name (`LoweringExport.unName`), without its parameters. -/
  fn : String
  /-- `substring`'s start rule, for the family of each. -/
  wrap : Option Bool := none
  cases : List Family.Case
  deriving Repr, DecidableEq

/-- An entry as the manifest states it: its template, `exact` and `onDbl` (`UnEntry`). -/
abbrev Family.Stated := Expr × Bool × Bool

/-- The entry of the call `native` at the parameter `p`, or none where the engine refuses it. -/
def Family.entryAt (F : Family) (native : Expr) (p : Option Int) : Option Family.Stated :=
  match F.cases.find? (·.values.has p) with
  | some ⟨_, .native exact onDbl⟩ => some (native, exact, onDbl)
  | some ⟨_, .template t exact onDbl⟩ => some (t.fill (p.getD 0), exact, onDbl)
  | some ⟨_, .refused _⟩ | none => none

/-- The cases of a family share no value, and a natural parameter is one over each case. -/
def Family.wf (F : Family) : Bool :=
  F.cases.zipIdx.all fun (c, i) =>
    ((F.cases.drop (i + 1)).all fun c' => c.values.disjoint c'.values) &&
      match c.form with
      | .template t .. => t.naturals.all (·.natural c.values)
      | _ => true

/-- A family that is the engine's own function at every value. -/
def Family.native (fn : String) : Family :=
  { fn, cases := [{ values := .any, form := .native true false }] }

/-! ## The functions with a parameter -/

/-- The family and the parameter of a function that `finite_values%` leaves out. The parameter is
none where it is no single integer (a text, a pair): such a family holds one case for all of them. -/
def UnFn.family? : UnFn → Option (String × Option Int)
  | .froundTo d => some ("Substrait.UnFn.froundTo", some d)
  | .dtrunc k => some ("Substrait.UnFn.dtrunc", some k)
  | .dround k => some ("Substrait.UnFn.dround", some k)
  | .narrow n => some ("Substrait.UnFn.narrow", some n)
  | .narrowOrNull n => some ("Substrait.UnFn.narrowOrNull", some n)
  | .wrap n => some ("Substrait.UnFn.wrap", some n)
  | .replace .. => some ("Substrait.UnFn.replace", none)
  | .regexMatch _ => some ("Substrait.UnFn.regexMatch", none)
  | .regexExtract .. => some ("Substrait.UnFn.regexExtract", none)
  | .regexReplace .. => some ("Substrait.UnFn.regexReplace", none)
  | .addMonths .. => some ("Substrait.UnFn.addMonths", none)
  | .strftime _ => some ("Substrait.UnFn.strftime", none)
  | .bucket .. => some ("Substrait.UnFn.bucket", none)
  | .decimal .. => some ("Substrait.UnFn.decimal", none)
  | .dkind .. => some ("Substrait.UnFn.dkind", none)
  | .ftod .. => some ("Substrait.UnFn.ftod", none)
  | .dtof s => some ("Substrait.UnFn.dtof", some s)
  | .structField i => some ("Substrait.UnFn.structField", some i)
  | .listElement i => some ("Substrait.UnFn.listElement", some i)
  | .raise _ => some ("raise", none)
  | .isNum _ => some ("isNum", none)
  | .bbox _ => some ("Substrait.UnFn.bbox", none)
  | .approx k => some ("Substrait.UnFn.approx", some k)
  | _ => none

@[inherit_doc UnFn.family?]
def BinFn.family? : BinFn → Option (String × Option Bool × Option Int)
  | .substr n w => some ("Substrait.BinFn.substr", some w, n.map Int.ofNat)
  | .bbox2 _ => some ("Substrait.BinFn.bbox2", none, none)
  | _ => none

/-- One call of each function with a parameter. -/
def Family.unCalls : List UnFn :=
  [.froundTo 0, .narrow 8, .narrowOrNull 8, .wrap 8, .replace "" "", .regexMatch "", .regexExtract "" 0,
   .regexReplace "" "" false, .addMonths 0 false, .strftime "", .bucket 1 0, .decimal 1 0, .dkind 1 0,
   .dround 0, .dtrunc 0, .ftod 1 0, .dtof 0, .structField 0, .listElement 0, .raise "", .isNum .int,
   .bbox "", .approx 0]

@[inherit_doc Family.unCalls]
def Family.binCalls : List BinFn := [.substr none true, .bbox2 ""]

/-- The name of each family. -/
def Family.names : List String :=
  Family.unCalls.filterMap (fun f => f.family?.map (·.1)) ++
    Family.binCalls.filterMap (fun f => f.family?.map (·.1))

open Lean Elab Term Meta in
/-- `parameter_families% T`: the constructors of `T` (`UnFn`, `BinFn`) that `finite_values% T`
leaves out, in the type's order. -/
elab "parameter_families% " t:ident : term => do
  let ind ← realizeGlobalConstNoOverloadWithInfo t
  let mut out : Array Lean.Expr := #[]
  for c in (← getConstInfoInduct ind).ctors do
    if (← getConstInfoCtor c).numFields != 0 && (← LoweringSearch.instances c true).isNone then
      out := out.push (mkStrLit c.getString!)
  mkListLit (Lean.mkConst ``String) out.toList

-- Every function that the finite tables leave out has a family, so none is left out here too: a
-- new constructor with a parameter fails here until `family?` and the calls above name it.
#guard (parameter_families% UnFn ++ parameter_families% BinFn).mergeSort ==
  (Family.names.map fun n => (n.splitOn ".").getLastD "").mergeSort

/-- The families of an engine that states only `special`: every other function with a parameter is
its own (`Family.native`). -/
def Family.all (special : List Family) : List Family :=
  Family.names.flatMap fun fn => match special.filter (·.fn == fn) with
    | [] => [.native fn]
    | Fs => Fs

/-- What the families `Fs` say of `f`: nothing where `f` has no parameter, else its entry, or
none where the engine refuses it. -/
def Family.un (Fs : List Family) (f : UnFn) : Option (Option Family.Stated) :=
  f.family?.map fun (fn, p) =>
    (Fs.find? (·.fn == fn)).bind (·.entryAt (.un f (.field 0)) p)

@[inherit_doc Family.un]
def Family.bin (Fs : List Family) (f : BinFn) : Option (Option Family.Stated) :=
  f.family?.map fun (fn, w, p) =>
    (Fs.find? fun F => F.fn == fn && (F.wrap.isNone || F.wrap == w)).bind
      (·.entryAt (.bin f (.field 0) (.field 1)) p)

/-- The most digits of a decimal, so the largest scale a decimal cast drops. -/
def Family.maxScale : Nat := 38

variable [Boxes.Ambient] in
/-- **The families are the lowering's entries**: of every function with a parameter, up to the
scales a decimal has, the case at its value, filled in, is the entry `L` has: its template, whether
it is exact, and whether it holds on doubles alone. -/
structure Family.Of {p : Profile} (Fs : List Family) (L : Lowering p) : Prop where
  un : ∀ f t, (∀ k, f = .dtrunc k ∨ f = .dround k → k ≤ Family.maxScale) →
    Family.un Fs f = some t → (L.un f).map (fun e => (e.tmpl, e.exact, e.onDbl)) = t
  bin : ∀ f t, Family.bin Fs f = some t → (L.bin f).map (fun e => (e.tmpl, e.exact, e.onDbl)) = t

/-! ## For the writers -/

open Lean (Json toJson)

/-- A hole: the parameter times 1 or -1, plus a constant. -/
def Hole.json (h : Hole) : Json :=
  Json.mkObj [("hole", Json.mkObj [("neg", toJson h.neg), ("plus", toJson h.plus)])]

/-- A template as JSON, as `LoweringExport.exprJson` writes an expression. -/
def Template.json : Template → Json
  | .expr e => LoweringExport.exprJson e
  | .hole h => Json.mkObj [("int", h.json)]
  | .un f a => LoweringExport.unJson f a.json
  | .bin f a b => LoweringExport.binJson f a.json b.json
  | .ifThen c t e => LoweringExport.ifJson c.json t.json e.json
  | .froundTo d a => (LoweringExport.unJson (.froundTo 0) a.json).setObjVal! "d" d.json
  | .dtrunc k a => (LoweringExport.unJson (.dtrunc 0) a.json).setObjVal! "k" k.json
  | .dround k a => (LoweringExport.unJson (.dround 0) a.json).setObjVal! "k" k.json
  | .substr n w a b => (LoweringExport.binJson (.substr none w) a.json b.json).setObjVal! "n" n.json

/-- The engine's own function as a template, its parameter a hole: for the families whose parameter
a writer fills in. None for the others, whose calls a writer writes itself. -/
def Family.own? (F : Family) : Option Template :=
  let x : Template := .expr (.field 0)
  match F.fn with
  | "Substrait.UnFn.froundTo" => some (.froundTo .p x)
  | "Substrait.UnFn.dtrunc" => some (.dtrunc .p x)
  | "Substrait.UnFn.dround" => some (.dround .p x)
  | "Substrait.BinFn.substr" => some (.substr .p (F.wrap.getD true) x (.expr (.field 1)))
  | _ => none

/-- The engine's own function called without its parameter, where that is a call: `substring`
without a length. -/
def Family.ownAbsent? (F : Family) : Option Template :=
  if F.fn == "Substrait.BinFn.substr" then
    some (.expr (.bin (.substr none (F.wrap.getD true)) (.field 0) (.field 1)))
  else none

/-- The families a writer fills in, as JSON: the function, its start rule, and per case the values
and the template, null where the engine refuses them. A case for every value of a function that may
be called without one is written as two, since a hole needs a value. `mark` adds an engine's own
data to a template (`Lowering.dtruncMark`). -/
def Family.json (Fs : List Family) (mark : Family → Json → Json := fun _ => id) : Json :=
  Json.arr (Fs.filterMap fun F => F.own?.map fun own =>
    let absent := ("absent", toJson true)
    let case (c : Family.Case) : List Json :=
      let (values, form) := (c.values, c.form)
      let write (own : Template) (vs : List (String × Json)) : Json := Json.mkObj (("template",
        match form with
        | .native .. => mark F own.json
        | .template t .. => mark F t.json
        | .refused _ => Json.null) :: vs)
      match values, F.ownAbsent? with
      | .any, some own' => [write own' [absent], write own []]
      | .any, none => [write own []]
      | .absent, own' => [write (own'.getD own) [absent]]
      | .range lo hi, _ => [write own [("from", toJson lo), ("to", toJson hi)]]
    Json.mkObj [("fn", toJson F.fn), ("wrap", toJson F.wrap),
      ("cases", Json.arr (F.cases.flatMap case).toArray)]).toArray

variable [Boxes.Ambient] in
/-- For sverify's tests: the entries `L` itself has for the families a writer fills in, at the ends
of each case, inside it and just past it, which the writers' own filling must give. -/
def Family.samplesJson {p : Profile} (Fs : List Family) (L : Lowering p) : Json :=
  let at_ (F : Family) (p : Option Int) : Option Json :=
    let un (f : UnFn) : Json := ((L.un f).map fun e => LoweringExport.exprJson e.tmpl).getD Json.null
    let nat (f : Nat → UnFn) : Option Json := p.bind fun k => if k < 0 then none else some (un (f k.toNat))
    match F.fn with
    | "Substrait.UnFn.froundTo" => p.map fun d => un (.froundTo d)
    | "Substrait.UnFn.dtrunc" => nat .dtrunc
    | "Substrait.UnFn.dround" => nat .dround
    | "Substrait.BinFn.substr" => if p.any (· < 0) then none else
        some (((L.bin (.substr (p.map (·.toNat)) (F.wrap.getD true))).map fun e =>
          LoweringExport.exprJson e.tmpl).getD Json.null)
    | _ => none
  let values : Values → List (Option Int)
    | .any => [none, some (-1), some 0, some 7]
    | .absent => [none]
    | .range lo hi =>
      let top := hi.getD (lo + 1000)
      [some lo, some ((lo + top) / 2), some top]
  -- Past a decimal's scales the cases end and the lowering goes on.
  let past (F : Family) : List (Option Int) :=
    if F.fn == "Substrait.UnFn.dtrunc" || F.fn == "Substrait.UnFn.dround" then [] else
      F.cases.flatMap fun c => match c.values with
        | .range lo (some hi) => [some (lo - 1), some (hi + 1)]
        | _ => []
  Json.arr (Fs.flatMap fun F => (F.cases.flatMap (fun c => values c.values) ++ past F).eraseDups.filterMap
    fun p => (at_ F p).map fun t =>
      Json.mkObj [("fn", toJson F.fn), ("wrap", toJson F.wrap), ("p", toJson p), ("template", t)]).toArray

end Substrait

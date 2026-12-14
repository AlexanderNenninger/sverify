import Sverify.Engines.LoweringExport
import Sverify.Polars.LoweringOn.Table

/-!
# The generated lowering to Polars (#271)

The table for Polars's profile, `polarsOn`, is generated: the search
(`generate_lowering`, `engines/Sverify/Engines/LoweringSearch.lean`) runs in
`python/scripts/lean/RegenLoweringPolars.lean` (`poe regen-lowering`) and writes each entry
it found, with its proof, to `engines/polars/Sverify/Polars/LoweringOn`, which a
build checks without searching. Where `Profile.polars` differs from the
reference, an entry is a template over Polars's functions: the truncating `//` and
`%` from Polars's floored ones (`Polars.idivTemplate`, `Polars.imodTemplate`),
and a decimal cast to a smaller scale rounded half away from zero from
Polars's truncation (`Polars.droundEntry`), `<<` and `>>` in Polars's 64-bit
functions (`Polars.shlTemplate`, `Polars.shrTemplate`), and a product of
decimals under a guard that raises before Polars's Int128 `*` could leave 128
bits (`Polars.dmulEntry`, the one entry that is not exact,
`Lowering.polars_exact_except`); elsewhere the native function. A
double cast to a decimal has no entry (ruling 278). `%` of doubles floors and has no exact
template: the table is partial, and `Lowering.lowerRel?` refuses a plan that
calls it, naming it.

Its correctness (`Lowering.polars_exact`, `Rel.polars_lowered_sound`) follows
from the generic theorems of `engines/Sverify/Engines/Lowering.lean`.
`polarsOn.coverage` lists how each construct is lowered; the golden test
`tests/lowering/polars.expected` records them (`substrait-check
--lowering-coverage-polars`). The translation runs the table through its
interpreter (`sverify_polars/lowering.py`), and `Engine.polars` lowers a plan
with it (`engines/polars/Sverify/Polars/Engine.lean`).
-/

namespace Substrait

variable [Boxes.Ambient]

/-- The generated lowering to Polars. -/
def Lowering.polars : Lowering Profile.polars := polarsOn

/-- **The entries that are not exact** (ruling 282): the product of decimals
alone (`Polars.dmulEntry`), whose guard raises where its Int128 product could
leave 128 bits. -/
theorem Lowering.polars_exact_except :
    (∀ f, (Lowering.polars.un f).all (·.exact) = true) ∧
      ∀ f, (Lowering.polars.bin f).all (·.exact) = true ∨ f = .dmul :=
  ⟨fun f => by cases f <;> repeat (first | rfl | (rename_i a; cases a)),
   fun f => by
    cases f
    -- `substring`'s entry is partial (`Polars.substrEntry`), exact where it is some.
    case substr n w =>
      left
      show (Polars.substrEntry n w).all (·.exact) = true
      cases w <;> simp only [Polars.substrEntry] <;> split <;> rfl
    all_goals repeat (first | exact .inl rfl | exact .inr rfl | (rename_i a; cases a))⟩


-- The hand-written entries are in the table, not the native call: a regeneration
-- that drops `excluding [BinFn.bit, BinFn.dmul, UnFn.froundTo]`
-- (`python/scripts/lean/RegenLoweringPolars.lean`) would make Polars's shifts, which it lacks, its
-- rounding product of decimals and its `round(x, d)` for every `d` native again, and
-- fails here. `round(x, d)` is `Polars.froundToEntry`: Polars's own `round(d, mode=…)` for
-- 0 ≤ d ≤ 22 (D75), none past.
#guard letI := Boxes.Ambient.none
  (Lowering.polars.bin (.bit .shl)).any (·.tmpl == Polars.shlTemplate) &&
    (Lowering.polars.bin (.bit .shr)).any (·.tmpl == Polars.shrTemplate) &&
    (Lowering.polars.bin .dmul).any (·.tmpl == Polars.dmulTemplate) &&
    [0, 2, 22].all (fun d => (Lowering.polars.un (.froundTo d)).any (·.tmpl == .un (.froundTo d) (.field 0))) &&
    [-1, 23].all (fun d => (Lowering.polars.un (.froundTo d)).isNone)

-- `strpos` is the template over the split (ruling 286), not Polars's `str.find`, which
-- counts characters from 0 (polars-strpos-2), and the split's entry passes an empty pattern through (ruling 290): a
-- regeneration that drops `excluding [.., BinFn.strpos]` fails here. No other entry calls
-- either natively (`Polars/Engine.lean`).
#guard letI := Boxes.Ambient.none
  (Lowering.polars.bin .strpos).any (·.tmpl == Polars.strposTemplate) &&
    (Lowering.polars.bin .splitFirst).any (·.tmpl == Lowering.splitFirstSchemaT)

/-- No entry is stated on doubles only (`Lowering.NoneOnDbl`). -/
theorem Lowering.polars_noneOnDbl : Lowering.polars.NoneOnDbl :=
  ⟨fun f => by cases f <;> repeat (first | rfl | (rename_i a; cases a)),
   fun f => by
    cases f
    case substr n w =>
      show (Polars.substrEntry n w).all (!·.onDbl) = true
      cases w <;> simp only [Polars.substrEntry] <;> split <;> rfl
    all_goals repeat (first | rfl | (rename_i a; cases a))⟩

/-- **A lowered expression is exact on Polars**, wherever the table lowers it
(every function but `%` of doubles). -/
theorem Lowering.polars_exact {e : Expr} (he : (Lowering.polars.lower e).isSome) :
    Expr.Exact Profile.polars (Lowering.polars.lowerE e) e :=
  Lowering.lowerE_exact_of _ Lowering.polars_noneOnDbl he

/-- **The lowered plan runs correctly on Polars, or raises.** A plan the table
lowers (`Lowering.lowerRel?`) gives `Rel.eval`'s rows under Polars's
functions, on every catalog, unless one of its expressions raises on a row
Polars evaluates it on. Trusted: that `Profile.polars` is Polars's, and that
the translation writes each template's functions as Polars's. -/
theorem Rel.polars_lowered_sound {cat : Catalog} {r r' : Rel}
    (hr : Lowering.polars.lowerRel? r = .ok r') (h : ¬r'.Raises Profile.polars cat) :
    r'.eval cat Profile.polars.impl = r.eval cat :=
  Lowering.lowerRel?_sound Lowering.polars_noneOnDbl hr h

/-- The Polars table, exported: its entries that are not the native call. -/
def Lowering.polarsTableJson : Lean.Json := LoweringExport.tableJson polarsOn

/-- **What Polars's rendering of a function asks for** (ruling 282's C8, M4): the
option and the behaviour its call states, written once. `round` is rendered
`round(0, mode="half_away_from_zero")`, and `round_even` `round(0,
mode="half_to_even")`, Polars's own function with its mode argument, whose value
is the reference's (`Profile.polars`, D75) and `sverify_polars.lowering` reads
from this list (`--lowering-table`'s `"polars_asks"`). -/
def Polars.asks : List (Functions.Ctor × String × Behaviour) :=
  [(.un .fround, "rounding", "TIE_AWAY_FROM_ZERO"), (.un .froundEven, "rounding", "TIE_TO_EVEN"),
   (.un (.froundTo 0), "rounding", "TIE_AWAY_FROM_ZERO")]

/-- The preference a call of `c` states for option `o` itself: `round_even` is
`round` with `rounding: TIE_TO_EVEN` (D55); a call of any other function states
none. -/
def Polars.stated : Functions.Ctor → String → List Behaviour
  | .un .froundEven, "rounding" => ["TIE_TO_EVEN"]
  | _, _ => []

-- Each ask is a behaviour Polars gives when asked, and the reference's for the call,
-- at what the call states (M2): the table and the rendering agree.
#guard Polars.asks.all fun (c, o, b) => match Functions.rowOf c with
  | some r => Profile.polars.table.allows r.group o [b] == [b] &&
      Profile.reference.table.allows r.group o (Polars.stated c o) == [b]
  | none => false

/-- `Polars.asks` for Python: each function's name as the templates write it. -/
def Lowering.polarsAsksJson : Lean.Json :=
  Lean.Json.arr (Polars.asks.toArray.map fun (c, o, b) => Lean.Json.mkObj [
    ("fn", Lean.Json.str (match c with
      | .un f => LoweringExport.unName f | .bin f => LoweringExport.binName f | _ => "")),
    ("option", Lean.Json.str o), ("behaviour", Lean.Json.str b)])

/-- Polars's named renderings (ruling 314): what `sverify_polars.expr` writes
for these native entries as a composition of Polars's expressions over the
call's own arguments, tested against the reference in
`engines/polars/tests/test_polars_renderings.py` (#2824). -/
def Lowering.polarsRenderings : List Rendering :=
  let test := "engines/polars/tests/test_polars_renderings.py"
  [ { construct := "BinFn.greatest", hook := "pick", facts := ["polars-min-max-nan"], test },
    { construct := "BinFn.least", hook := "pick", facts := ["polars-min-max-nan"], test },
    { construct := "BinFn.ipow", hook := "_ipow", facts := ["polars-int-pow-exponent"], test },
    { construct := "UnFn.regexExtract", hook := "regex_rewrite", facts := ["polars-regex"], test },
    { construct := "UnFn.regexReplace", hook := "regex_rewrite, rust_replacement",
      facts := ["polars-regex"], test },
    { construct := "UnFn.replace", hook := "replace", facts := ["polars-string-natives"], test },
    { construct := "BinFn.trim", hook := "string", facts := ["polars-trim"], test },
    { construct := "UnFn.reverse", hook := "reverse_chars", facts := ["polars-reverse"], test },
    { construct := "UnFn.ascii", hook := "first_code_point",
      facts := ["polars-string-functions-missing"], test },
    { construct := "BinFn.strRepeat", hook := "string",
      facts := ["polars-string-functions-missing"], test },
    { construct := "UnFn.bucket", hook := "date_bin", facts := ["polars-date-parts"], test },
    -- A double cast to a decimal: the lowering refuses it (`ftod`'s generated entry would
    -- rest on Polars's half-to-even product, ruling 278), and the run path writes the
    -- reference's half away from zero (P11, ruling 369).
    { construct := "UnFn.ftod", hook := "double_to_decimal", facts := ["polars-decimal-casts"],
      test := "engines/polars/tests/test_polars_decimal.py" },
    -- Named exceptions (ruling 369, R2): aggregates the writer composes from a sort and a rank,
    -- which a plan's reads cannot label without demoting `MIN` and `MAX` of the group.
    { construct := "quantile_disc", hook := "qdisc", exception := true,
      facts := ["polars-quantile", "polars-nan-order"],
      test := "python/tests/test_quantile_mode.py" },
    { construct := "mode", hook := "mode", exception := true,
      facts := ["polars-mode", "polars-min-max-nan"],
      test := "python/tests/test_quantile_mode.py" } ]

/-- The refused constructs a rendering stands for: those where Polars's profile states its
own function (`UnFn.polarsTmpl`), which the run path does not call. -/
def Lowering.polarsStated (c : String) : Bool :=
  c == "UnFn.ftod" && (UnFn.polarsTmpl (.ftod 0)).isSome

#guard Rendering.onNative Lowering.polarsRenderings polarsOn.coverage Lowering.polarsStated

end Substrait

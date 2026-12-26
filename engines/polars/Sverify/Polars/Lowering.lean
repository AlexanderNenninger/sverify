import Sverify.Engines.Families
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

/-- Why Polars's lowering has no entry for a function (`LoweredEntry.refusals`). -/
def Lowering.polarsRefusals : List (Functions.Ctor × String) :=
  [(.bin .fmod, "Polars's % of doubles floors the quotient and rounds twice, where fmod is exact \
    (polars-double-modulus)")]

/-- Polars's named renderings (ruling 314): what `sverify_polars.expr` writes
for these native entries as a composition of Polars's expressions over the
call's own arguments, tested against the reference in
`engines/polars/tests/test_polars_renderings.py` (#2824). -/
def Lowering.polarsRenderings : List Rendering :=
  let test := "engines/polars/tests/test_polars_renderings.py"
  let measured := "python/tests/test_composed_measures.py"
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
    { construct := "UnFn.neg", hook := "narrow", facts := ["polars-composed-functions"],
      test },
    -- A check the writer holds beside the engine's own call (ruling 576, C).
    { construct := "UnFn.ftoi", hook := "ftoi", facts := ["polars-composed-functions"],
      test },
    { construct := "UnFn.dtrunc", hook := "narrow_int", facts := ["polars-composed-functions"],
      test },
    { construct := "UnFn.narrow", hook := "narrow_int", facts := ["polars-composed-functions"],
      test },
    { construct := "UnFn.wrap", hook := "narrow_int", facts := ["polars-composed-functions"],
      test },
    { construct := "UnFn.upper", hook := "case_only", facts := ["polars-composed-functions"],
      test },
    { construct := "UnFn.lower", hook := "case_only", facts := ["polars-composed-functions"],
      test },
    { construct := "UnFn.asTime", hook := "as_time", facts := ["polars-composed-functions"],
      test },
    { construct := "UnFn.dateTime", hook := "date_time", facts := ["polars-composed-functions"],
      test },
    { construct := "UnFn.strftime", hook := "ts_only", facts := ["polars-composed-functions"],
      test },
    { construct := "UnFn.ftoiOrNull", hook := "try_cast", facts := ["polars-cast-double-to-int"],
      test },
    { construct := "UnFn.narrowOrNull", hook := "try_cast", facts := ["polars-cast-int"],
      test },
    { construct := "UnFn.regexMatch", hook := "regex_match, ascii_only",
      facts := ["polars-composed-functions"],
      test },
    { construct := "BinFn.ilike", hook := "like_regex, ascii_only",
      facts := ["polars-composed-functions"],
      test },
    { construct := "UnFn.datePart", hook := "date_part", facts := ["polars-composed-functions"],
      test },
    { construct := "UnFn.dateTrunc", hook := "date_trunc, time_trunc",
      facts := ["polars-composed-functions"],
      test },
    { construct := "UnFn.toDate", hook := "to_date", facts := ["polars-composed-functions"],
      test },
    { construct := "UnFn.dayPart", hook := "day_part", facts := ["polars-composed-functions"],
      test },
    { construct := "UnFn.dayTrunc", hook := "trunc_days", facts := ["polars-composed-functions"],
      test },
    { construct := "UnFn.addMonths", hook := "add_months", facts := ["polars-composed-functions"],
      test },
    { construct := "UnFn.timeOfDay", hook := "time_of_day, time_add", facts := ["polars-int-to-time"],
      test },
    { construct := "BinFn.dateAdd", hook := "date_add", facts := ["polars-composed-functions"],
      test },
    { construct := "BinFn.dateDiff", hook := "date_diff", facts := ["polars-date-days"],
      test },
    { construct := "BinFn.add", hook := "narrow", facts := ["polars-composed-functions"],
      test, operands := [.timestamp] },
    { construct := "BinFn.sub", hook := "narrow", facts := ["polars-composed-functions"],
      test, operands := [.timestamp] },
    { construct := "UnFn.decimal", hook := "fit_decimal", facts := ["polars-composed-functions"],
      test },
    { construct := "UnFn.dwiden", hook := "fit_decimal", facts := ["polars-composed-functions"],
      test },
    { construct := "BinFn.dadd", hook := "fit_decimal", facts := ["polars-composed-functions"],
      test },
    { construct := "BinFn.dsub", hook := "fit_decimal", facts := ["polars-composed-functions"],
      test },
    { construct := "BinFn.ddiv", hook := "decimal_div", facts := ["polars-decimal-arith"],
      test },
    { construct := "BinFn.pair", hook := "pair_measure", facts := ["polars-composed-functions"],
      test },
    -- Of a literal pattern; a pattern from a column is refused.
    { construct := "BinFn.like", hook := "like_regex", facts := ["polars-regex"],
      test := "engines/polars/tests/test_polars_natives.py" },
    { construct := "HoFn.anyMatch", hook := "higher_order", facts := ["polars-list-any-null"], test },
    { construct := "HoFn.allMatch", hook := "higher_order", facts := ["polars-list-any-null"], test },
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
      test := "python/tests/test_quantile_mode.py" },
    -- `=` and `<` of doubles take one zero and one NaN for each.
    { construct := "BinFn.eq", hook := "compared_double",
      facts := ["polars-nan-equality", "polars-zero-order"], test, operands := [.double] },
    { construct := "BinFn.lt", hook := "compared_double",
      facts := ["polars-nan-order", "polars-zero-order"], test, operands := [.double] },
    -- Aggregates and window functions, which the lowering has no entry for.
    { construct := "AggFn.collect", hook := "result", facts := ["polars-collect-empty"],
      test := measured },
    { construct := "AggFn.pick", hook := "result", facts := ["polars-first-last"],
      test := measured },
    { construct := "AggFn.concat", hook := "result", facts := ["polars-first-last"],
      test := measured },
    { construct := "AggFn.bit", hook := "sum_empty_null", facts := ["polars-composed-measures"],
      test := measured },
    { construct := "AggFn.max", hook := "max_nan_greatest", facts := ["polars-min-max-nan"],
      test := measured, operands := [.double] },
    { construct := "WinFn.rowNumber", hook := "row_number", facts := ["polars-composed-measures"],
      test := measured },
    { construct := "WinFn.rank", hook := "window_value", facts := ["polars-rank"],
      test := measured },
    { construct := "WinFn.denseRank", hook := "window_value", facts := ["polars-rank"],
      test := measured },
    { construct := "WinFn.percentRank", hook := "window_value", facts := ["polars-rank"],
      test := measured },
    { construct := "WinFn.cumeDist", hook := "window_value", facts := ["polars-rank"],
      test := measured },
    { construct := "WinFn.ntile", hook := "window_value", facts := ["polars-rank"],
      test := measured },
    { construct := "WinFn.agg", hook := "window_value", facts := ["polars-window-agg"],
      test := measured },
    { construct := "WinFn.firstValue", hook := "window_value", facts := ["polars-window-values"],
      test := measured },
    { construct := "WinFn.lastValue", hook := "window_value", facts := ["polars-window-values"],
      test := measured },
    { construct := "WinFn.nthValue", hook := "window_value", facts := ["polars-window-values"],
      test := measured },
    { construct := "HoFn.filter", hook := "higher_order", facts := ["polars-list-any-null"],
      test := "python/tests/test_lambdas.py" },
    { construct := "Measure.filter", hook := "kept_values", facts := ["polars-filter-argument"],
      test := measured },
    { construct := "Measure.distinct", hook := "distinct_values", facts := ["polars-composed-measures"],
      test := measured },
    { construct := "Measure.countDistinct", hook := "distinct_values", facts := ["polars-composed-measures"],
      test := measured } ]

/-- The refused constructs a rendering stands for: those where Polars's profile states its
own function (`UnFn.polarsTmpl`), which the run path does not call. -/
def Lowering.polarsStated (c : String) : Bool :=
  c == "UnFn.ftod" && (UnFn.polarsTmpl (.ftod 1 0)).isSome

/-- The constructs `sverify_polars.expr` writes as Polars's own call or operator: one of them, with no
branch, no check that raises and no cast that can change a value or raise. -/
def Lowering.polarsOwn : List String :=
  ["UnFn.not", "UnFn.isNull", "UnFn.itof", "UnFn.fneg", "UnFn.ffloor", "UnFn.fceil", "UnFn.fround",
   "UnFn.froundEven", "UnFn.froundTo", "UnFn.itos", "UnFn.dtext", "UnFn.dtextFull", "UnFn.widen",
   "UnFn.atUtc", "UnFn.length", "UnFn.fmath", "UnFn.dkind", "UnFn.dtof", "UnFn.structField",
   "UnFn.listElement", "UnFn.cardinality", "UnFn.raise", "UnFn.isNum", "UnFn.approx", "BinFn.add",
   "BinFn.sub", "BinFn.mul", "BinFn.eq", "BinFn.lt", "BinFn.and", "BinFn.or", "BinFn.fadd",
   "BinFn.fsub", "BinFn.fmul", "BinFn.fdiv", "BinFn.fdivIeee", "BinFn.fpow", "BinFn.concat",
   "BinFn.startsWith", "BinFn.endsWith", "BinFn.fatan2", "BinFn.flogb", "BinFn.listFn",
   "AggFn.count", "AggFn.sum", "AggFn.min", "AggFn.max", "WinFn.lag", "WinFn.lead", "HoFn.transform"]

/-- The native constructs the Polars writer refuses. -/
def Lowering.polarsUnwritten : List String :=
  ["UnFn.md5", "UnFn.sha256", "UnFn.epochUs", "UnFn.fit", "UnFn.bbox", "UnFn.flatten",
   "BinFn.levenshtein", "BinFn.bbox2", "AggFn.bbox"]

/-- The aggregates whose composition or check a row of `Profile.polars` states, or a named exception
(`quantile_disc`, `mode`). -/
def Lowering.polarsJudged : List String :=
  ["AggFn.fsum", "AggFn.avg", "AggFn.iavg", "AggFn.var", "AggFn.cov", "AggFn.corr",
   "AggFn.quantile", "AggFn.mode"]

#guard Rendering.onNative Lowering.polarsRenderings polarsOn.coverage Lowering.polarsStated
#guard Rendering.partition Lowering.polarsRenderings Lowering.polarsOwn Lowering.polarsUnwritten
  Lowering.polarsJudged polarsOn.coverage

/-! ## The entries with a parameter, as cases (#5013) -/

/-- Polars's slice of the length `h`. -/
def Polars.sliceH (h : Hole) (s o : Template) : Template := .substr h true s o

/-- `Polars.substrWrapT (some n)` for `n ≥ 1`. -/
def Polars.substrWrapH : Template :=
  .ifThen (.expr substrOut) (.expr substrRaise)
    (.ifThen (.expr (.bin .lt (.field 1) (.lit (.int 0)))) (sliceH .p (.expr (.field 0)) (.expr (.field 1)))
      (.ifThen (.expr (.bin .eq (.field 1) (.lit (.int 0))))
        (sliceH { plus := -1 } (.expr (.field 0)) (.expr (.lit (.int 0))))
        (.ifThen (.expr (.un (.isNum .int) (.field 1)))
          (sliceH .p (.expr (.field 0)) (.expr (.bin .dsub (.field 1) (.lit (.int 1)))))
          (.expr (.lit .null)))))

/-- `Polars.padCount k`. -/
def Polars.padCountH : Template :=
  .ifThen (.expr (.un .not (.bin .lt (.field 1) (.lit (.int 1))))) (.expr (.lit (.int 0)))
    (.ifThen (.un .not (.bin .lt (.hole { neg := true, plus := 1 }) (.expr (.field 1)))) (.expr (.lit (.int 0)))
      (.expr (.bin .dsub (.lit (.int 1)) (.field 1))))

/-- `Polars.substrLeftT (some k)`. -/
def Polars.substrLeftH : Template :=
  .ifThen (.expr substrOut) (.expr substrRaise)
    (.ifThen (.expr (.un .not (.bin .lt (.field 1) (.lit (.int 1)))))
      (sliceH .p (.expr (.field 0)) (.expr (.bin .dsub (.field 1) (.lit (.int 1)))))
      (.ifThen (.un .not (.bin .lt (.hole { neg := true, plus := 1 }) (.expr (.field 1))))
        (.expr (sliceE (some 0) (.field 0) (.field 1)))
        (.ifThen (.expr (.un (.isNum .int) (.field 1)))
          (.bin (.substr none true)
            (sliceH .p (.bin .concat (.bin .strRepeat (.expr (.lit (.str "x"))) padCountH) (.expr (.field 0)))
              (.expr (.lit (.int 0))))
            padCountH)
          (.expr (.lit .null)))))

omit [Boxes.Ambient] in
theorem Polars.substrWrapH_fill {n : Nat} (h : 1 ≤ n) :
    substrWrapH.fill n = substrWrapT (some n) := by
  have h1 : ((n : Int) + -1).toNat = n - 1 := by omega
  simp [substrWrapH, sliceH, Template.fill, Hole.at, Hole.p, substrWrapT, sliceE, h1]

omit [Boxes.Ambient] in
theorem Polars.substrLeftH_fill (n : Nat) : substrLeftH.fill n = substrLeftT (some n) := by
  simp [substrLeftH, padCountH, sliceH, Template.fill, Hole.at, Hole.p, substrLeftT, padCount, sliceE]

/-- `round(x, d)`: Polars's own, from 0 to `Polars.roundDigitsMax` digits. -/
def Polars.froundToFamily : Family :=
  { fn := "Substrait.UnFn.froundTo",
    cases := [⟨.range 0 (some Polars.roundDigitsMax), .native true false⟩] }

/-- A decimal cast to a smaller scale, by the digits it drops. -/
def Polars.droundFamily : Family :=
  { fn := "Substrait.UnFn.dround",
    cases := (List.range (Family.maxScale + 1)).map fun (k : Nat) =>
      ⟨.range k (some k), .template (.expr (Polars.droundAwayT k)) true false⟩ }

/-- `substring` with `negative_start` = `WRAP_FROM_END`, by its length. Lean's `0 - 1` is 0 for a
natural number, so the length 0 is a case of its own. -/
def Polars.substrWrapFamily : Family :=
  { fn := "Substrait.BinFn.substr", wrap := some true, cases := [
      ⟨.absent, .template (.expr (Polars.substrWrapT none)) true false⟩,
      ⟨.range 0 (some 0), .template (.expr (Polars.substrWrapT (some 0))) true false⟩,
      ⟨.range 1 (some (2 ^ 32 - 1)), .template Polars.substrWrapH true false⟩] }

/-- `substring` with `negative_start` = `LEFT_OF_BEGINNING`, by its length. -/
def Polars.substrLeftFamily : Family :=
  { fn := "Substrait.BinFn.substr", wrap := some false, cases := [
      ⟨.absent, .template (.expr (Polars.substrLeftT none)) true false⟩,
      ⟨.range 0 (some (2 ^ 31)), .template Polars.substrLeftH true false⟩] }

/-- **Polars's functions with a parameter**: those above, a double cast to a decimal, which the
lowering refuses, and every other as Polars's own. -/
def Lowering.polarsFamilies : List Family := Family.all [
  Polars.froundToFamily, Polars.droundFamily,
  { fn := "Substrait.UnFn.ftod", cases := [⟨.any, .refused
    "Polars rounds the product half to even, the model half away from zero (polars-decimal-casts)"⟩] },
  Polars.substrWrapFamily, Polars.substrLeftFamily]

#guard Lowering.polarsFamilies.all Family.wf

omit [Boxes.Ambient] in
theorem Polars.froundToFamily_entryAt (d : Int) (e : Expr) :
    Polars.froundToFamily.entryAt e (some d) =
      if 0 ≤ d ∧ d ≤ Polars.roundDigitsMax then some (e, true, false) else none := by
  by_cases h : 0 ≤ d ∧ d ≤ Polars.roundDigitsMax <;>
    simp [Family.entryAt, Polars.froundToFamily, Values.has, h]

omit [Boxes.Ambient] in
theorem Polars.droundFamily_entryAt : ∀ k < Family.maxScale + 1,
    Polars.droundFamily.entryAt (.un (.dround k) (.field 0)) (some (k : Int)) =
      some (Polars.droundAwayT k, true, false) := by
  decide +kernel

omit [Boxes.Ambient] in
theorem Values.range_has {lo hi : Int} {n : Nat} (h : lo ≤ n) :
    (Values.range lo (some hi)).has (some (n : Int)) = decide ((n : Int) ≤ hi) := by
  simp only [Values.has, Option.any_some, Option.all_some, h, decide_true, Bool.true_and]

omit [Boxes.Ambient] in
/-- Stated of any bound `M`: at `Text.substrMax` itself the kernel would evaluate `2³²`. -/
theorem Polars.inRange_zero (n : Nat) (M : Int) (h0 : -M ≤ 0) (h1 : 0 < M) :
    (decide (-M ≤ 0) && decide ((0 : Int) < M) && (some n).all fun n => decide ((n : Int) < M)) = true ↔
      (n : Int) < M := by
  simp [h0, h1]

omit [Boxes.Ambient] in
/-- A length within `Text.substrInRange` at the start 0. -/
theorem Polars.substrInRange_zero (n : Nat) :
    Text.substrInRange 0 (some n) = true ↔ (n : Int) ≤ 2 ^ 32 - 1 := by
  have h : Text.substrInRange 0 (some n) = true ↔ (n : Int) < Text.substrMax :=
    Polars.inRange_zero n _ (by unfold Text.substrMax; omega) (by unfold Text.substrMax; omega)
  rw [h]; unfold Text.substrMax; omega

omit [Boxes.Ambient] in
theorem Polars.substrWrapFamily_entryAt (n : Option Nat) (e : Expr) :
    Polars.substrWrapFamily.entryAt e (n.map Int.ofNat) =
      if Text.substrInRange 0 n = true ∧ Text.substrInRange 0 (n.map (· - 1)) = true then
        some (Polars.substrWrapT n, true, false) else none := by
  rcases n with _ | n
  · rfl
  rcases Nat.eq_zero_or_pos n with rfl | hn
  · rfl
  have ha : Values.absent.has (some (n : Int)) = false := rfl
  have h0 : (Values.range 0 (some 0)).has (some (n : Int)) = false := by
    rw [Values.range_has (Int.natCast_nonneg n), decide_eq_false_iff_not]; omega
  have h1 := Values.range_has (lo := 1) (hi := 2 ^ 32 - 1) (n := n) (by omega)
  have hr : (Text.substrInRange 0 (some n) = true ∧ Text.substrInRange 0 (some (n - 1)) = true) ↔
      (n : Int) ≤ 2 ^ 32 - 1 := by
    rw [Polars.substrInRange_zero, Polars.substrInRange_zero]; omega
  simp only [Option.map_some, Int.ofNat_eq_natCast, hr, Family.entryAt, Polars.substrWrapFamily,
    List.find?, ha, h0, h1]
  by_cases h : (n : Int) ≤ 2 ^ 32 - 1
  · simp only [h, decide_true, ↓reduceIte, Option.getD_some, Polars.substrWrapH_fill hn]
  · simp only [h, decide_false, ↓reduceIte]

omit [Boxes.Ambient] in
theorem Polars.substrLeftFamily_entryAt (n : Option Nat) (e : Expr) :
    Polars.substrLeftFamily.entryAt e (n.map Int.ofNat) =
      if Text.substrInRange 0 n = true ∧ n.all (· ≤ 2 ^ 31) = true then
        some (Polars.substrLeftT n, true, false) else none := by
  rcases n with _ | n
  · rfl
  have ha : Values.absent.has (some (n : Int)) = false := rfl
  have h1 := Values.range_has (hi := 2 ^ 31) (Int.natCast_nonneg n)
  have hr : (Text.substrInRange 0 (some n) = true ∧ (some n).all (· ≤ 2 ^ 31) = true) ↔
      (n : Int) ≤ 2 ^ 31 := by
    rw [Polars.substrInRange_zero, Option.all_some, decide_eq_true_eq]; omega
  simp only [Option.map_some, Int.ofNat_eq_natCast, hr, Family.entryAt, Polars.substrLeftFamily,
    List.find?, ha, h1]
  by_cases h : (n : Int) ≤ 2 ^ 31
  · simp only [h, decide_true, ↓reduceIte, Option.getD_some, Polars.substrLeftH_fill]
  · simp only [h, decide_false, ↓reduceIte]

/-- **The families are the entries of Polars's lowering** (`Family.Of`). -/
theorem Lowering.polars_families : Family.Of Lowering.polarsFamilies Lowering.polars where
  un f t hk h := by
    cases f <;> simp only [Family.un, UnFn.family?, Option.map_none, Option.map_some, reduceCtorEq] at h <;>
      cases h
    all_goals first | rfl | skip
    case froundTo.refl d =>
      refine Eq.trans ?_ (Polars.froundToFamily_entryAt d _).symm
      show (Polars.froundToEntry d).map (fun e => (e.tmpl, e.exact, e.onDbl)) = _
      unfold Polars.froundToEntry
      split <;> rfl
    case dround.refl k =>
      exact (Polars.droundFamily_entryAt k (Nat.lt_succ_of_le (hk k (.inr rfl)))).symm
  bin f t h := by
    cases f <;> simp only [Family.bin, BinFn.family?, Option.map_none, Option.map_some, reduceCtorEq] at h <;>
      cases h
    all_goals first | rfl | skip
    case substr.refl n w =>
      cases w
      · refine Eq.trans ?_ (Polars.substrLeftFamily_entryAt n _).symm
        show (Polars.substrEntry n false).map (fun e => (e.tmpl, e.exact, e.onDbl)) = _
        simp only [Polars.substrEntry]
        split <;> rfl
      · refine Eq.trans ?_ (Polars.substrWrapFamily_entryAt n _).symm
        show (Polars.substrEntry n true).map (fun e => (e.tmpl, e.exact, e.onDbl)) = _
        simp only [Polars.substrEntry]
        split <;> rfl

end Substrait

import Sverify.Core.Value
import Sverify.Core.Conversions
import Sverify.Core.Text
import Sverify.Core.Time
import Sverify.Core.Numeric
import Sverify.Core.FloatArith
import Sverify.Core.BlackBox

/-!
# Scalar expressions

Models a fragment of Substrait's `Expression` message:

* `Literal`                      → `Expr.lit`
* `FieldReference` (struct field) → `Expr.field`
* `ScalarFunction`               → `Expr.un` / `Expr.bin` (fixed arity)
* `IfThen`                       → `Expr.ifThen`

Boolean connectives use SQL three-valued logic (Kleene logic), which is what
the Substrait standard extensions (`functions_boolean.yaml`) specify.

Doubles are integer *codes* (see `core/Sverify/Core/Float.lean`), so they share
`Value.int` and the integer comparisons. Float arithmetic has its own
operators (`fadd`, …), the exact result rounded once (D31,
`core/Sverify/Core/FloatArith.lean`); rounding a double to an
integer is exact (see `core/Sverify/Core/Rounding.lean`).

Integer division and remainder truncate toward zero unless the plan asks
for `division_type` = `FLOOR`. Where
an operation raises an error (division by zero, a cast out of range, a domain
error, …) the value here is `null`; `analysis/Sverify/Analysis/Safety.lean` says when
that happens.

String functions are in `core/Sverify/Core/Text.lean` (`UPPER`, `LOWER` and
regular expressions are black boxes there); timestamps are microseconds and dates
days; `date_part`, `date_trunc` and month arithmetic are in
`core/Sverify/Core/Time.lean`. Elementary functions of doubles and bitwise
operations are in `core/Sverify/Core/Numeric.lean`.
-/

namespace Substrait
variable [Boxes.Ambient]

/-- Substrait's `overflow` option, where a plan asks for it (#241): `SILENT`
wraps around at the declared width, `SATURATE` clamps to it. `ERROR`, what a
plan that omits the option means, is the arithmetic itself (#202). -/
inductive OverflowMode where
  | silent | saturate
  deriving Repr, DecidableEq, Inhabited

/-- A declared integer width: `i8`, `i16`, `i32` or `i64`. -/
inductive IntWidth where
  | i8 | i16 | i32 | i64
  deriving Repr, DecidableEq, Inhabited

/-- The option's name in Substrait. -/
def OverflowMode.name : OverflowMode → String
  | .silent => "SILENT" | .saturate => "SATURATE"

def IntWidth.bits : IntWidth → Nat
  | .i8 => 8 | .i16 => 16 | .i32 => 32 | .i64 => 64

/-- The width of `n` bits (`i64` from 33 up). -/
def IntWidth.ofBits (n : Nat) : IntWidth :=
  if n ≤ 8 then .i8 else if n ≤ 16 then .i16 else if n ≤ 32 then .i32 else .i64

/-- `2^(bits - 1)`, the size of the width's negative half, as a numeral (so
that the lowering's proofs compute with it, #241). -/
def IntWidth.half : IntWidth → Int
  | .i8 => 128 | .i16 => 32768 | .i32 => 2147483648 | .i64 => 9223372036854775808

/-- `2^bits`, the number of integers of the width. -/
def IntWidth.modulus : IntWidth → Int
  | .i8 => 256 | .i16 => 65536 | .i32 => 4294967296 | .i64 => 18446744073709551616

/-- The smallest and the largest integer of the width. -/
def IntWidth.lo : IntWidth → Int
  | .i8 => -128 | .i16 => -32768 | .i32 => -2147483648 | .i64 => -9223372036854775808
def IntWidth.hi : IntWidth → Int
  | .i8 => 127 | .i16 => 32767 | .i32 => 2147483647 | .i64 => 9223372036854775807

omit [Boxes.Ambient] in
theorem IntWidth.half_eq (w : IntWidth) : w.half = 2 ^ (w.bits - 1) := by cases w <;> rfl
omit [Boxes.Ambient] in
theorem IntWidth.modulus_eq (w : IntWidth) : w.modulus = 2 ^ w.bits := by cases w <;> rfl
omit [Boxes.Ambient] in
theorem IntWidth.lo_eq (w : IntWidth) : w.lo = -w.half := by cases w <;> rfl
omit [Boxes.Ambient] in
theorem IntWidth.hi_eq (w : IntWidth) : w.hi = w.half - 1 := by cases w <;> rfl

/-- An exact integer brought to the width: wrapped around (two's complement)
or clamped. -/
def IntWidth.fit (w : IntWidth) : OverflowMode → Int → Int
  | .silent, i => (i + w.half) % w.modulus - w.half
  | .saturate, i => if i < w.lo then w.lo else if w.hi < i then w.hi else i

inductive UnFn where
  | not | isNull | neg
  /-- Integer to double (`CAST(x AS DOUBLE)`). -/
  | itof
  /-- Negation of a double. -/
  | fneg
  /-- `FLOOR`, `CEIL` and `ROUND` of a double, as a double. -/
  | ffloor | fceil | fround
  /-- `ROUND(x, 0, rounding: TIE_TO_EVEN)` of a double: halves to the even integer (D55). -/
  | froundEven
  /-- `ROUND(x, d)` of a double for `d ≠ 0`, computed with native floats. -/
  | froundTo (d : Int)
  /-- `CAST(x AS BIGINT)` of a double: truncation toward zero. -/
  | ftoi
  /-- `CAST(x AS INT)` of an integer to `bits` bits (32, or 16 for `SMALLINT`
  and 8 for `TINYINT`): the value itself, or `NULL` where it does not fit,
  which raises (`badCast` in `Safety.lean`; duckdb-int-narrow,
  polars-cast-int, spark-cast-int-narrow). -/
  | narrow (bits : Nat)
  /-- `TRY_CAST(x AS BIGINT)` of a double (#58): `ftoi`, or `NULL` where that
  fails (NaN, `±∞`, outside 64 bits), which is then no error. -/
  | ftoiOrNull
  /-- `TRY_CAST(x AS INT)` of an integer to `bits` bits (#58): `narrow`, whose
  `NULL` where the value does not fit is then no error. -/
  | narrowOrNull (bits : Nat)
  /-- Integer arithmetic at `bits` bits (`INT`, `SMALLINT`, `TINYINT`): the
  value itself, like 64-bit arithmetic. Where it does not fit it raises
  (`wraps` in `Safety.lean`; duckdb-int-narrow, spark-int-arith). The
  `overflow` option opens wrapping around (polars-int-arith). -/
  | wrap (bits : Nat)
  /-- `CAST(x AS VARCHAR)` of an integer. -/
  | itos
  /-- `CAST(x AS VARCHAR)` of a `DECIMAL(p, s)` with `s < p` (D72, #346): `decText` of its
  unscaled integer at its scale, exact and total. -/
  | dtext
  /-- `CAST(x AS VARCHAR)` of a `DECIMAL(p, p)`: `dtext`'s text (`0.500`, `UnFn.apply_dtextFull`).
  An engine that prints a `DECIMAL(p, p)` without its integer part widens it first
  (`dwiden`, D72). -/
  | dtextFull
  /-- A decimal of precision `p`, written at precision `p + 1`: the same value, as `widen` is for
  a `FLOAT`. It marks where a written plan widens (D72). -/
  | dwiden
  /-- `CAST(x AS DOUBLE)` of a `FLOAT` (fp32): the same value, which a double
  holds exactly; it marks where a 32-bit double becomes a 64-bit one (#208). -/
  | widen
  /-- The conversion between a timestamp and an instant at UTC (D53, #1725):
  `true` reads a naive timestamp as the instant at that wall clock in UTC, `false`
  gives the naive timestamp of an instant's UTC wall clock. It computes nothing:
  the microseconds are the same, NULL stays NULL. It marks where the kind changes,
  as `widen` marks 32 to 64 bits. -/
  | atUtc (instant : Bool)
  /-- `UPPER`, `LOWER` (black boxes) and `CHARACTER_LENGTH` of a string. -/
  | upper | lower | length
  /-- `reverse(s)` and `ascii(s)` (the first code point, `0` for `''`). -/
  | reverse | ascii
  /-- `replace(s, p, r)` for a constant pattern `p` and replacement `r`. -/
  | replace (p r : String)
  /-- `array_length(regexp_match(s, p))` for a constant pattern `p` (a black box):
  `NULL` if `p` does not match. -/
  | regexMatch (p : String)
  /-- `regexp_extract(s, p, g)` for a constant pattern `p` (a black box): `''`
  where `p` does not match. -/
  | regexExtract (p : String) (g : Nat)
  /-- `regexp_replace(s, p, r)` for a constant pattern `p` and replacement `r`
  (a black box): the first match, or every match if `global` (the `'g'` flag). -/
  | regexReplace (p r : String) (global : Bool)
  /-- `md5(s)` and `sha256(s)`: lowercase hex digests (black boxes). -/
  | md5 | sha256
  /-- `date_part(p, ts)`: `NULL` outside the years ±262142. -/
  | datePart (p : Time.DatePart)
  /-- `date_trunc(u, ts)`. -/
  | dateTrunc (u : Time.TimeUnit)
  /-- `CAST(ts AS DATE)`: days since 1970-01-01, rounding down. -/
  | toDate
  /-- `date_part(p, d)` of a DATE (days): the part of its midnight. -/
  | dayPart (p : Time.DatePart)
  /-- `date_trunc(u, d)` of a DATE, as a DATE. -/
  | dayTrunc (u : Time.TimeUnit)
  /-- `x + INTERVAL 'm' MONTH` of a DATE, or of a timestamp (`time`): the same
  day of the month, clamped to the month's end (`Time.addMonths`). -/
  | addMonths (m : Int) (time : Bool)
  /-- `CAST(ts AS TIME)`: the time of day, in microseconds since midnight. -/
  | timeOfDay
  /-- `CAST(n AS TIMESTAMP)` of microseconds since 1970-01-01: the same number. -/
  | asTime
  /-- `CAST(d AS TIMESTAMP)` of a DATE (#807): its midnight, `d · 86400 · 10⁶`
  microseconds. -/
  | dateTime
  /-- `epoch_us(ts)`, the microseconds since 1970-01-01 of a timestamp (#809):
  the same number, as a `BIGINT`. -/
  | epochUs
  /-- `strftime(ts, fmt)` for a format `Time.parseFormat` accepts. -/
  | strftime (fmt : String)
  /-- `date_bin(INTERVAL k, ts, origin)`: the start of `ts`'s `k`-microsecond
  bucket (`Time.bucket`). -/
  | bucket (k : Nat) (origin : Int)
  /-- `sqrt`, `ln`, `sin`, … of a double: `NULL` outside its domain. -/
  | fmath (f : FMath)
  /-- `DECIMAL(p, s)` (#27). A decimal is its unscaled integer (`12.34` at scale
  2 is `1234`), so this is the value itself: it gives the expression its kind,
  and a value of more than `p` digits is an overflow (`Safety.lean`). -/
  | decimal (p s : Nat)
  /-- `DECIMAL(p, s)` without the overflow check. The parser builds it in two
  uses. A quotient `a · 10ᵏ / b` (`Parse.decimalAvgs`, and `sverify_decimal_div`
  read back in `decimalCall`): the declared `p` must be at least `P + k`, where
  `P` is the numerator's precision by kind, or the summed argument's precision
  where the numerator is a `SUM` and the divisor the `COUNT` of the same values.
  `Parse.Rel.settleDivs` keeps `dkind` where that holds and reads the checked
  `decimal` otherwise, and `checkDecimalAvgWidth` holds the `AVG` to 38 digits (#1497). A comparison's
  side (`decimalCall`): the operand upscaled to the larger scale, whose precision
  nothing reads: evaluation takes only the scale (`UnFn.apply_dkind_precision`), as
  do `Kind.comparable` and the contract transfer. The model compares the exact
  values, and the writers do too (#1523, #1498). -/
  | dkind (p s : Nat)
  /-- A decimal brought to a scale `k` digits smaller: divided by `10ᵏ`,
  rounding half away from zero (`roundDiv10`). -/
  | dround (k : Nat)
  /-- A decimal to an integer: divided by `10ᵏ`, truncating toward zero. -/
  | dtrunc (k : Nat)
  /-- A double to a decimal of `p` digits at scale `s` (`FloatCode.toDecimal?`); `NULL` for
  NaN, ±∞ and a value past the `p` digits, where the cast fails (`Safety.lean`). -/
  | ftod (p s : Nat)
  /-- A decimal of scale `s` to a double, correctly rounded (`FloatCode.ofDecimal`). -/
  | dtof (s : Nat)
  /-- Field `i` of a struct (Substrait's `StructField` reference segment). A
  struct is the list of its fields (`docs/nested-values.md`); a NULL struct
  has NULL fields. -/
  | structField (i : Nat)
  /-- Element `off` of a list (Substrait's `ListElement` reference segment):
  zero-based, a negative offset counting from the end (`-1` is the last
  element), `NULL` out of range in either direction, without wrapping
  (`Value.listElement`, #94). -/
  | listElement (off : Int)
  /-- `cardinality(l)`: the number of elements, NULL ones included
  (`functions_list.yaml`). -/
  | cardinality
  /-- A guard (#185): always raises (`Issue.raised`), with the message `msg`
  and the value of its argument. Its value, which nobody sees, is `NULL`. -/
  | raise (msg : String)
  /-- `+`, `-`, `×` or negation with `overflow` = `SILENT` or `SATURATE`
  (#241), applied to the exact result (`BinFn.dadd`, `dsub`, `dmul`): wrapped
  around or clamped at the width. It leaves anything but an integer as it is. -/
  | fit (m : OverflowMode) (w : IntWidth)
  /-- `x` is a number of kind `k` (a shim's guard, #185, #923). The SQL
  printers write `x IS NOT NULL`, since in SQL a non-NULL operand of a
  function of numbers of kind `k` is one. -/
  | isNum (k : NumKind)
  /-- A scalar black box of one argument (`core/Sverify/Core/BlackBox.lean`, #325):
  the table's row `name`. -/
  | bbox (name : String)
  /-- `flatten(l)`: the elements of `l`'s lists, in order; a `NULL` inner
  list adds none, and a `NULL` `l` is `NULL` (#810). `list(x)` keeps
  `x`'s NULLs as `flatten(array_agg([x]))`. -/
  | flatten
  /-- A source mark (D52): the identity. It records that the source the plan
  was lifted from computes this value with a construct of its own, within
  `k · 2⁻⁵³` of it, relatively. No profile reads it; the checker's tolerance
  analysis does (`Epsilon.exprEps`). -/
  | approx (k : Nat)
  deriving Repr, DecidableEq

/-- The list functions of two arguments (#812). One `BinFn` constructor holds them all, so that
`BinFn.apply` gains one case. -/
inductive ListOp where
  /-- `list_prepend(x, l)`: `x` before the list's elements, NULL elements
  included; a `NULL` list is empty. A list of computed elements `[a, b]` is
  `list_prepend(a, list_prepend(b, []))`. -/
  | prepend
  /-- `list_concat(l, m)`: the elements of both; a `NULL` list is empty, so
  two `NULL`s give `[]` (#812). -/
  | concat
  /-- `list_contains(l, x)`: whether an element equals `x`, NULL elements
  equal to nothing; `NULL` for a `NULL` list or a `NULL` `x`. -/
  | contains
  /-- `list_position(l, x)`: the position, from 1, of the first element
  equal to `x`, a `NULL` `x` finding the first `NULL` element; `NULL` when
  none is, and for a `NULL` list (#812). -/
  | position
  deriving Repr, DecidableEq

inductive BinFn where
  | add | sub | mul | eq | lt | and | or
  /-- Double arithmetic, rounded like IEEE 754. -/
  | fadd | fsub | fmul | fdiv
  /-- `x / y` with `on_division_by_zero` = `IEEE` (D39): IEEE 754's quotient
  on the raw codes, by a zero `±∞` by the signs of both operands and NaN for
  `0 / 0`, so the divisor's zero sign counts. -/
  | fdivIeee
  /-- The remainder of doubles, C's `fmod` (`FloatCode.fmod`); by zero, an
  error (`Safety.lean`). -/
  | fmod
  /-- Integer division and remainder (truncating) and integer powers. -/
  | idiv | imod | ipow
  /-- `POWER` of doubles. -/
  | fpow
  /-- `s || t`, `strpos(s, t)`, `starts_with`, `ends_with` and `s LIKE p`. -/
  | concat | strpos | startsWith | endsWith | like
  /-- `substring(s FROM a [FOR n])` for a constant `n`; a negative start
  counts from the end (`wrap`, `Text.substrWrap`) or is left of the
  beginning (`Text.substr`). -/
  | substr (n : Option Nat) (wrap : Bool)
  /-- `btrim`, `ltrim` and `rtrim` of a string and a set of characters. -/
  | trim (left right : Bool)
  /-- `repeat(s, n)`: `''` for `n ≤ 0` (duckdb-repeat-nonpositive,
  spark-repeat-nonpositive). Beyond
  `Text.repeatMax` bytes it raises (`Text.repeatFits`), and its value there
  is `''`. -/
  | strRepeat
  /-- `s ILIKE p` (a black box) and `levenshtein(s, t)`. -/
  | ilike | levenshtein
  /-- `d + n` days of a DATE (`d + INTERVAL 'n' DAY`). -/
  | dateAdd
  /-- `d - e` of DATEs, in days. -/
  | dateDiff
  /-- `atan2(y, x)` and `logb(x, b)` of doubles: `NULL` outside their domain. -/
  | fatan2 | flogb
  /-- `&`, `|`, `^` and the shifts of integers (`BitOp`). -/
  | bit (op : BitOp)
  /-- Decimal arithmetic on unscaled integers (#27), exact. Engines compute it
  in 128 bits, so unlike `add`, `sub` and `mul` it does not wrap at 64;
  `UnFn.decimal` checks the precision. -/
  | dadd | dsub | dmul
  /-- `a / b` of decimals, rounded half away from zero (`roundDivInt?`), and
  `NULL` for `b = 0`: a decimal `AVG`'s sum by its count (#27). -/
  | ddiv
  /-- `a % b` of decimals at one scale (D62, #1941): the truncated remainder of
  the unscaled integers, so it takes the dividend's sign. `NULL` for `b = 0`,
  where the parser's division-by-zero check raises, as for `imod`. -/
  | dmod
  /-- sverify's own (ruling 286): the prefix of `s` before the leftmost `t`, or
  `s` where `t` does not occur (`Text.splitFirst`); `s` for an empty `t`. No
  frontend produces it: only a lowering's template writes it. -/
  | splitFirst
  /-- The two values as a list, `NULL` if either is: the argument of a
  two-argument aggregate (`COVAR_SAMP(x, y)`, #54), whose rows with a NULL
  are skipped. -/
  | pair
  /-- `GREATEST`/`LEAST` of two values, skipping `NULL`s: the other value if
  one is `NULL`, else the larger (smaller) by `lt`, the first on a tie or an
  undecided comparison. As one operation, not the conditional it equals
  (`apply_greatest`), so that `GREATEST(a, b, c, …)` is linear in its
  arguments: the conditional copies its first argument (#340). -/
  | greatest | least
  /-- A scalar black box of two arguments (`core/Sverify/Core/BlackBox.lean`, #325). -/
  | bbox2 (name : String)
  /-- A list function of two arguments (`ListOp`, #812). -/
  | listFn (op : ListOp)
  deriving Repr, DecidableEq

/-- Substrait's higher-order functions on lists (`functions_list.yaml`), which
take a lambda (#94). -/
inductive HoFn where
  /-- `any_match`: the predicate's results ORed in Kleene logic. -/
  | anyMatch
  /-- `all_match`: the predicate's results ANDed in Kleene logic. -/
  | allMatch
  /-- `transform`: the function applied to every element. -/
  | transform
  /-- `filter`: the elements the predicate is `TRUE` for. -/
  | filter
  deriving Repr, DecidableEq

inductive Expr where
  | lit (v : Value)
  | field (i : Nat)
  | un (f : UnFn) (a : Expr)
  | bin (f : BinFn) (a b : Expr)
  | ifThen (c t e : Expr)
  /-- `f(l, x -> body)`: a higher-order function of the list `l`. The lambda
  has lexical scope (D28): its body is evaluated on `x :: row`, so it reads
  its parameter as field 0 and the enclosing row's column `i` as field
  `i + 1`. A nested lambda's body reads its own parameter as 0, the outer
  parameter as 1 and the row from 2 (de Bruijn order), which keeps a body's
  meaning when columns are appended to the row (`Expr.eval_append`). -/
  | hof (f : HoFn) (l body : Expr)
  deriving Repr, DecidableEq

/-- Is `i` in `[lo, hi]`? Every range check of a type's values is one of
these; `Bound.within` is its abstraction. -/
def between (lo hi i : Int) : Bool := decide (lo ≤ i) && decide (i ≤ hi)

/-- Does `i` fit in a signed integer of `bits` bits? -/
def fitsBits (bits : Nat) : Int → Bool := between (-2 ^ (bits - 1)) (2 ^ (bits - 1) - 1)

/-- Does `i` fit in `p` decimal digits (`|i| < 10ᵖ`)? -/
def fitsDigits (p : Nat) : Int → Bool := between (1 - 10 ^ p) (10 ^ p - 1)

/-- `i / 10ᵏ`, rounded half away from zero: a decimal brought to a scale `k`
digits smaller (#27). -/
def roundDiv10 (k : Nat) (i : Int) : Int :=
  let q : Int := ((i.natAbs + 10 ^ k / 2) / 10 ^ k : Nat)
  if i < 0 then -q else q

#guard roundDiv10 1 1235 == 124 && roundDiv10 1 (-5) == -1 && roundDiv10 2 250 == 3
#guard roundDiv10 2 (-250) == -3 && roundDiv10 1 1234 == 123 && roundDiv10 0 (-7) == -7

/-- `a / b` rounded half away from zero, `none` for `b = 0`: a decimal
average (#27). -/
def roundDivInt? (a b : Int) : Option Int :=
  if b = 0 then none else
    let q : Int := ((2 * a.natAbs + b.natAbs) / (2 * b.natAbs) : Nat)
    some (if (a < 0) = (b < 0) then q else -q)

#guard roundDivInt? 20000 3 == some 6667 && roundDivInt? (-20000) 3 == some (-6667)
#guard roundDivInt? 5 2 == some 3 && roundDivInt? (-5) 2 == some (-3) && roundDivInt? 4 2 == some 2
#guard roundDivInt? 1 0 == none && roundDivInt? 0 7 == some 0

/-- Element `off` of `vs`: zero-based, from the end for a negative `off`,
`NULL` out of range (Substrait's `ListElement`). -/
def Value.listElement (off : Int) (vs : List Value) : Value :=
  let k := if off < 0 then vs.length + off else off
  if 0 ≤ k then vs.getD k.toNat .null else .null

#guard Value.listElement 1 [.int 1, .int 2, .int 3] == .int 2
#guard Value.listElement (-1) [.int 1, .int 2, .int 3] == .int 3
#guard Value.listElement 3 [.int 1, .int 2, .int 3] == .null
#guard Value.listElement (-4) [.int 1, .int 2, .int 3] == .null
#guard Value.listElement 0 [] == .null

/-- `flatten(l)` (#810). -/
def Value.flatten : Value → Value
  | .list vs => .list (vs.flatMap fun | .list ws => ws | _ => [])
  | _ => .null

/-- Is `v` a number of kind `k`? What `UnFn.isNum` tests. -/
def Value.isNum : NumKind → Value → Bool
  | .int, .int _ | .float, .float _ | .date, .date _ | .ts, .ts _ | .tod, .tod _ => true
  | .dec s, .dec t _ => s == t
  | _, _ => false

/-- The integer a decimal operation reads: an integer, or a decimal's
unscaled value (`Parse.decimalCall` brings both to one scale first). -/
@[simp] def Value.unscaled? : Value → Option Int
  | .int i | .dec _ i => some i
  | _ => none

/-- The text of the decimal `i / 10 ^ s` (D72): `-` for a negative value, the integer part with
at least one digit, then `.` and exactly `s` digits (none for `s = 0`). -/
def decText (s : Nat) (i : Int) : String :=
  let sign := if i < 0 then "-" else ""
  let a := i.natAbs
  if s = 0 then sign ++ toString a
  else
    let whole := a / 10 ^ s
    let frac := toString (a % 10 ^ s)
    sign ++ toString whole ++ "." ++
      "".pushn '0' (s - frac.length) ++ frac

def UnFn.apply : UnFn → Value → Value
  | .not, .bool b => .bool (!b)
  | .isNull, .null => .bool true
  | .isNull, _ => .bool false
  | .neg, .int i => .int (-i)
  | .itof, .int i => .float (FloatCode.ofInt i)
  -- IEEE 754's negation, on the raw value: `-(0.0)` is `-0.0` (D31: scalar
  -- functions run on raw values; `zero_sign` = `ONE_ZERO` canonicalises only
  -- at identity boundaries).
  | .fneg, .float k => .float (FloatCode.negI k)
  | .ffloor, .float c => .float (FloatCode.floor c)
  -- IEEE's zero (D75): a negative value that rounds to zero is `-0.0`.
  | .fceil, .float c => .float (FloatCode.ieeeZero c (FloatCode.ceil c))
  | .fround, .float c => .float (FloatCode.ieeeZero c (FloatCode.round c))
  | .froundEven, .float c => .float (FloatCode.ieeeZero c (FloatCode.roundEven c))
  | .froundTo d, .float c => .float (FloatCode.roundTo d c)
  -- Casts read one zero (D31): `CAST(-0.0 AS BIGINT)` is `0`.
  | .ftoi, .float c => match FloatCode.toInt? (FloatCode.canon c) with
    | some i => .int i
    | none => .null
  | .narrow n, .int i => if fitsBits n i then .int i else .null
  | .ftoiOrNull, .float c => match FloatCode.toInt? (FloatCode.canon c) with
    | some i => if fitsBits 64 i then .int i else .null
    | none => .null
  | .narrowOrNull n, .int i => if fitsBits n i then .int i else .null
  | .wrap _, v => v
  | .itos, .int i => .str (toString i)
  | .dtext, .dec s i | .dtextFull, .dec s i => .str (decText s i)
  | .dwiden, v => v
  | .widen, v => v
  | .atUtc _, v => v
  | .upper, .str s => .str (Text.upper s)
  | .lower, .str s => .str (Text.lower s)
  | .length, .str s => .int (Text.capped s.length)
  | .reverse, .str s => .str (Text.reverse s)
  | .ascii, .str s => .int (Text.capped (Text.ascii s))
  | .replace p r, .str s => .str (Text.replace s p r)
  | .regexMatch p, .str s => match Text.regexMatch s p with
    | some k => .int (k + 1)
    | none => .null
  | .regexExtract p g, .str s => .str (Text.regexExtract s p g)
  | .regexReplace p r g, .str s => .str (Text.regexReplace s p r g)
  | .md5, .str s => .str (Text.md5 s)
  | .sha256, .str s => .str (Text.sha256 s)
  -- A time of day is a timestamp on 1970-01-01.
  | .datePart p, .ts ts | .datePart p, .tod ts => match Time.datePart p ts with
    | some v => .int v
    | none => .null
  | .dateTrunc u, .ts ts => .ts (Time.trunc u ts)
  | .dateTrunc u, .tod t => .tod (Time.trunc u t)
  | .toDate, .ts ts => .date (Time.days ts)
  | .dayPart p, .date d => match Time.datePartDay p d with
    | some v => .int v
    | none => .null
  | .dayTrunc u, .date d => .date (Time.truncDay u d)
  | .addMonths m false, .date d => .date (Time.addMonths m d)
  | .addMonths m true, .ts ts => .ts (Time.addMonthsUs m ts)
  -- A time of day plus an interval wraps around midnight through this.
  | .timeOfDay, .ts ts | .timeOfDay, .tod ts => .tod (Time.timeOfDay ts)
  | .asTime, .int n => .ts n
  | .dateTime, .date d => .ts (d * Time.usPerDay)
  | .epochUs, .ts ts => .int ts
  | .strftime fmt, .ts ts => .str (Time.strftime fmt ts)
  | .bucket k o, .ts ts => .ts (Time.bucket k o ts)
  | .fmath f, .float c => match f.apply c with
    | some r => .float r
    | none => .null
  -- A decimal's type: its unscaled integer at scale `s`.
  | .decimal _ s, v | .dkind _ s, v => match v.unscaled? with
    | some i => .dec s i
    | none => .null
  | .dround k, v => match v.unscaled? with
    | some i => .int (roundDiv10 k i)
    | none => .null
  | .dtrunc k, v => match v.unscaled? with
    | some i => .int (i.tdiv (10 ^ k))
    | none => .null
  | .ftod p s, .float c => match FloatCode.toDecimal? (FloatCode.canon c) p s with
    | some m => .int m
    | none => .null
  | .dtof s, v => match v.unscaled? with
    | some i => .float (FloatCode.ofDecimal i s)
    | none => .null
  | .structField i, .struct vs => vs.getD i .null
  | .listElement off, .list vs => Value.listElement off vs
  | .cardinality, .list vs => .int (Text.listCapped vs.length)
  | .flatten, v => Value.flatten v
  -- D52: a source mark is the identity.
  | .approx _, v => v
  | .isNum k, v => .bool (v.isNum k)
  | .fit m w, .int i => .int (w.fit m i)
  | .fit _ _, v => v
  | .bbox n, v => BlackBox.callScalar Boxes.Ambient.boxes n [v]
  | _, _ => .null

/-- One definition of a decimal's text (ruling 245, E1): the text of a `DECIMAL(p, p)` is `dtext`'s. -/
theorem UnFn.apply_dtextFull (v : Value) : UnFn.apply .dtextFull v = UnFn.apply .dtext v := by
  cases v <;> rfl

/-- D52: the mark changes no value. -/
@[simp] theorem UnFn.apply_approx (k : Nat) (v : Value) : UnFn.apply (.approx k) v = v := rfl

/-- Evaluation does not read a `dkind`'s precision: only the scale (#1484). -/
theorem UnFn.apply_dkind_precision (p q s : Nat) (v : Value) :
    UnFn.apply (.dkind p s) v = UnFn.apply (.dkind q s) v := rfl

/-- Kleene conjunction: `false` dominates, otherwise any `null` gives `null`. -/
def and3 : Value → Value → Value
  | .bool false, _ => .bool false
  | _, .bool false => .bool false
  | .bool true, .bool true => .bool true
  | _, _ => .null

/-- Kleene disjunction: `true` dominates, otherwise any `null` gives `null`. -/
def or3 : Value → Value → Value
  | .bool true, _ => .bool true
  | _, .bool true => .bool true
  | .bool false, .bool false => .bool false
  | _, _ => .null

/-- A higher-order function of a list value, with the lambda `p`: `NULL` for
anything but a list (`functions_list.yaml`). -/
def HoFn.apply (f : HoFn) (v : Value) (p : Value → Value) : Value :=
  match f, v with
  | .anyMatch, .list vs => vs.foldr (fun x acc => or3 (p x) acc) (.bool false)
  | .allMatch, .list vs => vs.foldr (fun x acc => and3 (p x) acc) (.bool true)
  | .transform, .list vs => .list (vs.map p)
  | .filter, .list vs => .list (vs.filter fun x => (p x).isTrue)
  | _, _ => .null

/-- The elements of a list value; none of anything else. -/
def Value.elems : Value → List Value
  | .list vs => vs
  | _ => []

omit [Boxes.Ambient] in
/-- A higher-order function only applies its lambda to the list's elements. -/
theorem HoFn.apply_congr (f : HoFn) (v : Value) {p q : Value → Value}
    (h : ∀ x ∈ v.elems, p x = q x) : f.apply v p = f.apply v q := by
  cases v <;> cases f <;> simp only [HoFn.apply]
  case list.anyMatch vs | list.allMatch vs =>
    simp only [Value.elems] at h
    induction vs with
    | nil => rfl
    | cons x xs ih =>
      simp only [List.foldr_cons, h x (by simp),
        ih fun y hy => h y (List.mem_cons_of_mem x hy)]
  case list.transform vs =>
    simp only [Value.elems] at h
    exact congrArg Value.list (List.map_congr_left h)
  case list.filter vs =>
    simp only [Value.elems] at h
    congr 1
    exact List.filter_congr fun x hx => by rw [h x hx]

-- `any_match`: `TRUE` if some element matches, else `NULL` if some
-- predicate is `NULL`, else `FALSE`; `FALSE` for `[]`.
#guard HoFn.anyMatch.apply (.list [.int 1, .null]) (fun x => if x == .int 1 then .bool true else if x == .null then .null else .bool false) == .bool true
#guard HoFn.anyMatch.apply (.list [.int 2, .null]) (fun x => if x == .null then .null else .bool false) == .null
#guard HoFn.anyMatch.apply (.list []) (fun _ => .bool true) == .bool false
#guard HoFn.allMatch.apply (.list []) (fun _ => .bool false) == .bool true
#guard HoFn.anyMatch.apply .null (fun _ => .bool true) == .null

/-- Two values of one numeric kind as integers in one order: the same
constructor's payloads (a double's code orders as the double), and decimals
of one scale (`Parse.decimalCall` brings operands to one scale). Values of
different kinds or scales do not compare, so `=` is TRUE only of equal
values (`isTrue_eq`). -/
@[simp] def Value.numPair : Value → Value → Option (Int × Int)
  | .int a, .int b | .float a, .float b | .date a, .date b | .ts a, .ts b
  | .tod a, .tod b => some (a, b)
  | .dec s a, .dec t b => if s = t then some (a, b) else none
  | _, _ => none

omit [Boxes.Ambient] in
/-- Two numbers that compare are of one kind. -/
theorem Value.numPair_some {a b : Value} {p q : Int} (h : a.numPair b = some (p, q)) :
    ∃ k : NumKind, a = k.val p ∧ b = k.val q := by
  cases a <;> cases b <;> simp at h
  all_goals first
    | (obtain ⟨rfl, rfl⟩ := h; exact ⟨.int, rfl, rfl⟩)
    | (obtain ⟨rfl, rfl⟩ := h; exact ⟨.float, rfl, rfl⟩)
    | (obtain ⟨rfl, rfl⟩ := h; exact ⟨.date, rfl, rfl⟩)
    | (obtain ⟨rfl, rfl⟩ := h; exact ⟨.ts, rfl, rfl⟩)
    | (obtain ⟨rfl, rfl⟩ := h; exact ⟨.tod, rfl, rfl⟩)
    | (obtain ⟨rfl, rfl, rfl⟩ := h; exact ⟨.dec _, rfl, rfl⟩)

omit [Boxes.Ambient] in
theorem Value.numPair_self {a : Value} {p q : Int} (h : a.numPair a = some (p, q)) : p = q := by
  cases a <;> simp at h <;> omega

/-- The integer the analysis bounds for a number of kind `k`: a double's
canonical code (`-0.0` is `0.0`, the negative NaN the NaN: `zero_sign` =
`ONE_ZERO`, `nan_kind` = `ONE_NAN`, D31), which is what every function of
doubles reads; the integer itself for the other kinds. -/
def NumKind.norm : NumKind → Int → Int
  | .float, i => FloatCode.canon i
  | _, i => i

omit [Boxes.Ambient] in
/-- `norm` of a double, for `rw`: `simp` would unfold `canon`'s constants. -/
theorem NumKind.norm_float (i : Int) : NumKind.float.norm i = FloatCode.canon i := rfl

omit [Boxes.Ambient] in
theorem NumKind.norm_zero : ∀ k : NumKind, k.norm 0 = 0
  | .float => FloatCode.canon_zero
  | .int | .date | .ts | .tod | .dec _ => rfl

omit [Boxes.Ambient] in
@[simp] theorem NumKind.norm_int (i : Int) : NumKind.int.norm i = i := rfl
omit [Boxes.Ambient] in
@[simp] theorem NumKind.norm_date (i : Int) : NumKind.date.norm i = i := rfl
omit [Boxes.Ambient] in
@[simp] theorem NumKind.norm_ts (i : Int) : NumKind.ts.norm i = i := rfl
omit [Boxes.Ambient] in
@[simp] theorem NumKind.norm_tod (i : Int) : NumKind.tod.norm i = i := rfl
omit [Boxes.Ambient] in
@[simp] theorem NumKind.norm_dec (s : Nat) (i : Int) : (NumKind.dec s).norm i = i := rfl

/-- A value with its doubles canonical, in lists and structs too: `-0.0` is
`+0.0` and the negative NaN the NaN (`zero_sign` = `ONE_ZERO`, `nan_kind` =
`ONE_NAN`, D31). Comparisons read values through it. -/
def Value.canonV : Value → Value
  | .float c => .float (FloatCode.canon c)
  | .list vs => .list (vs.map Value.canonV)
  | .struct vs => .struct (vs.map Value.canonV)
  | v => v

mutual
/-- A value holds a double, at any depth of a list or struct: the values
`canonV` changes. -/
def Value.hasDouble : Value → Bool
  | .float _ => true
  | .list vs | .struct vs => Value.anyDouble vs
  | _ => false

/-- Some value of the list holds a double. -/
def Value.anyDouble : List Value → Bool
  | [] => false
  | v :: vs => v.hasDouble || Value.anyDouble vs
end

omit [Boxes.Ambient] in
theorem Value.canonV_float (c : Int) : (Value.float c).canonV = .float (FloatCode.canon c) := by
  simp only [Value.canonV]
omit [Boxes.Ambient] in
theorem Value.canonV_list (vs : List Value) : (Value.list vs).canonV = .list (vs.map Value.canonV) := by
  simp only [Value.canonV]
omit [Boxes.Ambient] in
theorem Value.canonV_struct (vs : List Value) : (Value.struct vs).canonV = .struct (vs.map Value.canonV) := by
  simp only [Value.canonV]

omit [Boxes.Ambient] in
/-- `canonV` keeps a value's kind, so two values compare as numbers exactly
when their canonical values do. -/
theorem Value.numPair_canonV_isNone (a b : Value) :
    (a.canonV.numPair b.canonV).isNone = (a.numPair b).isNone := by
  cases a <;> cases b <;> simp only [Value.canonV, Value.numPair] <;> (try split) <;> rfl


mutual
/-- `x < y` of two values, three-valued (`none` is `NULL`): integers (and
the codes of doubles and times) by value, strings by code point, `FALSE <
TRUE`, and lists lexicographically (`Value.listLt3`). -/
def Value.lt3 : Value → Value → Option Bool
  | .str a, .str b => some (decide (a < b))
  | .bool a, .bool b => some (!a && b)
  | .list as, .list bs | .struct as, .struct bs => Value.listLt3 as bs
  | .float a, .float b => some (decide (FloatCode.canon a < FloatCode.canon b))
  | a, b => (a.numPair b).map fun (x, y) => decide (x < y)

/-- Lists element by element (#207): the first position where the elements
differ decides, and a proper prefix sorts first. Two `NULL`s at a position
are equal, as in list equality; a `NULL` against a value decides nothing,
so the result is `NULL` (`[1, NULL] < [2]` is TRUE, `[1, NULL] < [1, 3]` is
NULL). -/
def Value.listLt3 : List Value → List Value → Option Bool
  | [], [] => some false
  | [], _ :: _ => some true
  | _ :: _, [] => some false
  | x :: xs, y :: ys =>
    match x, y with
    | .null, .null => Value.listLt3 xs ys
    | .null, _ | _, .null => none
    | x, y => if x.canonV = y.canonV then Value.listLt3 xs ys else Value.lt3 x y
end

#guard Value.listLt3 [.int 1, .null] [.int 2] == some true
#guard Value.listLt3 [.int 1, .null] [.int 1, .int 3] == none
#guard Value.listLt3 [.null, .int 1] [.null, .int 2] == some true
#guard Value.listLt3 [.int 1] [.int 1, .int 2] == some true
#guard Value.listLt3 [.int 1, .int 2] [.int 1, .int 2] == some false
#guard Value.listLt3 [.list [.int 1, .int 2]] [.list [.int 1, .int 3]] == some true

/-- A three-valued answer as a value. -/
def Value.ofLt3 : Option Bool → Value
  | some r => .bool r
  | none => .null

/-- Whether `a < b` is TRUE, as `BinFn.apply .lt` decides it (`ltB_eq`): the
comparison `GREATEST`/`LEAST` make. -/
def Value.ltB : Value → Value → Bool
  | .str a, .str b => decide (a < b)
  | .bool a, .bool b => !a && b
  | .list a, .list b | .struct a, .struct b => (Value.ofLt3 (Value.listLt3 a b)).isTrue
  | .float a, .float b => decide (FloatCode.canon a < FloatCode.canon b)
  | a, b => match a.numPair b with
    | some (x, y) => decide (x < y)
    | none => false

/-- `GREATEST(a, b)` skipping `NULL`s (`better a b`: `b` wins). -/
def Value.pick (better : Value → Value → Bool) : Value → Value → Value
  | .null, b => b
  | a, .null => a
  | a, b => if better a b then b else a

/-- `list_prepend(x, l)`: a `NULL` list is empty (#812). -/
def Value.listPrepend (x : Value) : Value → Value
  | .list vs => .list (x :: vs)
  | .null => .list [x]
  | _ => .null

/-- `list_concat(l, m)`: a `NULL` list is empty (#812). -/
def Value.listConcat : Value → Value → Value
  | .list vs, .list ws => .list (vs ++ ws)
  | .list vs, .null => .list vs
  | .null, .list ws => .list ws
  | .null, .null => .list []
  | _, _ => .null

/-- `list_contains(l, x)` (#812). -/
def Value.listContains : Value → Value → Value
  | .list vs, x => if x = .null then .null else .bool (vs.contains x)
  | _, _ => .null

/-- `list_position(l, x)`, from 1 (#812). -/
def Value.listPosition : Value → Value → Value
  | .list vs, x => match vs.findIdx? (· == x) with
    | some i => .int (Text.listCapped (i + 1))
    | none => .null
  | _, _ => .null

def ListOp.apply : ListOp → Value → Value → Value
  | .prepend, x, l => Value.listPrepend x l
  | .concat, a, b => Value.listConcat a b
  | .contains, l, x => Value.listContains l x
  | .position, l, x => Value.listPosition l x

/-- Arithmetic and comparisons are null-propagating; ill-typed calls yield
`null` (a well-typed plan never reaches those cases). -/
def BinFn.apply : BinFn → Value → Value → Value
  | .bbox2 n, a, b => BlackBox.callScalar Boxes.Ambient.boxes n [a, b]
  | .greatest, a, b => Value.pick Value.ltB a b
  | .least, a, b => Value.pick (fun a b => Value.ltB b a) a b
  | .and, a, b => and3 a b
  | .or, a, b => or3 a b
  -- An interval (an integer) moves a timestamp, a date or a time of day.
  | .add, .int a, .int b => .int (a + b)
  | .add, .ts a, .int b => .ts (a + b)
  | .add, .int a, .ts b => .ts (a + b)
  | .add, .tod a, .int b => .tod (a + b)
  | .add, .int a, .tod b => .tod (a + b)
  | .add, .date a, .int b => .date (a + b)
  | .add, .int a, .date b => .date (a + b)
  | .sub, .int a, .int b => .int (a - b)
  | .sub, .ts a, .int b => .ts (a - b)
  | .sub, .tod a, .int b => .tod (a - b)
  | .sub, .date a, .int b => .date (a - b)
  | .sub, .ts a, .ts b | .sub, .tod a, .tod b | .sub, .date a, .date b => .int (a - b)
  | .mul, .int a, .int b => .int (a * b)
  | .eq, .bool a, .bool b => .bool (a == b)
  | .eq, .str a, .str b => .bool (a == b)
  -- Lists are equal element by element, NULL elements equal, doubles
  -- by their canonical codes.
  | .eq, .list a, .list b | .eq, .struct a, .struct b =>
    .bool (decide (a.map Value.canonV = b.map Value.canonV))
  -- One zero and one NaN (D31): `-0.0 = 0.0`, and NaN equals itself.
  | .eq, .float a, .float b => .bool (FloatCode.canon a == FloatCode.canon b)
  | .eq, a, b => match a.numPair b with
    | some (x, y) => .bool (x == y)
    | none => .null
  -- Strings by code point, which is UTF-8 byte order (as `Value.le`).
  | .lt, .str a, .str b => .bool (decide (a < b))
  -- FALSE < TRUE, as SQL orders booleans.
  | .lt, .bool a, .bool b => .bool (!a && b)
  -- Lexicographically, element by element (#207).
  | .lt, .list a, .list b | .lt, .struct a, .struct b => Value.ofLt3 (Value.listLt3 a b)
  | .lt, .float a, .float b => .bool (decide (FloatCode.canon a < FloatCode.canon b))
  | .lt, a, b => match a.numPair b with
    | some (x, y) => .bool (decide (x < y))
    | none => .null
  | .fadd, .float a, .float b => .float (FloatCode.fadd a b)
  | .fsub, .float a, .float b => .float (FloatCode.fsub a b)
  | .fmul, .float a, .float b => .float (FloatCode.fmul a b)
  -- A zero divisor raises (`BinFn.issue`), so the divisor's zero sign is moot.
  | .fdiv, .float a, .float b => .float (FloatCode.fdiv a (FloatCode.canon b))
  | .fdivIeee, .float a, .float b => .float (FloatCode.fdiv a b)
  | .fmod, .float a, .float b => .float (FloatCode.fmod a b)
  | .idiv, .int a, .int b => if b = 0 then .null else .int (a.tdiv b)
  | .imod, .int a, .int b => if b = 0 then .null else .int (a.tmod b)
  -- A time of day modulo a day (`Parse`'s wrap around midnight).
  | .imod, .tod a, .int b => if b = 0 then .null else .tod (a.tmod b)
  -- Exponents beyond 64 overflow anyway (unless `|a| ≤ 1`); don't compute them.
  | .ipow, .int a, .int b =>
    if b < 0 ∨ (64 < b ∧ 1 < a.natAbs) then .null else .int (a ^ b.toNat)
  | .fpow, .float a, .float b => .float (FloatCode.lift₂ Float.pow a b)
  | .concat, .str a, .str b => .str (a ++ b)
  | .strpos, .str a, .str b => .int (Text.strpos a b)
  | .splitFirst, .str a, .str b => .str (Text.splitFirst a b)
  | .startsWith, .str a, .str b => .bool (Text.startsWith a b)
  | .endsWith, .str a, .str b => .bool (Text.endsWith a b)
  | .like, .str a, .str b => .bool (Text.like a b)
  | .substr n wrap, .str s, .int a => .str (if wrap then Text.substrWrap s a n else Text.substr s a n)
  | .trim l r, .str s, .str set => .str (Text.trim l r s set)
  | .strRepeat, .str s, .int n => .str (if Text.repeatFits s n then Text.repeatStr s n else "")
  | .ilike, .str a, .str b => .bool (Text.ilike a b)
  | .levenshtein, .str a, .str b => .int (Text.capped (Text.levenshtein a b))
  -- Decimals on their unscaled integers, at the scale `UnFn.decimal` then gives.
  | .dadd, a, b => match a.unscaled?, b.unscaled? with
    | some x, some y => .int (x + y)
    | _, _ => .null
  | .dsub, a, b => match a.unscaled?, b.unscaled? with
    | some x, some y => .int (x - y)
    | _, _ => .null
  | .dmul, a, b => match a.unscaled?, b.unscaled? with
    | some x, some y => .int (x * y)
    | _, _ => .null
  | .dmod, a, b => match a.unscaled?, b.unscaled? with
    | some x, some y => if y = 0 then .null else .int (x.tmod y)
    | _, _ => .null
  | .ddiv, a, b => match a.unscaled?, b.unscaled? with
    | some x, some y => match roundDivInt? x y with
      | some r => .int r
      | none => .null
    | _, _ => .null
  | .dateAdd, .date d, .int n => .date (d + n)
  | .dateDiff, .date d, .date e => .int (d - e)
  | .fatan2, .float y, .float x => match atan2? y x with
    | some r => .float r
    | none => .null
  | .flogb, .float x, .float b => match logb? x b with
    | some r => .float r
    | none => .null
  | .bit op, .int a, .int b => match op.apply a b with
    | some r => .int r
    | none => .null
  | .pair, .null, _ | .pair, _, .null => .null
  | .pair, a, b => .list [a, b]
  | .listFn op, a, b => op.apply a b
  | _, _, _ => .null

#guard letI := Boxes.Ambient.none; BinFn.apply (.listFn .prepend) (.int 1) .null == .list [.int 1]
#guard letI := Boxes.Ambient.none; BinFn.apply (.listFn .prepend) .null (.list [.int 2]) == .list [.null, .int 2]
#guard letI := Boxes.Ambient.none; BinFn.apply (.listFn .concat) .null .null == .list []
#guard letI := Boxes.Ambient.none; BinFn.apply (.listFn .concat) (.list [.int 1]) .null == .list [.int 1]
#guard letI := Boxes.Ambient.none; BinFn.apply (.listFn .contains) (.list [.int 1, .null]) (.int 2) == .bool false
#guard letI := Boxes.Ambient.none; BinFn.apply (.listFn .contains) (.list [.int 1]) .null == .null
#guard letI := Boxes.Ambient.none; BinFn.apply (.listFn .contains) .null (.int 1) == .null
#guard letI := Boxes.Ambient.none; BinFn.apply (.listFn .position) (.list [.int 1, .null, .int 1]) (.int 1) == .int 1
#guard letI := Boxes.Ambient.none; BinFn.apply (.listFn .position) (.list [.int 1, .null]) .null == .int 2
#guard letI := Boxes.Ambient.none; BinFn.apply (.listFn .position) (.list [.int 1]) (.int 2) == .null

/-- An implementation of the scalar functions: Lean's own (`Impl.lean`, the
reference) or an engine's, without run-time checks (`analysis/Sverify/Analysis/Guards.lean`,
`core/Sverify/Core/AllowedP.lean`). -/
structure Impl where
  un : UnFn → Value → Value
  bin : BinFn → Value → Value → Value

/-- Lean's own functions: the reference semantics. -/
abbrev Impl.lean : Impl := ⟨UnFn.apply, BinFn.apply⟩

/-- Out-of-range field references evaluate to `null`; `Expr.refsLt` rules
them out for well-formed plans. The functions come from `I`, Lean's own by
default: `e.eval row` is the reference, `e.eval row I` an
engine's, one definition for both. -/
def Expr.eval (row : Row) : Expr → (I : Impl := Impl.lean) → Value
  | .lit v, _ => v
  | .field i, _ => row.getD i .null
  | .un f a, I => I.un f (a.eval row I)
  | .bin f a b, I => I.bin f (a.eval row I) (b.eval row I)
  | .ifThen c t e, I => if (c.eval row I).isTrue then t.eval row I else e.eval row I
  | .hof f l b, I => f.apply (l.eval row I) fun x => b.eval (x :: row) I

/-- All field references in the expression are `< n`. A lambda's body reads
one more field, its parameter, in front of the row (D28). -/
def Expr.refsLt (n : Nat) : Expr → Prop
  | .lit _ => True
  | .field i => i < n
  | .un _ a => a.refsLt n
  | .bin _ a b => a.refsLt n ∧ b.refsLt n
  | .ifThen c t e => c.refsLt n ∧ t.refsLt n ∧ e.refsLt n
  | .hof _ l b => l.refsLt n ∧ b.refsLt (n + 1)

/-! ### Renaming under a lambda (D28)

A lambda's body reads its parameter as field 0 and the row from field 1, so
a renaming of the row's columns applies to a body shifted by one. -/

/-- `g` under one binder: the parameter stays, the row's columns move. -/
def liftIdx (g : Nat → Nat) : Nat → Nat
  | 0 => 0
  | i + 1 => g i + 1

/-- `p` under one binder: the parameter is always allowed. -/
def liftPred (p : Nat → Bool) : Nat → Bool
  | 0 => true
  | i + 1 => p i

omit [Boxes.Ambient] in
@[simp] theorem liftIdx_id : liftIdx id = id := by
  funext i; cases i <;> rfl

omit [Boxes.Ambient] in
@[simp] theorem liftPred_true : liftPred (fun _ => true) = fun _ => true := by
  funext i; cases i <;> rfl

omit [Boxes.Ambient] in
theorem liftPred_and (p q : Nat → Bool) :
    liftPred (fun i => p i && q i) = fun i => liftPred p i && liftPred q i := by
  funext i; cases i <;> rfl

omit [Boxes.Ambient] in
/-- A renaming of the row's columns that keeps the values read by `p` keeps
them under a binder. -/
theorem liftIdx_getD {p : Nat → Bool} {g : Nat → Nat} {row row' : Row} (x : Value)
    (hg : ∀ i, p i = true → row'.getD (g i) .null = row.getD i .null) :
    ∀ i, liftPred p i = true → (x :: row').getD (liftIdx g i) .null = (x :: row).getD i .null
  | 0, _ => rfl
  | i + 1, h => by simpa [liftIdx, liftPred] using hg i h

/-- Make room for one extra column at position `n`: references at `n` and
above move up by one. Under a lambda the position is one further. -/
def Expr.shift (n : Nat) : Expr → Expr
  | .lit v => .lit v
  | .field i => .field (if i < n then i else i + 1)
  | .un f a => .un f (a.shift n)
  | .bin f a b => .bin f (a.shift n) (b.shift n)
  | .ifThen c t e => .ifThen (c.shift n) (t.shift n) (e.shift n)
  | .hof f l b => .hof f (l.shift n) (b.shift (n + 1))

/-- Substitute expressions for field references (the contracts' and the
lowering's templates; its lemmas are with the contracts). -/
def Expr.subst (cols : List Expr) : Expr → Expr
  | .lit v => .lit v
  | .field i => cols.getD i (.lit .null)
  | .un f a => .un f (a.subst cols)
  | .bin f a b => .bin f (a.subst cols) (b.subst cols)
  | .ifThen c t e => .ifThen (c.subst cols) (t.subst cols) (e.subst cols)
  | .hof f l b => .hof f (l.subst cols) (b.subst (.field 0 :: cols.map (·.shift 0)))

/-- `a // b` of integers with `division_type` = `FLOOR` (the expression a plan with that
`division_type` means), in the reference's truncating
operations: with the signs apart, `(a + 1) / b - 1` for `a < 0 < b` and
`(a - 1) / b - 1` for `b < 0 < a`, so that no step overflows; otherwise the
truncated quotient. Each condition compares one argument with zero, `a`
first, so that the range analysis refines both branches and the arguments
are read in order. `Write` recognizes the shape and writes the call back. -/
def Expr.floorDivOf (a b : Expr) : Expr :=
  .ifThen (.bin .lt a (.lit (.int 0)))
    (.ifThen (.bin .lt (.lit (.int 0)) b)
      (.bin .add (.bin .idiv (.bin .add a (.lit (.int 1))) b) (.lit (.int (-1))))
      (.bin .idiv a b))
    (.ifThen (.bin .lt b (.lit (.int 0)))
      (.ifThen (.bin .lt (.lit (.int 0)) a)
        (.bin .add (.bin .idiv (.bin .sub a (.lit (.int 1))) b) (.lit (.int (-1))))
        (.bin .idiv a b))
      (.bin .idiv a b))

/-- `a % b` of integers with `division_type` = `FLOOR`: the
remainder takes the divisor's sign. With the signs apart it is
`(b - 1) - (-1 - a) % b` for `a < 0 < b` and `(a - 1) % b + (b + 1)` for
`b < 0 < a`, each a remainder of a dividend that is not negative, so that the
range analysis sees that no step overflows; otherwise the truncated
remainder. -/
def Expr.floorModOf (a b : Expr) : Expr :=
  .ifThen (.bin .lt a (.lit (.int 0)))
    (.ifThen (.bin .lt (.lit (.int 0)) b)
      (.bin .sub (.bin .sub b (.lit (.int 1))) (.bin .imod (.bin .sub (.lit (.int (-1))) a) b))
      (.bin .imod a b))
    (.ifThen (.bin .lt b (.lit (.int 0)))
      (.ifThen (.bin .lt (.lit (.int 0)) a)
        (.bin .add (.bin .imod (.bin .sub a (.lit (.int 1))) b) (.bin .add b (.lit (.int 1))))
        (.bin .imod a b))
      (.bin .imod a b))

/-- `a % b` of decimals at one scale with `division_type` = `FLOOR` (D62): the truncated remainder `r`
of the unscaled integers, plus the divisor where `r` is not zero and its sign
differs from the divisor's, so the result takes the divisor's sign. The
divisor is compared as its unscaled integer (`b + 0`), since a decimal and
the integer `0` do not compare (`Value.numPair`); decimal arithmetic is
exact, so no step overflows. `Write` writes the shape back as the call. -/
def Expr.floorDModOf (a b : Expr) : Expr :=
  let r : Expr := .bin .dmod a b
  let y : Expr := .bin .dadd b (.lit (.int 0))
  .ifThen (.bin .lt r (.lit (.int 0)))
    (.ifThen (.bin .lt (.lit (.int 0)) y) (.bin .dadd r y) r)
    (.ifThen (.bin .lt (.lit (.int 0)) r)
      (.ifThen (.bin .lt y (.lit (.int 0))) (.bin .dadd r y) r)
      r)

/-- `a % b` of doubles with `division_type` = `FLOOR` (the expression a plan with that
`division_type` means): `a - b * floor(a / b)`, in the
reference's double operations. A zero divisor raises, and so does a finite
`a % ±∞` (`∞ * 0` is a NaN). `Write` keeps the four calls: only `floorDivOf` and
`floorModOf` are written back as one call. -/
def Expr.floorFmodOf (a b : Expr) : Expr :=
  .bin .fsub a (.bin .fmul b (.un .ffloor (.bin .fdiv a b)))

/-- `abs(a)` of a double, IEEE's (D57): it clears the sign, so `-0.0` gives
`+0.0`. The codes below zero (negatives and `-∞`) are negated, a zero of
either sign is `0.0`, and a NaN or `NULL` stays as it is. `Write`
recognizes the shape and writes the call back. -/
def Expr.absOf (a : Expr) : Expr :=
  .ifThen (.bin .lt a (.lit (.float 0))) (.un .fneg a)
    (.ifThen (.bin .eq a (.lit (.float 0))) (.lit (.float 0)) a)

omit [Boxes.Ambient] in
/-- A shifted field on a row with a column inserted at its position. -/
theorem getD_shift_insert (w : Value) (i : Nat) (xa rest : Row) :
    (xa ++ w :: rest).getD (if i < xa.length then i else i + 1) .null = (xa ++ rest).getD i .null := by
  simp only [List.getD]
  split
  · rename_i h
    rw [List.getElem?_append_left h, List.getElem?_append_left h]
  · rename_i h
    rw [List.getElem?_append_right (by omega), List.getElem?_append_right (by omega),
      show i + 1 - xa.length = (i - xa.length) + 1 by omega, List.getElem?_cons_succ]

omit [Boxes.Ambient] in
/-- `shift 0` of a list of expressions, read at `i`. -/
theorem getD_map_shift (cols : List Expr) (i : Nat) :
    (cols.map (·.shift 0)).getD i (.lit .null) = (cols.getD i (.lit .null)).shift 0 := by
  simp only [List.getD_eq_getElem?_getD, List.getElem?_map]
  cases cols[i]? <;> rfl

/-- A shifted expression on a row with a column inserted at its position
reads what the expression reads without it. -/
theorem Expr.eval_shift_insert {I : Impl} (w : Value) :
    ∀ (e : Expr) (xa rest : Row),
      (e.shift xa.length).eval (xa ++ w :: rest) I = e.eval (xa ++ rest) I
  | .lit _, _, _ => rfl
  | .field i, xa, rest => getD_shift_insert w i xa rest
  | .un f a, xa, rest => by simp only [shift, eval, Expr.eval_shift_insert w a]
  | .bin f a b, xa, rest => by
    simp only [shift, eval, Expr.eval_shift_insert w a, Expr.eval_shift_insert w b]
  | .ifThen c t e, xa, rest => by
    simp only [shift, eval, Expr.eval_shift_insert w c, Expr.eval_shift_insert w t,
      Expr.eval_shift_insert w e]
  | .hof f l b, xa, rest => by
    simp only [shift, eval, Expr.eval_shift_insert w l]
    congr 1; funext x
    have := Expr.eval_shift_insert (I := I) w b (x :: xa) rest
    simpa using this

omit [Boxes.Ambient] in
/-- An expression that reads below `n` reads below any `m ≥ n`. -/
theorem Expr.refsLt_mono : ∀ (e : Expr) {n m : Nat}, n ≤ m → e.refsLt n → e.refsLt m
  | .lit _, _, _, _, _ => trivial
  | .field _, _, _, h, he => Nat.lt_of_lt_of_le he h
  | .un _ a, _, _, h, he => Expr.refsLt_mono a h he
  | .bin _ a b, _, _, h, he => ⟨Expr.refsLt_mono a h he.1, Expr.refsLt_mono b h he.2⟩
  | .ifThen c t e, _, _, h, he =>
    ⟨Expr.refsLt_mono c h he.1, Expr.refsLt_mono t h he.2.1, Expr.refsLt_mono e h he.2.2⟩
  | .hof _ l b, _, _, h, he => ⟨Expr.refsLt_mono l h he.1, Expr.refsLt_mono b (Nat.succ_le_succ h) he.2⟩

omit [Boxes.Ambient] in
/-- A shifted expression reads one column more. -/
theorem Expr.refsLt_shift {m : Nat} : ∀ {e : Expr} (k : Nat), e.refsLt m → (e.shift k).refsLt (m + 1)
  | .lit _, _, _ => trivial
  | .field i, k, h => by simp only [refsLt, shift] at h ⊢; split <;> omega
  | .un _ a, k, h => Expr.refsLt_shift (e := a) k h
  | .bin _ a b, k, h => ⟨Expr.refsLt_shift k h.1, Expr.refsLt_shift k h.2⟩
  | .ifThen c t e, k, h => ⟨Expr.refsLt_shift k h.1, Expr.refsLt_shift k h.2.1, Expr.refsLt_shift k h.2.2⟩
  | .hof _ l b, k, h => ⟨Expr.refsLt_shift k h.1, Expr.refsLt_shift (k + 1) h.2⟩

/-- `shift 0` reads a row with one more value in front. -/
theorem Expr.eval_shift_cons {I : Impl} (w : Value) (e : Expr) (row : Row) :
    (e.shift 0).eval (w :: row) I = e.eval row I :=
  Expr.eval_shift_insert w e [] row

theorem getD_map_eval {I : Impl} (cols : List Expr) (row : Row) (i : Nat) :
    (cols.map (·.eval row I)).getD i .null = (cols.getD i (.lit .null)).eval row I := by
  simp only [List.getD_eq_getElem?_getD, List.getElem?_map]
  cases cols[i]? <;> rfl

/-- Substituting expressions is evaluating on their values. -/
theorem Expr.eval_subst {I : Impl} (cols : List Expr) (row : Row) :
    ∀ e : Expr, (e.subst cols).eval row I = e.eval (cols.map (·.eval row I)) I
  | .lit _ => rfl
  | .field i => (getD_map_eval cols row i).symm
  | .un f a => by simp [subst, eval, Expr.eval_subst cols row a]
  | .bin f a b => by simp [subst, eval, Expr.eval_subst cols row a, Expr.eval_subst cols row b]
  | .ifThen c t e => by
      simp [subst, eval, Expr.eval_subst cols row c, Expr.eval_subst cols row t,
        Expr.eval_subst cols row e]
  | .hof f l b => by
      simp only [subst, eval, Expr.eval_subst cols row l]
      congr 1; funext x
      rw [Expr.eval_subst _ (x :: row) b]
      simp [eval, List.map_map, Function.comp_def, Expr.eval_shift_cons]

omit [Boxes.Ambient] in
theorem Value.pick_mem {better : Value → Value → Bool} (v w : Value) :
    Value.pick better v w = v ∨ Value.pick better v w = w := by
  cases v <;> cases w <;> simp only [Value.pick] <;> (try split) <;> simp

/-- `ltB` is when `BinFn.apply .lt` is TRUE. -/
theorem Value.ltB_eq (a b : Value) : Value.ltB a b = (BinFn.apply .lt a b).isTrue := by
  cases a <;> cases b <;> simp only [Value.ltB, BinFn.apply]
  all_goals first
    | rfl
    | (rename_i x y; cases x <;> cases y <;> rfl)
    | (generalize Value.listLt3 _ _ = r; rcases r with _ | _ | _ <;> rfl)
    | (rename_i x y; generalize decide (x < y) = d; cases d <;> rfl)
    | (generalize decide (FloatCode.canon _ < FloatCode.canon _) = d; cases d <;> rfl)
    | (generalize Value.numPair _ _ = r; rcases r with _ | ⟨x, y⟩
       · rfl
       · dsimp only; generalize decide (x < y) = d; cases d <;> rfl)

/-- `pick` as the conditional on values. -/
theorem Value.pick_eq (better : Value → Value → Bool) (v w : Value) :
    Value.pick better v w =
      if (UnFn.apply .isNull v).isTrue then w
      else if (UnFn.apply .isNull w).isTrue then v
      else if better v w then w else v := by
  cases v <;> cases w <;> simp [Value.pick, UnFn.apply, Value.isTrue]

/-- `GREATEST` as one operation is the conditional `Parse` used to write:
`b` if `a` is `NULL`, `a` if `b` is, else the larger. -/
theorem Expr.eval_greatest (row : Row) (a b : Expr) :
    (Expr.bin .greatest a b).eval row =
      (Expr.ifThen (.un .isNull a) b
        (.ifThen (.un .isNull b) a (.ifThen (.bin .lt a b) b a))).eval row := by
  show Value.pick Value.ltB (a.eval row) (b.eval row) = _
  rw [Value.pick_eq, Value.ltB_eq]; rfl

theorem Expr.eval_least (row : Row) (a b : Expr) :
    (Expr.bin .least a b).eval row =
      (Expr.ifThen (.un .isNull a) b
        (.ifThen (.un .isNull b) a (.ifThen (.bin .lt b a) b a))).eval row := by
  show Value.pick (fun a b => Value.ltB b a) (a.eval row) (b.eval row) = _
  rw [Value.pick_eq, Value.ltB_eq]; rfl

omit [Boxes.Ambient] in
theorem isTrue_and3 (a b : Value) :
    (and3 a b).isTrue = (a.isTrue && b.isTrue) := by
  unfold and3
  split <;> simp_all [Value.isTrue] <;> split <;> simp_all

omit [Boxes.Ambient] in
theorem isTrue_or3 (a b : Value) :
    (or3 a b).isTrue = (a.isTrue || b.isTrue) := by
  unfold or3
  split <;> simp_all [Value.isTrue] <;> split <;> simp_all

/-- An expression that only looks at the first `n` columns ignores whatever
is appended after them. This is the key lemma behind pushdown rewrites. -/
theorem Expr.eval_append {I : Impl} {e : Expr} {n : Nat} {row : Row} (extra : Row)
    (he : e.refsLt n) (hlen : row.length = n) :
    e.eval (row ++ extra) I = e.eval row I := by
  induction e generalizing n row with
  | lit => rfl
  | field i =>
    simp only [refsLt] at he
    simp [eval, List.getD, List.getElem?_append_left (hlen ▸ he)]
  | un f a ih => simp [eval, ih he hlen]
  | bin f a b iha ihb => simp [eval, iha he.1 hlen, ihb he.2 hlen]
  | ifThen c t e ihc iht ihe => simp [eval, ihc he.1 hlen, iht he.2.1 hlen, ihe he.2.2 hlen]
  | hof f l b ihl ihb =>
    simp only [eval, ihl he.1 hlen]
    congr 1; funext x
    exact ihb (row := x :: row) he.2 (by simp [hlen])

/-- The columns `e` reads. A lambda's body reads its parameter as field 0 and the row's columns
from 1, so its row columns are the body's fields past 0, shifted down by one. -/
def Expr.cols : Expr → List Nat
  | .lit _ => []
  | .field i => [i]
  | .un _ a => a.cols
  | .bin _ a b => a.cols ++ b.cols
  | .ifThen c t e => c.cols ++ t.cols ++ e.cols
  -- A lambda's body reads its parameter as field 0 and the row from 1 (D28).
  | .hof _ l b => l.cols ++ b.cols.filterMap fun i => if i = 0 then none else some (i - 1)

/-- An expression's value depends only on the columns it reads, whichever functions `I` it uses. -/
theorem Expr.eval_congr_cols {r r' : Row} {I : Impl} :
    ∀ e : Expr, (∀ i ∈ e.cols, r.getD i .null = r'.getD i .null) → e.eval r I = e.eval r' I
  | .lit _, _ => rfl
  | .field i, h => h i (List.mem_singleton_self i)
  | .un _ a, h => by simp only [Expr.eval, Expr.eval_congr_cols a h]
  | .bin _ a b, h => by
    simp only [Expr.cols, List.mem_append] at h
    simp only [Expr.eval, Expr.eval_congr_cols a fun i hi => h i (.inl hi),
      Expr.eval_congr_cols b fun i hi => h i (.inr hi)]
  | .ifThen c t e, h => by
    simp only [Expr.cols, List.mem_append] at h
    simp only [Expr.eval, Expr.eval_congr_cols c fun i hi => h i (.inl (.inl hi)),
      Expr.eval_congr_cols t fun i hi => h i (.inl (.inr hi)), Expr.eval_congr_cols e fun i hi => h i (.inr hi)]
  | .hof _ l b, h => by
    simp only [Expr.cols, List.mem_append, List.mem_filterMap] at h
    simp only [Expr.eval, Expr.eval_congr_cols l fun i hi => h i (.inl hi)]
    congr 1; funext x
    refine Expr.eval_congr_cols b fun i hi => ?_
    cases i with
    | zero => rfl
    | succ i => exact h i (.inr ⟨i + 1, hi, by simp⟩)

end Substrait

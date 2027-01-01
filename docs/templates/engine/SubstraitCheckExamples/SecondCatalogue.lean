import SubstraitCheck
import Sverify.DuckDB.Boxes

/-!
# The checker over another catalogue of black boxes (#6895; a test)

A catalogue of a second engine, with rows that DuckDB's has none of: some without an evaluator, one
of them built from data, and one with the name of a function that the parser knows. No mode gives a
value for a call that Lean can't evaluate, and no plan reads the last row's name (ruling 682, B3, B4).
It is built with the library (`lean_lib SubstraitCheckExamples`), not into `substrait-check`.
-/

namespace Substrait.SecondCatalogue

open BlackBox Lean

/-- A row of integers from data, as a package's file would hold it: no function comes with it. -/
def ofJson (j : Json) : Except String Scalar := do
  return { name := ← j.getObjValAs? String "name", sql := ← j.getObjValAs? String "sql"
           args := [.int], result := .int, sample := .int 7 }

/-- `plus7` never raises, `sevens` may; `total` is an aggregate. None has an evaluator. -/
def acme : Boxes where
  scalars := (match Json.parse "{\"name\": \"plus7\", \"sql\": \"({0} + 7)\"}" >>= ofJson with
    | .ok row => [row]
    | .error _ => []) ++
    [{ name := "sevens", sql := "sevens({0})", args := [.int], result := .int, raises := .sometimes
       sample := .int 7 }]
  aggregates := [{ name := "total", sql := "total({0})", arg := .int, result := .int, sample := .int 0 }]

/-- A row that always gives 7, named as the parser's `negate`. -/
def clash : Boxes where
  scalars := [{ name := "negate", sql := "(7 + 0 * {0})", args := [.int], result := .int
                laws := [.nonNull, .atLeast 0], sample := .int 7, eval := fun _ => .int 7 }]

/-- A row without an evaluator. -/
def bare : Scalar := { name := "bare", sql := "", args := [], result := .int, sample := .int 7 }

-- No proof knows what it computes, or that it never raises. With an evaluator one does.
example : ({ bare with eval := fun _ => .null } : Scalar).eval [] = .null := rfl
example : True := by
  fail_if_success have : bare.eval [] = .null := rfl
  fail_if_success have : bare.raises? [] = false := rfl
  trivial

#guard acme.names == ["plus7", "sevens", "total"]
#guard match Boxes.combine Parse.knowsName [Boxes.duckdb, acme] with
  | .ok B => B.names.length == Boxes.duckdb.names.length + 3
  | .error _ => false
#guard match Boxes.combine Parse.knowsName [Boxes.duckdb, clash] with
  | .ok _ => false
  | .error why => why == Boxes.nameTaken "negate"

/-- The checker's answer to `mode` over the catalogue: its exit code, output and errors. -/
def ask (B : Boxes) (mode plan : String) : IO (UInt32 × String × String) := do
  if h : B.check = true then
    let _ : Boxes.Ambient := ⟨B, Boxes.wf_of_check h⟩
    let (code, out, err) ← Checker.capture (Checker.runOn [] {} mode plan)
    return (code, (String.fromUTF8? out).getD "?", (String.fromUTF8? err).getD "?")
  else throw (IO.userError "the catalogue isn't well-formed")

def read : String := "{\"read\": {\"baseSchema\": {\"names\": [\"i\"], \"struct\": {\"types\": \
  [{\"i64\": {\"nullability\": \"NULLABILITY_NULLABLE\"}}], \"nullability\": \"NULLABILITY_REQUIRED\"}}, \
  \"virtualTable\": {\"expressions\": [{\"fields\": [{\"literal\": {\"i64\": \"1\"}}]}]}}}"
def one : String := "{\"literal\": {\"i64\": \"1\"}}"
def column : String :=
  "{\"selection\": {\"directReference\": {\"structField\": {\"field\": 0}}, \"rootReference\": {}}}"

/-- A plan over one row that holds 1, whose relation calls `f` of the black boxes' extension. -/
def plan (f rel : String) : String :=
  "{\"extensionUrns\": [{\"extensionUrnAnchor\": 1, \"urn\": \"" ++ blackBoxUrn ++ "\"}], \
  \"extensions\": [{\"extensionFunction\": {\"functionAnchor\": 1, \"name\": \"" ++ f ++ "\", \
  \"extensionUrnReference\": 1}}], \"relations\": [{\"root\": {\"input\": " ++ rel ++
  ", \"names\": [\"v\"]}}]}"

/-- `SELECT f(arg)`. -/
def scalar (f arg : String) : String := plan f <|
  "{\"project\": {\"common\": {\"emit\": {\"outputMapping\": [1]}}, \"input\": " ++ read ++
  ", \"expressions\": [{\"scalarFunction\": {\"functionReference\": 1, \"arguments\": [{\"value\": " ++
  arg ++ "}]}}]}}"

/-- `SELECT f(i)`, an aggregate. -/
def aggregate (f : String) : String := plan f <|
  "{\"aggregate\": {\"input\": " ++ read ++ ", \"groupings\": [], \"measures\": [{\"measure\": \
  {\"functionReference\": 1, \"arguments\": [{\"value\": " ++ column ++ "}], \
  \"phase\": \"AGGREGATION_PHASE_INITIAL_TO_RESULT\", \"outputType\": {\"i64\": {}}}}]}}"

/-- Fail the build unless the checker refuses each request with `why` and prints nothing else. -/
def refuses (B : Boxes) (why : String) (asked : List (String × String)) : IO Unit := do
  for (mode, plan) in asked do
    let (code, out, err) ← ask B mode plan
    unless code != 0 && out.isEmpty && (err.splitOn why).length == 2 do
      throw (IO.userError s!"{mode} of {plan}: {code}, {out}, {err}")

-- A call without an evaluator has no value, over a column and over a constant.
#eval refuses acme "plus7 is a black box Lean does not evaluate" <|
  ["--rows", "--outcomes"].flatMap fun m => [(m, scalar "plus7" column), (m, scalar "plus7" one)]
#eval refuses acme "total is a black box Lean does not evaluate"
  [("--rows", aggregate "total")]
-- Nor does the checker say whether it raises.
#eval refuses acme "sevens is a black box Lean does not evaluate"
  [("--raises", scalar "sevens" column), ("--raises", scalar "sevens" one)]
-- The parser's name, and a name without a row.
#eval refuses clash (Boxes.nameTaken "negate") <|
  ["--rows", "--write"].flatMap fun m => [(m, scalar "negate" column), (m, scalar "negate" one)]
#eval refuses acme "'negate' isn't a black box of this checker's engines"
  [("--rows", scalar "negate" one), ("--write", scalar "negate" one)]

-- The written plan keeps the call: no value of it is folded in.
#eval show IO Unit from do
  for arg in [column, one] do
    let (code, out, err) ← ask acme "--write" (scalar "plus7" arg)
    unless code == 0 && (out.splitOn "\"plus7\"").length == 2 && (out.splitOn "scalarFunction").length == 2 do
      throw (IO.userError s!"{code}, {out}, {err}")

end Substrait.SecondCatalogue

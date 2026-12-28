import Sverify.Engines.LoweringSearch
import Sverify.Snowflake.LoweringSchemas

/-!
# Regenerating Snowflake's lowering

Runs the public lowering generator's search (`Sverify/Engines/LoweringSearch.lean`)
for Snowflake's profile and writes what it finds, entries and proofs, to
`Sverify/Snowflake/LoweringOn`, which a build checks without searching. Run it
from `engines/snowflake` (`lake lean scripts/RegenLoweringSnowflake.lean`)
when `Profile.snowflake`, the schemas or the generator change. Not part of the
library.
-/

namespace Substrait

attribute [local instance] Boxes.Ambient.none in
generate_lowering snowflakeOn : Profile.snowflake
  unfolding [Profile.snowflake, snowflakeBin, snowflakeUn, Snowflake.number38, FMath.snowflakeNan,
    Spark.wrap32, BinFn.snowflakeOnFloats, nanCase, isInfCode, FMath.inDomain, FMath.lo?, FMath.hi?,
    FMath.apply, domainIssue, nanIssue, atan2?, logb?, inI64, between]
  using [Snowflake.snowflake_bin_nondouble_l, Snowflake.snowflake_bin_nondouble_r,
    Snowflake.ref_bin_nondouble_l, Snowflake.ref_bin_nondouble_r,
    BinFn.apply_eq_nondouble_l, BinFn.apply_eq_nondouble_r, BinFn.apply_lt_nondouble_l,
    BinFn.apply_lt_nondouble_r, Value.isNum_float_nondouble]
  -- `sverify_split_first` is internal (ruling 286). The functions
  -- `Profile.snowflake` keeps as the reference's where they are not reached
  -- (ruling 290 P2) are excluded too, so they get no native entry: `refusing`
  -- alone applies only after the native search.
  -- The functions the Snowflake writer never writes, or writes with SQL of its own, are
  -- excluded and refused too (#4932, `Lowering.snowflakeRefusals`): an entry for them would
  -- prove a translation that never runs.
  excluding [BinFn.splitFirst, BinFn.fmod, BinFn.bit, UnFn.ftoi, UnFn.ftoiOrNull, UnFn.ftod,
    BinFn.idiv, BinFn.ipow,
    UnFn.fmath, BinFn.flogb, UnFn.froundEven, UnFn.fit, UnFn.atUtc, UnFn.dateTime, UnFn.epochUs,
    UnFn.dtext, UnFn.dtextFull, UnFn.dround, UnFn.dtrunc, UnFn.dwiden, UnFn.cardinality,
    UnFn.listElement, UnFn.flatten, BinFn.listFn, UnFn.md5, UnFn.sha256, UnFn.regexExtract, UnFn.regexReplace,
    UnFn.bbox, BinFn.bbox2]
  hand_written LoweringSearch.snowflakeSchemas
  writing "Sverify/Snowflake/LoweringOn"
  refusing [BinFn.fmod, BinFn.bit, UnFn.ftoi, UnFn.ftoiOrNull, UnFn.ftod, BinFn.dateAdd,
    BinFn.fatan2, BinFn.idiv, BinFn.ipow, BinFn.splitFirst,
    UnFn.fmath, BinFn.flogb, UnFn.froundEven, UnFn.fit, UnFn.atUtc, UnFn.dateTime, UnFn.epochUs,
    UnFn.dtext, UnFn.dtextFull, UnFn.dround, UnFn.dtrunc, UnFn.dwiden, UnFn.cardinality,
    UnFn.listElement, UnFn.flatten, BinFn.listFn, UnFn.md5, UnFn.sha256, UnFn.regexExtract, UnFn.regexReplace,
    UnFn.bbox, BinFn.bbox2]

end Substrait

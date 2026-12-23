# `--contract` goldens

Each `<name>.json` is a `--contract` request as `sverify.verify` sends it, and
`<name>.expected` is the checker's answer through `--serve` (`python/tests/test_golden.py`;
`SVERIFY_UPDATE_SNAPSHOTS=1 poe test-golden` re-records). They cover a projection, an integer
division, an unbounded integer `SUM`, a capped double `SUM`, an overflow to
`±∞`, keys over a sort, the Polars and Substrait profiles, SQL, and a precondition
plan with two conditions (`two_conditions`, whose index stands on two columns of
`input_checks`), and a `QUANTILE_CONT` beside a group key (`open_measure`, proved
on the key and not closed, ruling 490).

They were recorded from `sverify.verify` calls on main at bfe0fa26 (#1088), to
show that splitting `ContractCheck.check` into `parse` and `Request.check`
changes no answer. A change to the report's JSON re-records them.

`row_number_choice` holds ruling 480's `ROW_NUMBER() = 1` filter over ties with an
assumed overflow above it: its `assumed_check` is not `standalone`, while
`overflow_to_infinity`'s is (`SubstraitLean/Assumed.lean`).

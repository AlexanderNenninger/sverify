### The test helpers compare under the contract's observation

Where a contract states an observation (`sv.equivalent(...)` in `ensures`),
`assert_contract` compares the output with `expected` under it, and
`assert_engines_agree` compares the engines' outputs under it. Under
`rows="sequence"` the order counts. A plan that doesn't fix its rows' order is refused,
as a run's route refuses it. With `floats="exact"` doubles compare exactly, and with
the plan's doubles they compare within the plan's bound (twice it between two
engines). A contract that states no observation compares as before: as bags, doubles to
12 significant digits ([#4939](https://github.com/AlexanderNenninger/sverify/issues/4939)).

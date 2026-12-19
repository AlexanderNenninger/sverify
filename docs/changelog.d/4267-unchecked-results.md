### A report no longer vouches for what it did not check

- `Report.run` checks the postconditions a transform's `on_unproved="check"`
  left to the data on the run's result, and raises `PostconditionError`
  instead of returning a result that breaks one
  ([#4267](https://github.com/AlexanderNenninger/sverify/issues/4267)).
- `Report.check_inputs` refuses a report with no plan, such as one read back
  with `Report.from_json`, with a `ValueError`, and a report with a
  precondition it holds no check for, with a `PreconditionError`; both
  passed before ([#4268](https://github.com/AlexanderNenninger/sverify/issues/4268)).
- `Report.check_inputs` checks a precondition given as a function as
  `verify` read it, over the columns in the verified order: state the
  function captured and changed later, or a batch with its columns in
  another order, no longer changes what is checked
  ([#4325](https://github.com/AlexanderNenninger/sverify/issues/4325)).
- The report's JSON keeps the plan's bound on doubles (`lenses.bound`) and
  each postcondition's `robust` and `robust_on`, so a report read back
  compares doubles as the original does
  ([#4268](https://github.com/AlexanderNenninger/sverify/issues/4268)).
- `Events.queries` verifies a query against the schema its own run declares
  for each input, or, where it declares none, the schema the events up to
  that run give, not a later run's
  ([#4269](https://github.com/AlexanderNenninger/sverify/issues/4269)).

### Contract calls check what they are given

These changes are part of [#4502](https://github.com/AlexanderNenninger/sverify/issues/4502):

- Each table passed through a transform's `*args` or `**kwargs` gets the
  preconditions `requires` states for that parameter, or for its keyword.
- `ContractedTransform(...)` refuses the options `sv.transform` refuses.
- `verify(counterexamples=-1)` raises, as `SVERIFY_COUNTEREXAMPLES=-1` does.
  A budget of one or two inputs now searches; it used to try none.
- `Report.run(unverified=True, reproducible=...)` refuses a plan whose rerun
  need not reproduce what you asked, as a refresh does.
- A report's postconditions (`Postcondition`) are frozen: a transform's
  report serves every call, so no caller can change it for the next one.

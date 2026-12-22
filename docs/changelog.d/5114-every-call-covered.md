### The transfer check refuses an option the target engine has no answer at

([#5114](https://github.com/AlexanderNenninger/sverify/issues/5114))

- Every function the model has now takes part in the check of engine options, or
  the model states why no engine can differ at it. A function added without
  either no longer builds.
- An engine profile from outside sverify is refused when its table has no answer
  at an option a plan can read, or lacks a behaviour a call asks for without
  saying that the engine raises there.
- The checker protocol is now 11. Rebuild a `substrait-check` built from an
  earlier source tree.

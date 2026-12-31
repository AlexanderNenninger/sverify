### A changed engine plugin is read again in the same process

Wrong `proved`: after an engine plugin's record or its manifest file changed in a running Python process, sverify kept the plan it had lifted from the same SQL before. `verify` called that plan proved and the run computed it, while the report named the new front-end ([#6831](https://github.com/AlexanderNenninger/sverify/issues/6831)). It needed an engine package from outside, or a record registered with `engines.installed`; a new process was right.

- sverify now asks again whatever it keeps of an engine, once a record, a manifest file or the checker changes: lifted SQL, the types of `CURRENT_TIMESTAMP` and `CURRENT_DATE`, what an engine refuses, written SQL, and what it read from the engine's tables.
- The `lift` of a `SQLFrontEnd` need not be hashable any more.
- `sverify.engines.plan.per_install` is new: a cache for an engine package, in place of `functools.cache`, that is asked again after such a change.

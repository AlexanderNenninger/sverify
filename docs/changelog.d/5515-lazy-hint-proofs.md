### `verify` confirms an issue's hint when a report first reads it

`verify` ran one extra proof for each distinct hint of a report's issues, and on
a table of many columns those proofs were most of its time. Now they run when a
report's text, JSON or `suggested_requires` first reads a hint, with the checker,
cache and settings that `verify` had. A caller that reads only the verdict, the
digest or the contract pays for none of them: a table of 180 mixed columns went
from 38 seconds to 1.6 in `verify`. The text, JSON and suggested preconditions
are the same as before. A report that raises (`on_inferred="error"`) prints
itself, and so still runs them. A hint whose proof cannot run (no checker, a failure) stays unconfirmed
and the report still prints; before, `verify` itself raised
([#5515](https://github.com/AlexanderNenninger/sverify/issues/5515)).

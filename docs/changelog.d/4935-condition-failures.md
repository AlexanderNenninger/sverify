### A condition error says where each unreadable condition is

`ConditionError.failures` lists each condition `verify` cannot read with its side
(`requires` or `ensures`), its input table, its position in the list you gave and its
label, and the message names the side and table: `x > 0 (ensures): …`. Two failures with
one label each appear, where before the later replaced the earlier; `ConditionError.errors`
keeps one error per label. sverify-dbt drops only the conditions named, so an input's
condition with the same text as an unreadable model test stays assumed
([#4935](https://github.com/AlexanderNenninger/sverify/issues/4935)). A `references`
between columns whose types do not compare raises `sverify.errors.ConditionTypeError`, still
a `TypeError` ([#4945](https://github.com/AlexanderNenninger/sverify/issues/4945)).

### A refusal says why apart from what to do

`UnsupportedError.why` holds the reason a refusal gives, and `hint` what to do
instead, including the general exit (write the step in Ibis) where a refusal names no
rewrite of its own; the message is still `why; hint`. sverify-dbt words a refused model
from those two fields alone, so a refusal reads `sverify cannot check it: WITH RECURSIVE
is not supported yet (#320)` where it read `sverify cannot read WITH RECURSIVE yet (#320)`
([#4945](https://github.com/AlexanderNenninger/sverify/issues/4945)).

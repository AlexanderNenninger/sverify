### A recheck of an exported plan asks what `verify` asked

`Report.from_substrait` used to rebuild the checker's request from part of the
manifest. It lost the context source's one row, the columns, the observation
and the engines, so a postcondition that `verify` proved could come back
unproved, such as `max(CURRENT_DATE)` not being NULL. The export now stores
every fact of the request, and both paths build it the same way
([#3597](https://github.com/AlexanderNenninger/sverify/issues/3597)). A
manifest exported by an older version still loads, with the facts it lacks
left open.

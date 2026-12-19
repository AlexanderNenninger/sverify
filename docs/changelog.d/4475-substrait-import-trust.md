### An imported export proves what it carries

`Report.from_substrait` no longer takes the export's stored copy of the
checker's facts on trust ([#4475](https://github.com/AlexanderNenninger/sverify/issues/4475)).
The precondition facts (keys, references, row caps, rows per key, ranges and
text facts) are derived again from the export's own preconditions, and a plan
among the stored facts never replaces the export's plans. An export whose plans
read a table under other column names than its contract, or whose precondition
has more than one output, is refused. An imported report that reads `now()` or
`today()` binds the context's one row when it runs, as the verified report does.
- The key postconditions of an imported export are proved at the columns
  the export states, not at positions its stored copy names.

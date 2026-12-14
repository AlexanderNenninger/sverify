### A left join's condition no longer guards an expression above the join

A report can now list "may raise" above a left join where it listed none. An
engine may evaluate a filter above a left join on pairs that the join's
condition rejects, so the condition no longer rules out a division or a cast
above the join ([#3993](https://github.com/AlexanderNenninger/sverify/issues/3993),
[#4019](https://github.com/AlexanderNenninger/sverify/issues/4019)). Guard the
expression itself with a `CASE`, or state a precondition on the column
([The raise set](rejections.md)). A postcondition the condition proves stays
proved: the rows the join returns still meet it.

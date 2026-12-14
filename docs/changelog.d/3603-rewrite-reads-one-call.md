### `to_sql` names a rewrite's preconditions in one checker call

`Report.to_sql(optimize=True)` names the preconditions the rewritten SQL rests
on. It used to ask the checker once per precondition. The checker now tries
them in turn on one request, so a contract with many preconditions writes its
SQL faster, with the same comment
([#3603](https://github.com/AlexanderNenninger/sverify/issues/3603)).

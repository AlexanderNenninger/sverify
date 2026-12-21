### SQL is not written for a postcondition checked only on the data

`Report.to_sql` and `Node.to_sql` refuse a plan whose postconditions are
checked on the output data (`on_unproved="check"`) rather than proved. `run`
withholds the rows that break them, and the SQL carries no such check, so it
would return those rows
([#4500](https://github.com/AlexanderNenninger/sverify/issues/4500)).

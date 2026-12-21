### A precondition that reads a column by position constrains that column

A precondition written as `_[2] != 0` now constrains the column at position 2
of the input as declared. Before, sverify left unread columns out of the plans
it checks. When one of them came before position 2, `_[2]` read a later column,
and a plan could be accepted under a precondition on the wrong column (#4628).

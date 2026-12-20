### A condition keeps the columns it reads

A contract's conditions are bound to the columns they read before sverify
leaves unread columns out of its plans. A positional condition such as
`_[2] > 0` binds once, over the table's declared schema, and a condition on a
column whose name has a space, such as `_["my s"].x > 0`, keeps that column:
it was left out and the condition failed to type-check (#4641).

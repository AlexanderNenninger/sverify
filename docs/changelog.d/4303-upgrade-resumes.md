### Upgrading computes only the stored nodes a fix can change

The first refresh after an upgrade used to compute every stored node again
when any fix changed what some plan computes. It now computes a node again
only where its plan calls a function the fix touches, or where a source's
`where` or a quarantining condition decides its rows. Between 0.11 and this
release those functions are `abs` of a double and a regular expression search.

A node that drops final time buckets resumes the same way on a sink that 0.11
or earlier wrote. Such a sink's record doesn't say
whether the source expired rows of its final buckets, and that stays unknown:
the node can't be computed again on it later, and a change of its plan is
refused. Write a changed node to a new sink and keep the old one as the record
([#4303](https://github.com/AlexanderNenninger/sverify/issues/4303)).

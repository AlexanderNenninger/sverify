### A stored transform that takes a table its query doesn't read resumes after a restart

Every restart computed such a node again. Over a source that no longer returns its old rows, such as `from_query` after a purge, the sink lost them. The node now goes on from its record, as it does without the unread table ([#6227](https://github.com/AlexanderNenninger/sverify/issues/6227)).

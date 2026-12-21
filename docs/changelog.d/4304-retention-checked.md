### Whole-table checks keep their view's retired buckets

A view whose `unique` or `max_rows` postcondition is checked at run time
(`on_unproved="check"`) no longer retires final time buckets. The check runs
on the view's state, and a retired bucket is only in the sink, so a check
could pass while the sink broke it. The retention report says why the view
keeps every bucket
([#4304](https://github.com/AlexanderNenninger/sverify/issues/4304)).

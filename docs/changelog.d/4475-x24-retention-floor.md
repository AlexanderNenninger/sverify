### Retention keeps buckets that a flooring cast could reach

A bucket over an instant cast to a naive timestamp of seconds or
milliseconds, such as `ts.cast("timestamp(0)").bucket(...)`, reads the
floored time. Where a bucket edge falls between two whole seconds or
milliseconds, a late row could floor into a bucket that sverify had already
retired. Sverify now retires such buckets only when every edge is a whole
step, and otherwise says why it keeps them
([#4475](https://github.com/AlexanderNenninger/sverify/issues/4475)).

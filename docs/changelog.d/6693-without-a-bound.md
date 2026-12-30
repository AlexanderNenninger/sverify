### The stop after `arrives_within` is removed names its cause

Once the source has deleted rows of a final time bucket, a node whose `arrives_within` you removed can't go on in its
sink, which has the only copy. The error blamed a change of the source, also where new rows were all in open buckets
([#6693](https://github.com/AlexanderNenninger/sverify/issues/6693)). It now says how many rows the source deleted, and
to put `arrives_within` back or write to a new sink.

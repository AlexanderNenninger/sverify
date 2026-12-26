### Known issue: a source of your own can lose its first batch

If the first `read()` of a source of your own returns a record batch reader or an Arrow stream, and the source
declares no `schema=`, its first batch is lost without a message, in a proved node too
([#5728](https://github.com/AlexanderNenninger/sverify/issues/5728)). The sink then holds the rows of later
batches only, and starting the job again doesn't repair it.

Declare `schema=`, or return an Arrow table. Both kept every row.

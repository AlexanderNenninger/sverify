### Restarts read sources from the right place

Restarting a job could resume over rows its source no longer holds, or
read rows its sink already had
([#4320](https://github.com/AlexanderNenninger/sverify/issues/4320)):

- When a recorded cursor no longer restores and the source's first read is
  empty, the job no longer resumes the sink's old rows. It recomputes.
- `from_query` records its cursor with its column, `{"on": ..., "value": ...}`.
  A job restarted with another `cursor_on` reads the whole table once.
  A sink written before this change also reads it once.
- A nanosecond cursor restores with its nanoseconds, so the last row is not
  read again.
- `from_query` refuses a row whose `cursor_on` is NULL: no later read
  returns it, and an all-NULL batch was read again on every refresh.
- `refresh(audit=True)` takes a `from_query` source whose `fn(None)`
  returns None.

### The hint for a rank out of range names the row cap

When a cast of `ROW_NUMBER`, `RANK`, `DENSE_RANK` or `NTILE` may be out of
range, the report's hint now says that the value is at most the rows its
window reads, and names the `sv.max_rows(n)` that proves it, such as
`sv.max_rows(2**31 - 1)` for a cast to `INTEGER`. It used to say that no bound
on an input column rules the failure out
([#4770](https://github.com/AlexanderNenninger/sverify/issues/4770)).

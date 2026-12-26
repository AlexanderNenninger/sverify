### A saved report never reads back stronger than it was written (#6007, #6009, #5971)

- A report's JSON with its assumed checks removed read back as `PROVED`,
  although it still said `proved_with_checks`. `Report.from_json` now
  refuses a document whose `verdict` isn't what its findings add up to
  (#6007).
- A report read back keeps what it lost before (#6009): whether a
  postcondition is unproved only because of ties, what it depends on
  (`Postcondition.depends`), the theorems that cover an exact run
  (`Route.exact_run`), and that an assumed issue is an error. The format
  stays 7: the new keys are optional.
- `sverify refresh --format json` no longer says `"status": "proved"` for a
  node that ran unverified (`on_unproved="warn"`). The status is
  `unverified`; it's `checked` where a postcondition is only checked on the
  data, also for `sverify check`. Each node has its own `status` (`StageRefresh.status`), and an
  unverified node's line says "unverified". The exit codes stay (#5971).

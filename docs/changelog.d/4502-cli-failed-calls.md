### `sverify` reports a failed call in the format you asked for

`sverify check --format sarif`, `junit` or `github` now prints a call that
fails before the check (a missing file, a bad `--memory-limit`, a missing
`sverify-dbt`) as a finding in that format, as it does for several targets.
An argument error with `--format json` prints a JSON document, `explain` and
`refresh` take `text` and `json` only, and text output says `usage:` for a bad
memory limit. A malformed YAML schema file exits 2, as a malformed JSON one does, and a file the
pipeline itself opens and cannot find exits 8. A refresh stopped by an unproved
upstream node exits 1, and a transform that raised no longer gets a false
timeout finding. What a pipeline prints while `check` imports it goes
to stderr with `--format json`, `sarif`, `junit` or `github` (#4502).

With exit code 0, the `status` in the JSON of `sverify-dbt check` (and of `sverify check` on a dbt project) is `proved` only if every test and constraint is proved. A job that compares it with `"proved"` now fails for a project with unproved tests. To accept what `--fail-on` accepts, test the exit code, which stays the same:

```bash
sverify-dbt check --format json > check.json || exit 1
```

The `status` of `sverify explain --format json` is `ok`, and so is `sverify.cli.ExitCode.PROVED.status`. `Meaning.line()` takes no argument any more.

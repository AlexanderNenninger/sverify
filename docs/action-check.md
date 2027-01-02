# Check action

`distribution/github-action/` is a composite GitHub Action. It installs sverify, runs `sverify check --format sarif` on the targets, and uploads the findings to code scanning, so they mark the pull request's lines. The job exits with the worst of the targets' codes.

## Set up a minimal workflow

```yaml
name: sverify
on: pull_request
permissions:
  contents: read
  security-events: write
jobs:
  check:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: AlexanderNenninger/sverify/distribution/github-action@v0.13.3
        with:
          targets: pipelines/orders.py pipelines/revenue.py
          require-proved: "true"
```

The action imports each target, as `sverify check` does, which runs the file's top-level code but no pipeline: `refresh()` raises while a file is checked ([`_discover.py`](../python/src/sverify/cli/_discover.py)). A target that imports other packages needs them installed first, in a step before the action ([the pipelines template](templates/pipelines/.github/workflows/check.yml) installs its `requirements.txt` there). The action installs sverify itself.

## What it does

1. Installs Python (`python-version`) and sverify from PyPI, with the `extras`.
2. For a dbt project among the targets, installs sverify-dbt at the same version and the `dbt-adapter`.
3. Stops with exit code 2 if sverify is older than 0.10.0.
4. Runs `sverify check --format sarif` once on all files, and `dbt deps`, `dbt compile` and `sverify-dbt check --format sarif` on each dbt project.
5. Deletes a file that an earlier invocation left at `sarif-file`, merges the logs into one SARIF run there, and names the file in the output `sarif-file`. A check that produced no valid log writes none, and the output is empty.
6. Uploads the file that the output names to code scanning in the category `sverify`, also after a failed check, unless `upload` is `"false"`. Without a file it uploads nothing.

## Targets

`targets` takes one or more of:

- a pipeline file, `pipelines/orders.py`, or one node of it, `pipelines/orders.py:paid`;
- the directory of a dbt project, the one that holds `dbt_project.yml`.

A `.sql` file is not a target yet: `sverify check` needs `--schema FILE` for one ([`_sql.py`](../python/src/sverify/cli/_sql.py)), and the action has no input to pass it. Run `sverify check query.sql --schema schema.json` in a step of its own.

## Inputs

<!-- action-inputs: distribution/github-action/action.yml -->

## Outputs

<!-- action-outputs: distribution/github-action/action.yml -->

The exit codes are those of `sverify check`, from 0 for proved to 8 for an error. [Checking without running, and the command line](how-to-command-line.md#in-github-actions) lists them, and `sverify explain <code>` says what a finding's code means.

## What it produces

The action writes a SARIF 2.1.0 log in one run, since code scanning takes one run per category. It has one rule per finding code, with the text `sverify explain` gives, and a result per finding on the line of the transform. A transform's first `needs` result contains a fix: the edits `sverify check --fix` makes to its `requires=` ([the formats](how-to-command-line.md#in-github-actions)).

In a public repository, code scanning shows the results on the pull request's lines. A private repository needs GitHub Code Security for it, and `actions: read` as well ([the template's check workflow](templates/pipelines/.github/workflows/check.yml) says so). Without code scanning, set `upload: "false"` and run `sverify check --format github` in a step of your own: it prints one annotation per finding, which GitHub shows on the line in any repository.

For a dbt project, the findings join the SARIF with their paths from the repository's root. With `selectors` on, the action writes the selector `sverify_proved` to the project's `selectors.yml` and lists its tests in the job summary: the proved ones that `dbt build --exclude selector:sverify_proved` skips. `require-proved` does not apply to a dbt project: sverify-dbt fails a job on a contract that does not match ([sverify-dbt](../dbt/README.md)). [Checking a dbt project](how-to-dbt.md) has the rest.

## Versions and pinning

The action is in the sverify repository, so each release tag holds the action as released with that version: the tag `v<version>` holds the action of sverify `<version>`. The repository has the fixed tags of [its releases](https://github.com/AlexanderNenninger/sverify/tags) and no moving tag such as `v0` or `v0.10`. A workflow that pins a release tag gets the same action each run. A full commit SHA pins it as tightly as GitHub allows. The action pins its own steps, `actions/setup-python` and `github/codeql-action/upload-sarif`, to commit SHAs.

The `version` input names the sverify and sverify-dbt to install. Its default at a release tag is that release, so a workflow pinned to `v<version>` runs one fixed pair, and the action's scripts read the formats that release wrote. `version: latest` installs the newest release instead, and a version number installs that one. On a branch such as `main`, which names no release, the default is the latest release. The release script writes the default into `action.yml` on the release branch. A tag cannot change once it is released: `@v0.11.0` and earlier install the latest unless `version:` is set, so set it to freeze their pair. The action needs sverify 0.10.0 or later and sverify-dbt at the same version for a dbt project. It checks the installed version first, fails once and names the minimum. A project on sverify below 0.10.0 uses the action at that release's own tag.

`source` installs something else in place of sverify (a wheel or a checkout, for testing a build) and leaves `version` and `extras` unused.

## Permissions and forks

The job needs `contents: read` to check out the repository and `security-events: write` to upload. A pull request from a fork has a read-only token and cannot upload: set `upload: "false"` for it. Run the action under `pull_request`, never `pull_request_target`: it imports the target files, which on a fork are untrusted code.

The action compiles into a directory of its own and copies the project's `target/catalog.json` there, so run `dbt docs generate` before the action if seeds or sources take their column types from it. A dbt project's `dbt compile` connects to the warehouse with the project's profile, so a warehouse adapter needs its credentials in the job's environment.

## Where next

- [Checking without running, and the command line](how-to-command-line.md) has the `check` command the action runs.
- [The pipelines template](templates/pipelines/README.md) runs the action on every pull request with `require-proved`.
- [`dbt/examples/jaffle_shop_ci`](../dbt/examples/jaffle_shop_ci/README.md) runs it on a dbt project.
- [The container image](image.md) runs the same checks where Actions is not the runner.

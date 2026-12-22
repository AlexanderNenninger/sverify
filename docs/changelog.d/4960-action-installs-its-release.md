### The check action installs its own release

At a release tag, `distribution/github-action` installs that release of `sverify` and `sverify-dbt` when `version:` is empty, so a workflow pinned to `@v<version>` runs one fixed pair. `version: latest` floats to the newest release, and a number installs that one. On a branch the default is still the latest release. Tags up to `v0.11.0` cannot change: set `version:` there to freeze the pair ([#4960](https://github.com/AlexanderNenninger/sverify/issues/4960); [the action](action-check.md#versions-and-pinning)).

### `sverify[snowflake]` installs: the release publishes `sverify-snowflake`

- The Wheels workflow builds `sverify-snowflake` as a wheel per platform, with its
  checker, checks it in the `packages` job and uploads it from the `pypi-snowflake`
  environment with the other engine packages
  ([#4256](https://github.com/AlexanderNenninger/sverify/issues/4256)). Before, the
  extra pinned a package no release published.
- The package has no sdist: its checker builds against the repository's Lean
  project, which an sdist does not hold. Building from one now stops with a message
  that says so.

# Changelog fragments

Each PR that changes something a user notices adds **one file here** instead of
editing `CHANGELOG.md`, so parallel PRs don't conflict at the top of the
changelog.

- **Name:** `<issue or PR number>-<short-slug>.md`, for example `257-no-new-nans.md`.
- **Content:** the entry exactly as it should appear under the release's
  heading, starting with a `### Title` line, in the CHANGELOG's style (what
  changed for the user, with issue links).
- **Sections:** from 1.0 on, a fragment that deprecates a name or form
  starts with `### Deprecated: <title>`, and one that removes a deprecated
  form with `### Removed: <title>`, naming the release that deprecated it.
  A deprecation also adds its migration note to `docs/upgrading.md`
  ([Deprecations](../stability.md#deprecations)). The release puts these
  first in its section.
- **Links:** relative to `docs/`, where `CHANGELOG.md` is: `decisions.md#d76-…`
  for a page beside it, `../engines/duckdb/facts/….json` for a file outside
  `docs/`.
- **Migration notes:** a breaking change also adds a fragment to
  `docs/upgrading.d/` ([its README](../upgrading.d/README.md)), never an edit
  of `docs/upgrading.md`.
- **At release** (`.claude/skills/release-sverify/SKILL.md`): the fragments
  are appended in file-name order under the release's section of
  `CHANGELOG.md` and then deleted, in the version-bump PR.

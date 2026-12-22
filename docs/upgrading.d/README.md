# Upgrading fragments

Each PR that breaks something a user must change adds **one file here** instead
of editing `docs/upgrading.md`, so parallel PRs don't conflict in its
"After <release>" section. Notes already in that section stay where they are.

- **Name:** `<issue or PR number>-<short-slug>.md`, for example
  `5031-sql-tables-mapping.md`.
- **Content:** the migration note exactly as it should appear in the section:
  one or more paragraphs, with what to write in its place and an example,
  and links relative to `docs/`. No heading. The note of a change that also
  has a changelog fragment says the same thing in the reader's terms; the
  changelog lists the change, this says how to move.
- **Who writes one:** a PR that breaks a name, a call, a format or a default,
  or that deprecates one ([Deprecations](../stability.md#deprecations)).
- **At release** (`.claude/skills/release-sverify/SKILL.md`): the fragments are
  appended in file-name order at the end of the section "After <last
  release>", which is renamed "From <last release> to <version>"; then they
  are deleted, in the version-bump PR. The site shows the notes from the
  release on.

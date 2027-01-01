---
name: release-sverify
description: Release a new version of sverify, sverify-dbt and the engine packages to PyPI, at one version, with the docs site and molab notebooks. Use when asked to release, publish or tag a version (e.g. "release 0.3.0", "cut a release", "publish to PyPI"), or to check on or repair a release that's in progress. Covers the readiness check, the version-bump PR, the v* tag that triggers the Wheels and Docs workflows, and the checks afterwards.
argument-hint: "Optional: the version to release (e.g. 0.3.0)"
---

# Release sverify

A release is a `v<version>` tag on a release branch, `release/<major>.<minor>`, cut from `main`. It releases six packages at that one version: `sverify` (`python/`), `sverify-dbt` (`dbt/`, #732) and the engine packages `sverify-duckdb`, `sverify-polars`, `sverify-spark` and `sverify-snowflake` (`engines/<engine>/`, #1189). sverify pins `sverify-duckdb==<version>` and its extras pin the other three; each of the four pins `sverify==<version>`. `engines/fabric/` gets the version bump too, but no workflow builds or publishes it yet. The tag triggers two workflows:

- **Wheels** (`.github/workflows/wheels.yml`):
  1. `build` builds sverify's wheels for Linux and macOS, an sdist and the engine packages (Snowflake's as a wheel per platform, with its checker, and no sdist); `build-dbt` builds sverify-dbt's sdist and wheel (pure Python) and runs its CLI against the Linux sverify wheel.
  2. The install checks: `test-pythons` tests the installed wheel on Python 3.12–3.15, `packages` installs each package combination and checks the pins, `extras` installs each extra alone, `dbt-demo` runs the launch demo and `notebooks-wheels` runs the tour against the run's wheels.
  3. `publish-engines` uploads each engine package from its own environment (`pypi-<engine>`), after all the checks and after checking that the tag matches every package's version and pins (`set_version.py --check`) and that `vars.PUBLISH_ENGINES` is `true`. Then `publish` uploads sverify and sverify-dbt (`pypi` environment). Only a tag's push publishes: a manual run never does, also on a tag.
  4. `publish-notebooks` waits until PyPI serves all five packages, rewrites the notebooks to pin that version from PyPI, runs them, and commits them to the `published` branch, where the README's molab links point.
- **Docs** (`.github/workflows/docs.yml`): starts when Wheels ends on the tag, builds the Great Docs site (API reference, agent skills, `llms.txt`) and deploys it to GitHub Pages. It lists only the releases PyPI serves, so a tag whose `publish` failed leaves the site's latest version as it was.

**Publishing to PyPI can't be undone:** a version number can never be uploaded again. Never push a tag without the user's explicit go-ahead in this conversation.

## 1. Readiness check

Report each of these to the user before going on:

```bash
git fetch origin --tags
git tag --list 'v*' | sort -V | tail -3                       # last releases
sed -n 's/^version = "\(.*\)"/\1/p' python/pyproject.toml     # current version (on main)
gh pr list --state open                                       # anything meant to be in it?
gh run list --workflow ci.yml --branch main --limit 1         # main green?
gh api repos/AlexanderNenninger/sverify/pages --jq .build_type   # "workflow"
gh api repos/AlexanderNenninger/sverify/environments/github-pages/deployment-branch-policies \
  --jq '.branch_policies[]|"\(.type) \(.name)"'                  # must include "tag v*"
```

- **Open PRs:** ask which belong in the release. Those must merge first.
- **CI** (`ci.yml`) must be green on `main` where the release branch is cut, and later on the release branch's head, the commit that gets tagged (step 3). The Wheels dry run builds no theorems and runs no axioms audit; `ci.yml` does.
- **No mismatch without an explanation** (#747): the latest Nightly fuzz run's `fuzz-report.md` (`gh run download <run> -n fuzz-ledger`) says `unexplained: 0`, `closed-issue rules: 0` and `incomplete: 0` (a night that lost a batch or stopped early is not a clean one, V26), and the `evidence` job of main's latest CI run warned on no gate. No job of that run warns "Replay ledgers are behind" (#6949); otherwise run the command that it names. Otherwise, file an issue for each unexplained signature or drifted test (repro and milestone) and add its rule or ledger entry, or ask the user whether the release waits.
- **The random SQL search** (#5401): run it for 20 minutes on the release's code, beside the fuzz run. It found a wrong value (#5398) less than an hour before the 0.12.0 tag.
- **Wide queries:** time a few against the last release (a `describe()` of 100 columns, a `SUM` and an `AVG` of each of 80), since no gate does. A script that compares two releases asserts the installed version on both sides and sets `SVERIFY_CACHE=off`. That is not enough: a second check of the same query in one process is answered from memory, so it runs each query once per process, or gives each repetition a query of its own.
- **Compatibility by hand** (below) runs before the dry run, and its result goes into the release notes.
- **A cutoff for late finds:** name the day and hour after which a find goes into the known issues and not into the branch, before the cut.
- **`docs/CHANGELOG.md`** gets the release's section from the fragments in `docs/changelog.d/` (one file per PR; see its README), plus anything already under `## Unreleased`. Check them against what's merged since the last tag (`git log v<last>..origin/main --merges --oneline`). If the release breaks the public API, the section lists the moves.
- **Pages** must be turned on with "GitHub Actions" as the source. If `build_type` isn't `workflow`, ask the user to turn it on. Its `github-pages` environment must also allow `v*` tags to deploy: GitHub's default allows only `main`, and the deploy then fails with "Tag … is not allowed to deploy to github-pages due to environment protection rules". If the `tag v*` policy is missing, ask the user before adding it with `gh api -X POST …/environments/github-pages/deployment-branch-policies -f name='v*' -f type=tag`.
- **PyPI for sverify-dbt:** its first release needs a trusted publisher for the project `sverify-dbt` on PyPI (this repository, workflow `wheels.yml`, environment `pypi`), as `sverify` has; a pending publisher works before the project exists. Ask the user to add it if `pip index versions sverify-dbt` finds nothing and they haven't.
- **Engine packages** (`engines/<engine>/`, #1189): each goes out at sverify's version, and sverify's extras pin it (`sverify[polars]` pins `sverify-polars`), so a release whose engine packages are not on PyPI ships extras that cannot install. Refuse to tag until the repository variable `PUBLISH_ENGINES` is `true` (`gh variable get PUBLISH_ENGINES`): it says the user has added a trusted publisher on PyPI for each engine project, each with an environment of its own, since PyPI takes one pending publisher per repository, workflow and environment: `sverify-polars` → `pypi-polars`, `sverify-spark` → `pypi-spark`, `sverify-duckdb` → `pypi-duckdb`, `sverify-snowflake` → `pypi-snowflake` (owner `AlexanderNenninger`, repository `sverify`, workflow `wheels.yml`; a pending publisher works before the project exists). Before the first release under a new repository name, ask the user to check each of the six publishers names this repository and the right environment: a wrong one fails the upload's OIDC exchange. `publish-engines` uploads each engine package from its environment first, then `publish` uploads sverify and sverify-dbt from `pypi`. If the variable is unset, tell the user which projects need a publisher, and set the variable only after they say it's done (`gh variable set PUBLISH_ENGINES --body true`). `publish-engines` checks it too: without it, the tag publishes nothing.
- **Stability** ([docs/stability.md](../../../docs/stability.md), "Deprecations"): every soundness fix that refuses a proof names an engine fact or an upstream record. Within 1.x a break of the formats or a tightening of the reference semantics waits for 2.0, so hold back a PR that does either and tell the user. Before 1.0, every entry under "Breaking changes" has a migration note, what to write instead with an example, and a unit test of the old form. From 1.0 on, the section has no "Breaking changes"; it reads two others:
  - "Deprecated": each entry names the replacement, `docs/upgrading.md` has its migration note with an example, and a test asserts that the old form warns (`SverifyDeprecationWarning`, through `sverify._unsupported.warn_deprecated`) and still works.
  - "Removed": each entry names the release that deprecated it. Hold back a removal unless this release is at least two minor releases after that one and its date at least six months after that release's tag (`git log -1 --format=%cs v<that release>`). A test asserts that the old form raises.
  - A change to what `PLUGIN_API` versions was deprecated in the previous minor release, and this release bumps `PLUGIN_API`.
- **1.0 only:** the changelog's section lists every move since 0.10, and `docs/stability.md` drops its "Status" paragraph, the prototype's rule that a name may go without notice.
- **Version:** if the user gave none, propose one by [semver](https://semver.org) for 0.x: minor for new features or breaking changes, patch for fixes only.

## 2. Release branch and version bump

Main never freezes for a release. Cut a release branch from main, and do all the release work there:

```bash
git fetch origin
git push origin origin/main:refs/heads/release/<major>.<minor>   # e.g. release/0.8
```

CI treats `release/*` as main: pushes to it and pull requests into it run everything. The batch merger keeps merging into main meanwhile; nothing reaches the release branch unless a PR targets it.

The version bump is a PR into the release branch:

```bash
git switch -c release-<version> origin/release/<major>.<minor>
poe release-set-version <version>
#   every place (the version of python/, dbt/ and each engine package, and
#   the `==` pins between them, and the check action's @v<version> in the
#   guides, CONTRIBUTING.md, the pipeline template and the dbt example, and the
#   default of the action's `version` input, which main keeps empty; ci.yml's `action`
#   job passes `version: latest` in its matrix, so the release leg doesn't ask PyPI for
#   the release before it is published);
#   main carries `<next minor>.0.dev0` (#1606)
# the READMEs of python/, dbt/ and engines/<engine>/ (the PyPI pages): poe release-pin-links <version>
#   points their blob/main and tree/main links, or an earlier tag's, at the tag
# docs/CHANGELOG.md: rename "## Unreleased" to "## <version> (<YYYY-MM-DD>)", append the
#   docs/changelog.d/*.md fragments (file-name order) under it, then git rm the fragments
#   (keep docs/changelog.d/README.md)
# docs/upgrading.md: append the docs/upgrading.d/*.md fragments (file-name order) at the end of
#   "## After <last release>", rename that heading to "## From <last release> to <version>",
#   then git rm the fragments (keep docs/upgrading.d/README.md); the section's own notes stay
uv lock                              # the root lock: only the members' own versions change
# Install the new versions without a lake build: the hook links the checker you
# have (a sibling worktree's will do) instead of building one. A plain `uv sync`
# or `uv run` rebuilds the package with a full `lake build`.
SVERIFY_PREBUILT_CHECKER="$PWD/.lake/build/bin/substrait-check" uv sync
cd python
../.venv/bin/python -m sverify_dev.formats tests/formats/<version>   # the formats this release writes
../.venv/bin/python -m sverify_dev.stored_plans tests/formats/<version>/plans.json   # its plans' stored forms
../.venv/bin/pytest tests/test_formats.py tests/test_stored_plans.py && cd ..   # every earlier release's still read
git add python/tests/formats/<version>
git diff --stat                      # these files, the removed fragments and the fixtures
git commit -am "Release <version>"
git push -u origin release-<version>
gh pr create --base release/<major>.<minor> --title "Release <version>" --body "…"
```

A pull request into `release/*`, or from a `release-*` branch, runs the Wheels workflow's whole installed-wheel test, so a test the wheel fails shows up here. Merge the PR once it's green. Fixes the release needs go to the release branch the same way, as PRs into it.

## 3. Dry run, then tag

Before tagging, run the Wheels workflow by hand on the release branch. A manual run builds and tests every platform and Python version as a tag does, but never publishes, because only a `v*` tag's push publishes:

```bash
gh workflow run wheels.yml --ref release/<major>.<minor>
gh run list --workflow wheels.yml --branch release/<major>.<minor> --limit 1   # wait until green
gh run list --workflow ci.yml --branch release/<major>.<minor> --limit 1       # green on the same head
```

The engine packages pin the exact sverify of their release, so a patch release must upgrade them together. From the dry run's wheels, in a fresh environment, check both ways to upgrade (download the run's wheels into `wheels/`; install the previous release first, `sverify`, `sverify-duckdb` and `sverify-spark`):

```bash
pip install -U --no-index --find-links wheels sverify; pip check          # fails: sverify-spark still at the old version
pip install -U --no-index --find-links wheels sverify sverify-spark; pip check   # passes, every package at the new version
```

The first failing is expected, and the upgrading note says so; if it passes, or the second fails, a pin is wrong. Downloading the wheels needs the user's yes.

Only after the user says to release, and with the dry run and `ci.yml` green on the release branch's head:

```bash
git fetch origin
git show origin/release/<major>.<minor>:python/pyproject.toml | grep '^version'   # must be <version>
sha=$(git rev-parse origin/release/<major>.<minor>)
git -c user.name="<name>" -c user.email="<id>+<login>@users.noreply.github.com" \
  tag -a v<version> "$sha" -m "sverify <version>

See docs/CHANGELOG.md."
git push origin v<version>
gh run list --branch v<version>                                # Wheels started; Docs starts when it ends
```

Tag the commit the dry run tested.

Then merge the release branch back into main, so main gets the folded changelog, and reopen main at the next development version (#1606: main never carries a release's version, so a build from main cannot be mistaken for the release on PyPI). List the release branch's code PRs (`git log --first-parent origin/main..origin/release/<major>.<minor>`) with their twins on main. If each has one, main's tree wins for code and tests, and a release PR without a twin is a finding: tell the coordinator, since main lacks a fix. Disable rerere in the trial merges (`git -c rerere.enabled=false merge …`), since a recorded "main's side wins" would drop another session's code in a later merge.

```bash
git switch -c merge-back-<version> origin/main
git -c rerere.enabled=false merge --no-commit --no-ff origin/release/<major>.<minor>   # conflicts: expected
git read-tree -u --reset origin/main        # main's tree, also where git merged cleanly
# take from the release: docs/CHANGELOG.md (its sections before the new one must equal main's),
#   docs/upgrading.md (a three-way merge from the cut), the action tag in the guides, then git rm
#   the fragments the release folded and main hasn't edited since the cut, and any fragment of main's
#   whose fix the section says already
poe release-set-version <major>.<minor+1>.0.dev0   # e.g. 0.9.0.dev0
poe release-pin-links <version> --unpin           # the READMEs' links point at main again
uv lock                                           # the root lock, every member
git commit -am "Merge release <version> into main"
gh pr create --base main --title "Merge release <version> into main" --body "…"
```

The body proves it: `git diff origin/main HEAD -- python/src engines dbt/src analysis core frontend SubstraitLean '*.lean'` shows version strings only, and each test the release's code PRs added has a test of that name, or its successor, on main. Merge it with a merge commit (it goes through a batch like any other). Editing `pyproject.toml` and `uv.lock` makes every worktree's next `uv run` rebuild, so announce the merge and tell sessions to use `.venv` tools. Keep the release branch for patch releases (`<major>.<minor>.<patch+1>`): their fixes go into it by PR, the version bump is the same `set_version.py` call, and the merge-back works as above.

## 4. Afterwards

The macOS wheel jobs can wait a long time for runners, so the publish may take a while. Don't poll in a loop. Check when asked, or on the next wake-up.

- **Wheels:** every job green, then `pip index versions <package>` (or `https://pypi.org/project/<package>/`) shows the version for each of the six: `sverify`, `sverify-dbt`, `sverify-duckdb`, `sverify-polars`, `sverify-spark` and `sverify-snowflake`.
- **Notebooks:** the `published` branch has a commit for the version, and its README says `sverify <version>`. A `published` branch behind PyPI sends molab readers to old notebooks, so treat a failed `publish-notebooks` like a failed `publish`: tell the user at once. Ask the user to open one notebook from it on molab and press Run, since CI can't check that molab installs and runs it.
- **Docs:** <https://alexandernenninger.github.io/sverify/> shows the version, and its Skills page lists the skills. If it still shows the last release once the Docs run has ended, look at the run's conclusion: a cancelled run deploys nothing and says so nowhere (#5447). Start Docs by hand (`gh workflow run docs.yml`).
- Optionally create the GitHub release from the changelog section: `gh release create v<version> --notes-file <section>`. Ask first, since it notifies watchers. A known issue found after the tag goes into the release's text and, through the merge-back, into main's changelog.

## Compatibility by hand

Before the dry run, one refresh and one read of the contract record on each store and catalog the
template's [compatibility page](../../../docs/templates/pipelines/docs/compatibility.md) lists as
checked by hand: MinIO with the open-source Unity Catalog (the homelab stack), Databricks Unity
Catalog, AWS Glue, S3 Tables and Snowflake Open Catalog. Update the page's rows for what passed,
and name what failed in the release notes. A failure does not block the release.

## When something fails

- **`publish-engines` says a package is at another version, or doesn't pin this sverify:** the bump missed a `pyproject.toml`. Nothing was uploaded; handle it as a tag that doesn't match.
- **`publish-engines` says the tag doesn't match the version:** the bump didn't land in the tagged commit. Nothing was uploaded. Delete the tag (`git push origin :refs/tags/v<version>` and `git tag -d v<version>`), fix it, and tag again. Ask the user first, since deleting a pushed tag is visible.
- **`publish-engines` fails on an upload** (an OIDC or "invalid publisher" error names the project or environment): sverify and sverify-dbt were not uploaded, since `publish` waits for every engine; the engines whose jobs passed are on PyPI. Ask the user to fix that project's trusted publisher on PyPI (repository `sverify`, workflow `wheels.yml`, environment `pypi-<engine>`), then re-run the failed jobs (`gh run rerun <run> --failed`): the engines already up are not uploaded again, and `publish` follows.
- **`build` or an install check (`test-pythons`, `packages`, `extras`, `dbt-demo`, `notebooks-wheels`) fails:** nothing was uploaded. If the failure is a flaky test and the tagged code needs no change, re-run the failed jobs (`gh run rerun <run> --failed`); a passing re-run publishes. Otherwise fix it on the release branch through a PR, run the dry run again, and tag the next patch version there. Don't move a tag that others may have fetched without asking.
- **`publish` succeeded but `publish-notebooks` failed:** PyPI already has the version, so don't re-tag. Re-run only the notebook publish with **Actions → Wheels → Run workflow** and `notebooks: <version>` (`dry_run: true` first, to check without pushing).
- **Docs failed:** run the Docs workflow by hand (`gh workflow run docs.yml`). The package itself is unaffected.
- **A tag whose `publish` failed:** the site keeps the last release PyPI serves. The Docs run after the fixed release's Wheels run lists the new version; check the site afterwards.
- **A broken release is already on PyPI:** release a fixed patch version. Yanking (`pip`'s yank on PyPI) is for the user to decide.

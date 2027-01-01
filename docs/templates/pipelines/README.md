# Pipelines

This template holds data pipelines you can build from your phone. You ask
for a table, Claude writes the pipeline and opens a pull request, and
[sverify](https://github.com/AlexanderNenninger/sverify) proves its
contract before any data moves. Merging deploys it. GitHub Actions refresh
it on a schedule and publish a catalog of what's stored. Everything runs on
GitHub.

The worked example, [`pipelines/gdp.py`](pipelines/gdp.py), keeps GDP and
its components from Eurostat's `nama_10_gdp` up to date, with a key of
`(geo, unit, na_item, time)` and the values and flags checked on every
refresh.

## First run

The template is the `docs/templates/pipelines/` folder of the sverify
repository. Copy it into a repository of your own, with `git` and
[`gh`](https://cli.github.com/) signed in:

```bash
# skip: creates a GitHub repository
git clone --depth 1 https://github.com/AlexanderNenninger/sverify.git
cp -R sverify/docs/templates/pipelines my-pipelines
cd my-pipelines
git init -b main
git add -A
git commit -m "Pipelines from the sverify template"
gh repo create my-pipelines --public --source . --push
```

`gh` prints the new repository's URL. For a private repository, use
`--private`; [Where the data lives](#where-the-data-lives) lists what
changes. The copy includes
[`.devcontainer/`](.devcontainer/devcontainer.json), so Codespaces opens
it with sverify installed.

In the new repository on GitHub:

1. Settings, Pages, Source: GitHub Actions.
2. Actions, refresh, Run workflow. It writes the tables to the `data`
   branch, then the `pages` workflow publishes the catalog at
   `https://<you>.github.io/<repository>/`, one page per table with what
   its last commit's contract proves of its rows, its lineage, its freshness, a chart and a query box.
   Each pipeline also gets a status page for a phone, `status-<file>.html`:
   the last run, the rows each node wrote and stores, the contract and the
   next scheduled run.
3. Protect `main`: Settings, Rules, a ruleset for the default branch that
   requires a pull request and the `check` status check. Merging is then
   the approval of a proved contract.

From then on, `refresh` runs daily ([`refresh.yml`](.github/workflows/refresh.yml)),
after a check: a failed check stops it before any table is written. A
transform with `on_unproved="warn"` and a condition that isn't proved fails
the check, so it stops the refresh as well; `on_unproved="check"` checks
the rows as the run goes. A failed refresh opens an issue labelled `pipeline-alert` that the
next good refresh closes ([`alerts.yml`](.github/workflows/alerts.yml)).

## A pipeline from your phone

Open Claude Code in the Claude app, pick this repository and ask: "Add a
pipeline for Eurostat's unemployment rate by country, `une_rt_a`, with one
row per country, age, sex, unit and year." Claude probes the source, writes
`pipelines/<name>.py`, runs `sverify check` until it is proved, and opens a
pull request. On the pull request:

- `check` comments the contract in plain words: what the output guarantees,
  what each refresh checks on the data, and what is not proved. The findings
  mark the pull request's lines: through code scanning in a public repository,
  as annotations in a private one. A private repository with GitHub Code
  Security sets `UPLOAD: "true"` in
  [`check.yml`](.github/workflows/check.yml) to use code scanning too;
- `check` also writes each node as a Substrait plan, proved again from the
  plan as written, for a consumer that runs it itself: the run's
  `substrait-plans` artifact (`scripts/lake.py check --plans`);
- `preview` runs the pipeline on the real source into `staging/pr-<n>/` and
  links a preview catalog. It runs for a pull request from the same
  repository only, and the comment needs a token that may write to pull
  requests: a pull request from a fork gets neither. When the pull request
  closes, its tables leave the `data` branch; earlier commits keep them
  until the branch is squashed.

Merge it, and the next `refresh` builds the production tables from `main`.
When an alert issue opens, ask Claude to fix it from the issue's link.

## Using Claude

- Claude Code in the Claude app (mobile and web), the primary path:
  connect GitHub once and Claude Code works on this repository in a cloud
  sandbox. It comes with paid Claude plans and needs no API key.
  [`CLAUDE.md`](CLAUDE.md) and the skills in [`.claude/skills/`](.claude/skills)
  teach it the loop: probe, write, `sverify check --format json`,
  `sverify check --fix`, summary, pull request. Give the cloud
  environment network access to your sources.
- The Claude GitHub app and Action, the secondary path: mention `@claude`
  in an issue or pull request ([`claude.yml`](.github/workflows/claude.yml)).
  Install the app and add a repository secret, `ANTHROPIC_API_KEY` or
  `CLAUDE_CODE_OAUTH_TOKEN`.

Without Claude, everything else runs on pipelines you write: check,
preview, refresh, alerts and the catalog. Run `pytest` before a pull
request; [`tests/`](tests/test_pipelines.py) runs the workflows' steps on
a recorded response.

## Where the data lives

By default everything stays in your repository: Delta tables on the `data`
branch, in `production/` and `staging/pr-<n>/`. That suits small public
datasets. Its limits:

- GitHub refuses files over 100 MB and asks to keep a repository under a
  few GB ([GitHub's limits](https://docs.github.com/en/repositories/working-with-files/managing-large-files/about-large-files-on-github));
- each refresh adds a commit. The `data` branch is squashed into one commit
  after 30 (`SVERIFY_SQUASH_AFTER`, at most 100). Older Delta versions of a
  table are vacuumed every 10 commits, past `SVERIFY_KEEP_DAYS` (7), and its
  log keeps at least 30 days: a table nobody writes keeps its history;
- the tables are as public as the repository. A public repository's
  catalog reads the `data` branch's files; a private one's contains a copy.

An enterprise keeps its own store, catalog and orchestrator, and GitHub
stays the control plane for pull requests, checks, approvals and alerts.
The workflows reach your bucket on S3, GCS or Azure with
short-lived credentials, through OIDC. MinIO's keys come from OpenBao over
Tailscale, short-lived where its secrets engine mints them. R2 has no OIDC federation, so it takes a stored R2 API token,
which only a job whose store is R2 receives. The repository variables `SVERIFY_STORE` and
`SVERIFY_BUCKET` switch it on, and the workflows and the catalog stay the
same. [The enterprise guide](docs/for-enterprise.md) has the setup and the
variants coming next. One is AWS, Google Cloud and Azure end to end. The
other runs the refresh as a job in your cloud next to the bucket
(`where: cloud-job` in [`refresh.yml`](.github/workflows/refresh.yml)), once
the sverify container image exists
([#770](https://github.com/AlexanderNenninger/sverify/issues/770)).

## Stages and credentials

- The pull request branch is staging. `preview` runs in the GitHub
  environment `staging`, whose credentials write only `staging/`. On the
  `data` branch (the default store) there is one credential for the branch,
  so the boundary is the folder: `scripts/publish-data.sh` pushes only the
  stage's folder and fails on a change anywhere else. A bucket store makes
  the credential the boundary.
- Merging into `main` is the promotion. `refresh` runs the same code from
  `main` in the environment `production`, the only one that writes the
  production tables. Add required reviewers to `production` to approve
  each run from the GitHub app.
- No long-lived key is stored for S3, GCS, Azure or MinIO: the workflows
  log in through OIDC, and each environment's role reads the sources and
  writes only its stage. R2 is the exception: each environment stores an R2
  API token scoped to its own bucket
  ([the enterprise guide](docs/for-enterprise.md#cloudflare-r2)).
- A Claude Code session holds no lake credentials and reads only public
  sources while it probes.

## Files

- `pipelines/`: the pipelines; `_eurostat.py` and `_lake.py` are helpers.
- `pipelines.toml`: the engine `refresh` runs on, what it runs and what the catalog says.
- `scripts/lake.py`: the steps the workflows run (check, refresh, catalog).
- `catalog/`: the catalog's style and its DuckDB-WASM query box.
- `tests/`: the workflows' steps on recorded data.

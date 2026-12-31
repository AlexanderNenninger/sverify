# Container image

`distribution/docker/Dockerfile` builds an image with sverify and the DuckDB, Delta Lake and Iceberg extras, for CI that is not GitHub Actions and for refreshes run as jobs in your cloud. The wheel bundles the checker, so the image adds nothing to a release ([the Dockerfile](../distribution/docker/Dockerfile)).

## What is in it

- `python:3.12-slim`, pinned by its multi-platform digest (`linux/amd64` and `linux/arm64`).
- `sverify[delta,iceberg,duckdb]` at the version you pass as `VERSION`, with its dependencies at the versions of `uv.lock` when you run `constraints.sh` before the build (below).
- A user `sverify` (uid 1000), the working directory `/work` and `PYTHONUNBUFFERED=1`.
- The default command `sverify --help`.

Polars, Spark and dbt are not in it. Add them in your own image on top, with `pip install 'sverify[polars]'` and the like, which installs each engine package with its runtime ([the engines](engines.md)).

## Tags

No registry publishes the image yet ([#770](https://github.com/AlexanderNenninger/sverify/issues/770)), so it has no published name or tags. Build it from a release and tag it yourself. The Wheels workflow builds it from each run's wheels, checks the [pipelines template](templates/pipelines/README.md) in it on each platform, and pushes nothing (job `image` of [wheels.yml](../.github/workflows/wheels.yml)).

## Build it

```bash
# skip: builds a container image on the reader's machine
distribution/docker/constraints.sh
docker build --build-arg VERSION=0.10.1 --tag sverify distribution/docker
```

`constraints.sh` writes `uv.lock`'s versions for the image's extras to `distribution/docker/wheels/constraints.txt`. Without it, pip picks the newest dependencies. Wheels placed in `distribution/docker/wheels/` are found as well as PyPI's, so the build can use an unreleased version.

## Run it

Mount your project at `/work` and run the command as you would on the command line:

```bash
# skip: runs the image built above on the reader's files
docker run --rm --volume "$PWD:/work" sverify sverify check pipelines/orders.py
docker run --rm --volume "$PWD:/work" sverify sverify check --format sarif --require-proved pipelines/*.py
docker run --rm --volume "$PWD:/work" sverify sverify refresh pipelines/orders.py:paid
```

In these lines the first `sverify` is the image's name and the second the program. The exit code of `docker run` is the command's ([the codes](how-to-command-line.md#in-github-actions)). A Python script that calls `verify` runs as `docker run --rm --volume "$PWD:/work" sverify python my_script.py`.

The container writes as uid 1000. Files it creates in the mounted directory belong to that user, and a command that writes fails in a read-only project. Run as your own user to keep the files yours. `--env HOME=/tmp` gives that user a writable home, which it has no entry for in the image:

```bash
# skip: runs the image built above on the reader's files
docker run --rm --user "$(id -u):$(id -g)" --env HOME=/tmp --volume "$PWD:/work" sverify \
  python scripts/lake.py check --require-proved --out check.json --plans plans
```

The Wheels workflow runs this command to check the template's pipelines in the image.

## Where next

- [Install](how-to-install.md) has the extras and the wheels the image is built from.
- [The check action](action-check.md) runs the same `check` on GitHub Actions.
- [The pipelines template](templates/pipelines/README.md) describes the refresh as a job in your cloud, which this image is for; its `scripts/cloud-job.sh` waits for a published image.

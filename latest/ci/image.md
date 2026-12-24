# Container image

<style>
main table, main .gd-table-scroll > table {
  table-layout: fixed; width: 100% !important; min-width: 0; font-size: 0.85rem;
}
main table th, main table td {
  overflow-wrap: anywhere; white-space: normal; vertical-align: top;
}
main table code { white-space: normal; }
main :not(pre) > code { font-size: 0.875em !important; line-height: inherit; }
main section.level2 {
  border-top: 1px solid var(--bs-border-color, #dee2e6);
  margin-top: 2.25rem; padding-top: 0.75rem;
}
</style>

`distribution/docker/Dockerfile` builds an image with sverify and the DuckDB, Delta Lake and Iceberg extras, for CI that is not GitHub Actions and for refreshes run as jobs in your cloud. The wheel bundles the checker, so the image adds nothing to a release ([the Dockerfile](https://github.com/AlexanderNenninger/sverify/blob/v0.12.0/distribution/docker/Dockerfile)).


# What is in it

- `python:3.12-slim`, pinned by its multi-platform digest (`linux/amd64` and `linux/arm64`).
- `sverify[delta,iceberg,duckdb]` at the version you pass as `VERSION`, with its dependencies at the versions of `uv.lock` when you run `constraints.sh` before the build (below).
- A user [sverify](../reference/io.Stored.md#sverify.io.Stored.sverify) (uid 1000), the working directory `/work` and `PYTHONUNBUFFERED=1`.
- The default command `sverify --help`.

Polars, Spark and dbt are not in it. Add them in your own image on top, with `pip install 'sverify[polars]'` and the like, which installs each engine package with its runtime ([the engines](../design/engines.md)).


# Tags

No registry publishes the image yet ([\#770](https://github.com/AlexanderNenninger/sverify/issues/770)), so it has no published name or tags. Build it from a release and tag it yourself. The Wheels workflow builds it from each run's wheels, checks the [pipelines template](https://github.com/AlexanderNenninger/sverify/blob/v0.12.0/docs/templates/pipelines/README.md) in it on each platform, and pushes nothing (job `image` of [wheels.yml](https://github.com/AlexanderNenninger/sverify/blob/v0.12.0/.github/workflows/wheels.yml)).


# Build it

``` bash
# skip: builds a container image on the reader's machine
distribution/docker/constraints.sh
docker build --build-arg VERSION=0.10.1 --tag sverify distribution/docker
```

`constraints.sh` writes `uv.lock`'s versions for the image's extras to `distribution/docker/wheels/constraints.txt`. Without it, pip picks the newest dependencies. Wheels placed in `distribution/docker/wheels/` are found as well as PyPI's, so the build can use an unreleased version.


# Run it

Mount your project at `/work` and run the command as you would on the command line:

``` bash
# skip: runs the image built above on the reader's files
docker run --rm --volume "$PWD:/work" sverify sverify check pipelines/orders.py
docker run --rm --volume "$PWD:/work" sverify sverify check --format sarif --require-proved pipelines/*.py
docker run --rm --volume "$PWD:/work" sverify sverify refresh pipelines/orders.py:paid
```

In these lines the first [sverify](../reference/io.Stored.md#sverify.io.Stored.sverify) is the image's name and the second the program. The exit code of `docker run` is the command's ([the codes](../examples/how-to-command-line.md#in-github-actions)). A Python script that calls [verify](../reference/verify.md#sverify.verify) runs as `docker run --rm --volume "$PWD:/work" sverify python my_script.py`.

The container writes as uid 1000. Files it creates in the mounted directory belong to that user, and a read-only project fails the command that writes. Run as your own user to keep the files yours. `--env HOME=/tmp` gives that user a writable home, which it has no entry for in the image:

``` bash
# skip: runs the image built above on the reader's files
docker run --rm --user "$(id -u):$(id -g)" --env HOME=/tmp --volume "$PWD:/work" sverify \
  python scripts/lake.py check --require-proved --out check.json --plans plans
```

The Wheels workflow runs this command to check the template's pipelines in the image.


# Where next

- [Install](../examples/how-to-install.md) has the extras and the wheels the image is built from.
- [The check action](action-check.md) runs the same `check` on GitHub Actions.
- [The pipelines template](https://github.com/AlexanderNenninger/sverify/blob/v0.12.0/docs/templates/pipelines/README.md) describes the refresh as a job in your cloud, which this image is for; its `scripts/cloud-job.sh` waits for a published image.

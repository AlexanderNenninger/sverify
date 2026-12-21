### The release pipeline publishes in order and refuses what is incomplete

- The nightly uploads its wheels before it moves the tag and rewrites the notes, takes
  only `nightly` and `nightly-<name>` as tags, refuses a release that is not a nightly's,
  and never replaces a newer build with an older one
  ([#4257](https://github.com/AlexanderNenninger/sverify/issues/4257)).
- Each publisher checks that every wheel and sdist of its packages is there before it
  uploads, a `v*` tag must name a release version, `published` keeps the notebooks of
  the newest release, and its README links the source folder of that release's tag
  ([#4258](https://github.com/AlexanderNenninger/sverify/issues/4258)).
- The docs site deploys only after a successful Wheels run, lists a release only when
  PyPI serves its sdist and every platform's wheel, refuses to replace a newer
  `docs-versions` snapshot, and a manual deploy runs only from main
  ([#4259](https://github.com/AlexanderNenninger/sverify/issues/4259)).

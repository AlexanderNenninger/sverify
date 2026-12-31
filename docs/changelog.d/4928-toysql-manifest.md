### The engine-plugin tutorial ships a manifest instead of a checker

[Build an engine plugin](build-an-engine-plugin.md) now has your package ship the manifest that its Lean
build prints, one JSON file, and sverify's own checker loads it. Before, the package shipped a second
checker binary, and two such packages could not be installed together. The page's examples also run as
written in each new Python process ([#4928](https://github.com/AlexanderNenninger/sverify/issues/4928)).

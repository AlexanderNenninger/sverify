# Changelog

This changelog is generated automatically from [GitHub Releases](https://github.com/AlexanderNenninger/sverify/releases).


# Nightly wheels

*2026-11-03* · *(pre-release)* · [GitHub](https://github.com/AlexanderNenninger/sverify/releases/tag/nightly)

Wheels of [main](reference/cli.main.html#sverify.cli.main) at 1de83c9547d57061a0845269dcaf8eac2da65fa6, built 2026-12-14, version `0.12.0.dev10139+g1de83c9`. The nightly run adds newer ones when [main](reference/cli.main.html#sverify.cli.main) changes, and each build's wheels stay here for 30 days, so a pinned wheel URL works that long. They are not on PyPI.

``` bash
uv add "sverify>=0.12.0.dev0" --find-links https://github.com/AlexanderNenninger/sverify/releases/expanded_assets/nightly
pip install --pre sverify --find-links https://github.com/AlexanderNenninger/sverify/releases/expanded_assets/nightly
```

uv does not record the page, so add it to your `pyproject.toml`, and run `uv lock --upgrade-package sverify` for a newer nightly:

``` toml
[tool.uv]
find-links = ["https://github.com/AlexanderNenninger/sverify/releases/expanded_assets/nightly"]
```

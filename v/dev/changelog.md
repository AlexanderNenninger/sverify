# Changelog

This changelog is generated automatically from [GitHub Releases](https://github.com/AlexanderNenninger/sverify/releases).


# Nightly wheels

*2026-11-03* · *(pre-release)* · [GitHub](https://github.com/AlexanderNenninger/sverify/releases/tag/nightly)

Wheels of [main](reference/cli.main.html#sverify.cli.main) at b2f9ec8725f2db953fba12155a18d21672f182ac, built 2026-12-15, version `0.12.0.dev10235+gb2f9ec8`. The nightly run adds newer ones when [main](reference/cli.main.html#sverify.cli.main) changes, and each build's wheels stay here for 30 days, so a pinned wheel URL works that long. They are not on PyPI.

``` bash
uv add "sverify>=0.12.0.dev0" --find-links https://github.com/AlexanderNenninger/sverify/releases/expanded_assets/nightly
pip install --pre sverify --find-links https://github.com/AlexanderNenninger/sverify/releases/expanded_assets/nightly
```

uv does not record the page, so add it to your `pyproject.toml`, and run `uv lock --upgrade-package sverify` for a newer nightly:

``` toml
[tool.uv]
find-links = ["https://github.com/AlexanderNenninger/sverify/releases/expanded_assets/nightly"]
```

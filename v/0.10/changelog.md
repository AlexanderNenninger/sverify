# Changelog

This changelog is generated automatically from [GitHub Releases](https://github.com/AlexanderNenninger/sverify/releases).


# Nightly wheels

*2026-11-03* · *(pre-release)* · [GitHub](https://github.com/AlexanderNenninger/sverify/releases/tag/nightly)

Wheels of [main](reference/cli.main.html#sverify.cli.main) at 113a75e055c44e9129d6f7c1e8db1a62e72281d1, built 2026-12-11, version `0.11.0.dev8153+g113a75e`. The nightly run adds newer ones when [main](reference/cli.main.html#sverify.cli.main) changes, and each build's wheels stay here for 30 days, so a pinned wheel URL works that long. They are not on PyPI.

``` bash
uv add "sverify>=0.11.0.dev0" --find-links https://github.com/AlexanderNenninger/substrait-lean/releases/expanded_assets/nightly
pip install --pre sverify --find-links https://github.com/AlexanderNenninger/substrait-lean/releases/expanded_assets/nightly
```

uv does not record the page, so add it to your `pyproject.toml`, and run `uv lock --upgrade-package sverify` for a newer nightly:

``` toml
[tool.uv]
find-links = ["https://github.com/AlexanderNenninger/substrait-lean/releases/expanded_assets/nightly"]
```

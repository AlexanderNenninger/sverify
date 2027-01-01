# Archived schemas

This folder holds the JSON schemas of formats that an earlier release shipped and
the package no longer has, byte for byte as that release shipped them. The docs site
serves each at `schemas/<name>/<version>.json`
(`publish_schemas` in `python/scripts/ci/docs_versions.py`), so a file written by that release
still finds the schema its `$schema` or `_schemaURL` names (#3330).
`python/tests/test_docs_schemas.py` holds their hashes: an archived file
never changes.

| File | Shipped by | `$id` |
|---|---|---|
| `openlineage-contract-facet/1.json` | v0.8.0 | `…/substrait-lean/schemas/openlineage-contract-facet/1.json` |
| `refresh/1.json` | v0.8.0, the last of v0.6.0 to v0.8.0 | `…/substrait-lean/schemas/refresh/1.json` |

Facet format 2 was never released (v0.8.0 shipped format 1, v0.9.0 format 3), so it has no file here.

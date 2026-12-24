"""Substrait's own profile (#444): the looseness its extension YAMLs state.

Internal: not part of sverify's public API. A plan verified under it
(`verify(semantics="substrait")`) is checked under `Profile.substrait`, and
the report says whether the portable profile's proof carries over (`transfer`). It
runs on no engine and writes no SQL.
"""

from __future__ import annotations

from sverify._plugins import PLUGIN_API, EnginePlugin, Profile

PLUGIN = EnginePlugin(
    engine="substrait",
    title="Substrait",
    profile=Profile(),
    built_for=PLUGIN_API,
)

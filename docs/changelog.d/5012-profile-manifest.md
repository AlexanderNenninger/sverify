### Preview: an engine plugin can name a manifest

- `sverify.engines.Profile.manifest` names an engine's manifest file, and sverify's own checker loads it at the engine's first use, so several such engines work side by side without a checker of their own ([#5012](https://github.com/AlexanderNenninger/sverify/issues/5012)). The format isn't final: a manifest's proofs count as tests, sverify warns at its first use, and the release that completes the format refuses it. A published package still names a checker.
- Where the checker refuses a manifest, any use of its engine raises `PluginConflictError` with the reason. The other engines keep working.

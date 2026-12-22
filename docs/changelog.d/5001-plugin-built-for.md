### A plugin states the interface revision it is built for

- `ProfilePlugin.built_for` is the plugin interface revision a plugin is built for. Sverify loads a plugin where `PLUGIN_API_OLDEST <= built_for <= PLUGIN_API`, and skips it otherwise, or where it is missing, with a `ProfilePluginWarning` that names the plugin, its revision and the range ([#5001](https://github.com/AlexanderNenninger/sverify/issues/5001)).
- `sverify.profiles.PLUGIN_API_OLDEST` is the oldest revision sverify takes. It goes up only one minor release after a deprecation.
- `PLUGIN_API` is now 19. The engine packages state `built_for=19` and no longer check the revision at import.

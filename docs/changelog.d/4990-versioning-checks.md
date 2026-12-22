### Version checks that a stale checker or plugin could skip

- The checker protocol is 7. A checker of protocol 6 may come from before a
  postcondition that may raise stopped being proved, so sverify refuses it and
  names both protocols
  ([#4990](https://github.com/AlexanderNenninger/sverify/issues/4990)).
- A checker whose `--options` answer gives an engine profile no versions is
  refused: the engine's version could not be checked
  ([#4993](https://github.com/AlexanderNenninger/sverify/issues/4993)).
- `PLUGIN_API` is 19: engine packages need the same release. A verified run
  or refresh on an engine whose version sverify cannot read, from the
  installed package, the session or `Runtime.run_version`, is refused;
  `unverified=True` runs it with a warning
  ([#4992](https://github.com/AlexanderNenninger/sverify/issues/4992)).

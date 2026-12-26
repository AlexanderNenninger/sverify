### Engine plugins: declared refusals always hold, and any import order works

- A direct run (`sverify.engines.run`) refuses a function the engine's plugin declares in `refuses`, also when its runner has no dialect ([#6021](https://github.com/AlexanderNenninger/sverify/issues/6021)).
- Two dialects of one name with other settings are each asked whether they write a plan. The first one's answer used to stand for both ([#6022](https://github.com/AlexanderNenninger/sverify/issues/6022)).
- A plugin's module can import `Dialect`, `Connection` and `run_sharded` from `sverify.engines` at its top. sverify's modules load the engines on first use, so the import no longer runs in a circle ([#6018](https://github.com/AlexanderNenninger/sverify/issues/6018)).
- A plugin's dialect has the engine's name, and one named as another engine raises `PluginConflictError`. It used to take the other engine's settings, versions and lowering ([#6025](https://github.com/AlexanderNenninger/sverify/issues/6025)).
- The Toy SQL template names its own checker once it is built, and sverify's until then ([#6019](https://github.com/AlexanderNenninger/sverify/issues/6019)). Its Lean entry no longer takes over DuckDB's later probed versions and `ownVerdict` ([#6020](https://github.com/AlexanderNenninger/sverify/issues/6020)).

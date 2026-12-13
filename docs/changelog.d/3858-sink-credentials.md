### Custom sinks declare credentials, and a `Storage` counts

- `Sink` takes `credentials=`, as `Source` does, and both take a `Storage`
  besides secret names. `node.credentials()` and `sverify check` list it,
  and its `reads=` and `writes=` scope decides the `[scope]` warning
  ([#3858](https://github.com/AlexanderNenninger/sverify/issues/3858)).
- Breaking: sverify no longer reads an attribute named `storage_options` on
  a source or sink of your own. Such an object raises `TypeError` when its
  credentials are listed. Migrate by passing the same value as
  `credentials=`: `super().__init__(name, credentials=lake)` in place of
  `self.storage_options = lake`.

### Security

- A secret's own text no longer reaches an error message. A value that
  holds `=`, such as padded base64, is one value and not a `KEY=value`
  field, a missing field's message lists names only where the backend has
  fields (OpenBao, a JSON object, `env:PREFIX_*`), and `Resolver` no longer
  quotes a value given in place of a reference
  ([#3703](https://github.com/AlexanderNenninger/sverify/issues/3703)).
- A recorded URI drops its userinfo also when the password holds `/`, `?`
  or `#` unescaped, and `sverify check` reports such a URI as inline
  credentials. An object store's path keeps an `@` it holds. `FlightSource`'s `repr` and errors show the location without
  userinfo ([#3704](https://github.com/AlexanderNenninger/sverify/issues/3704)).
- A token is not sent in clear to another host: the secrets backend's token
  over `http://`, a `FlightSource`'s over `grpc://` and `Lineage`'s API key
  over `http://` are refused (`SecretError`) unless the host is this
  machine. `SVERIFY_ALLOW_CLEARTEXT=1` lifts the refusal where the network
  itself is private. The search for `[tool.sverify.secrets]` stops at the
  repository's root
  ([#3708](https://github.com/AlexanderNenninger/sverify/issues/3708)).
- DuckDB's spill directory is made for this process alone, under a name
  nobody else can create first
  ([#3709](https://github.com/AlexanderNenninger/sverify/issues/3709)).

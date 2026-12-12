### A deprecation policy for 1.x

[Stability in 1.x](stability.md#deprecations) states how a public name goes
from 1.0 on: a deprecated name or form keeps working for at least two minor
releases and six months, warns with `sverify.errors.SverifyDeprecationWarning`
(a `DeprecationWarning`) naming its replacement, and gets a migration note in
[Upgrading](upgrading.md). The formats keep every key through 1.x, and the
engine extension point gets one minor release of notice, while
`sverify.engines.plan`, `sverify.engines.parts` and `Dialect`'s methods stay
outside the promise. A soundness or security fix may still change behaviour
without a deprecation. Nothing is
deprecated yet: until 1.0 a name may still go without notice
([#3820](https://github.com/AlexanderNenninger/sverify/issues/3820)).

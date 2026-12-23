### The route `recheck` is gone

The route `recheck` was off for every engine and never applied, so it is removed:
`route="recheck"` raises `ValueError` as any unknown route does, and
`sverify.routes.recheck` is gone. A run takes `native`, `translated` or `transfer`
([upgrading](upgrading.md#from-011-to-012),
[#4916](https://github.com/AlexanderNenninger/sverify/issues/4916)).

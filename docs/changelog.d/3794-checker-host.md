### The report names the checker's host

A report's JSON records the host its checker ran on, as `checker.platform`
(such as `Linux-x86_64`) and `checker.libm` (such as `glibc 2.39`, or
`libSystem 15.2` on macOS)
([#3794](https://github.com/AlexanderNenninger/sverify/issues/3794)). A zero
error bound on an elementary function holds on that host only
([trusted base](trusted-base.md)).

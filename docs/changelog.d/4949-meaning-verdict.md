### A saved report keeps the verdict under an engine's profile

The report's JSON keeps `Report.meaning`, the verdict under an engine's own profile,
with its bases and open options, so a report read back from JSON routes as the live
one; a report written before reads back without it. `Meaning.verdict`, a `Verdict`,
replaces `Meaning.proved` and `Meaning.with_checks`
([#4949](https://github.com/AlexanderNenninger/sverify/issues/4949),
[upgrading](upgrading.md#from-011-to-012)).

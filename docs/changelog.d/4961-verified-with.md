### A report says which version of sverify verified it

A report's JSON keeps the version of sverify that verified the plan in `checker.sverify`,
and writing the report again with a later version keeps it; the top-level `sverify` still
names the version that wrote it. A report written before this change and written again
since says `null` there ([#4961](https://github.com/AlexanderNenninger/sverify/issues/4961)).
`Report.from_json` refuses format 1 with the right history: sverify 0.6 and 0.7 wrote it, and the
fix is to verify the plan again
([#4963](https://github.com/AlexanderNenninger/sverify/issues/4963)).

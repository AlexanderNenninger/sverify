### An answer of the checker that fails without a reason is refused

Under `semantics="substrait"`, a checker's answer that said the proof doesn't carry over, but not why, was reported as proved. `verify` now raises `CheckerVersionError` for such an answer, and for one that lists an issue without saying whether it is an error. No checker that sverify ships gives one; a plugin's own checker might ([#6853](https://github.com/AlexanderNenninger/sverify/issues/6853)).

### The proof cache keeps no answer while the checker is being replaced

If the checker's file was replaced while it answered, as when a package is upgraded under a running program, the proof cache stored the old checker's answer for the new one. It now stores nothing then ([#6854](https://github.com/AlexanderNenninger/sverify/issues/6854)).

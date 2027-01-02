---
name: no-comments
description: "Remove comments that only narrate, and fix the code that others excuse."
disable-model-invocation: true
---

# No comments

The scope is the diff against main, or what was named.

A fresh agent does the first pass, since the author knows too well what each
comment means. Its brief: judge every comment in the scope, delete by the lists
below, change no code, and report each deletion and each flag.

Stays:

- a reason the code can't show and we can't remove: an engine's behaviour, a
  library's bug, a format's rule. It names the fact, the ledger entry or the
  issue (`DD-3`, `#5352`);
- docstrings, Lean's `/-- -/` included, and the `#:` comments on constants: the
  API reference and the proof map are built from them, and `test_package_api.py`
  looks for `#:` on public names;
- licence headers, and the lines that tools read (`# skip:`, PEP 723 headers, the
  comments that tests check as output).

Goes: a retelling of the next line, banners, old code, history that git has, and
"temporary".

Gets a flag with the symbol's name: a comment that explains why our own code is
surprising. The fix is a name, a type or a smaller function. Flag too a
`type: ignore` or a `noqa` that hides a real fault.

Then you:

1. Check the report against the diff. Restore a comment only when it is on the
   first list and the reason still holds: look at the fact or the version.
2. Fix the flags that are small and inside the scope. Report the others.
3. A comment such as "don't change this order" is a rule without a check.
   Propose the check ([stop-repeats](../stop-repeats/SKILL.md)).
4. Run the tests of the files you touched. An edit to a comment
   in Lean rebuilds its module, so leave those to a PR that builds it anyway.

Report the number deleted, what you restored, the fixes and the open flags.

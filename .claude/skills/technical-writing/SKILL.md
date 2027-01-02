---
name: technical-writing
description: "Write issues, design notes, commit and error messages."
disable-model-invocation: true
---

# Technical writing

For READMEs, `docs/`, notebooks and docstrings, use `write-docs`, and for reports
to other projects `upstream-report`. The voice is the same everywhere, and
[unslop](../unslop/SKILL.md) is the last pass.

Write for a tired reader who reads it once.

- Say first what changed, or what you want from the reader.
- One thought in a sentence, one instruction in a step. The condition comes before
  the instruction.
- Use the real name: the function, the option, the command, the message.
- Put "only" and "not" beside the word they belong to. Keep "that", "the" and
  "a" where they prevent a second reading.
- Give the case and the number. "Fails for an empty group on Polars" says more
  than "has edge cases".

By kind:

- Issue: what you ran, what came out, what should have, the versions. Then the
  cause, if you know it, marked as known or guessed.
- Design note: the question, the answer you recommend, what you rejected and why,
  what it costs, what is still open.
- PR body: as `create-pull-request` has it. A reviewer reads it in a minute, so
  logs and long tables are linked.
- Commit message: what the change does, as an instruction, then the reason if the
  diff doesn't show it.
- Error or refusal: what sverify met, why it stops, what to write instead. Name
  the construct as the other refusals do.

Everything on GitHub is public. Leave out private paths, people, and anything
about Snowflake's or Fabric's behaviour. Don't write a bare `@name`.

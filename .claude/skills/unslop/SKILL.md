---
name: unslop
description: "Edit a text so that it reads as if a person wrote it."
disable-model-invocation: true
---

# Unslop

The lists live elsewhere: the words and patterns to remove in
`.claude/skills/write-docs/reference/words.md`, and the voice in `voice.md`
beside it. Read both, then go through the text.

Beyond those lists, look for:

- a sentence that could stand in any project's docs. Put in the fact or cut it;
- an "-ing" clause at the end that adds no fact;
- "experts say" and "it is known". Name the source;
- a picture where a plain verb exists: a plan that "travels", a guard that
  "lives" somewhere;
- three items where two are true;
- two names for one thing;
- "this" or "it" that could mean two things;
- a sentence you have to read twice. Split it;
- arrows, clipped phrases and abbreviations in place of sentences.

Keep every number, condition, name, link and doubt. If a cut would change what a
sentence claims, keep the sentence. Keep the writer's own tone, except in docs, where `voice.md` sets it.

Then read it once aloud in your head, and fix what nobody would say. List any
change that touched the meaning.

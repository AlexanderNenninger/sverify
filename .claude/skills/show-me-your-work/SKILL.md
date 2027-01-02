---
name: show-me-your-work
description: "Log the decisions of a long run, each with its evidence."
disable-model-invocation: true
---

# Show me your work

One file, one line for each decision, in the shared notes folder as
`<task>-decisions.tsv`. It stays out of git. A PR links to what a reviewer needs.

Columns, separated by tabs: time, phase, decision, why, evidence, result.

```
2027-01-02T10:05Z	baseline	recorded main's verdicts for 412 queries	so a lost proof shows	runs/main.json	412 rows
2027-01-02T11:40Z	rule	dropped the second rewrite	no query needed it	sweep.log:88	reverted, still 412
```

- Log a choice, a finished unit with its check, a change of direction, a
  blocker. Leave out the obvious.
- Evidence is something one can open: a commit, a PR, a run id, a `file:line`, a
  saved output. Copy it from the output, never from memory.
- Use plain words. Nothing about Snowflake's or Fabric's behaviour goes into a
  trail that will be public.
- Only add lines. A wrong line gets a later one that corrects it.
- A session that continues a log starts with a `start` line.

Before you hand over, go through the log and open each piece of evidence. Add
the turns that you forgot to log. For important work let a fresh agent read the
log and the diff for claims without proof, skipped checks and risky choices.

End the report with "Look at": the lines that deserve the user's eye, or "none".

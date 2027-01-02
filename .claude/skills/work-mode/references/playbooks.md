# Playbooks

Each ends in a report. Those that change files end with `create-pull-request`.

## Investigation

1. Say how you read the question, then trace the code. For reasons, use
   [why](../../why/SKILL.md).
2. For what a query means or an engine does, use `query-semantics`.
3. Change nothing. Answer first, then the evidence with `file:line`, then what
   stays unknown. If the premise is wrong, say so.

## Bug fix

1. Reproduce it yourself, in the smallest query or test. Run it on the last
   release and on main: a bug on both is older than the change you suspect.
2. List what could cause it, and run the check that rules out the most. Go on
   until one cause is left and a run shows its mechanism.
3. Ask whether it gives wrong rows or a false proof. If it is in merged code, its
   issue gets the label `escaped-wrong-result`, and stored tables may need an entry in
   `MEANING_CHANGES` (docs/development.md, "When a fix changes a stored
   result").
4. Write the failing test, then the fix: [tdd](../../tdd/SKILL.md).
5. Look for the same fault in its neighbours (CLAUDE.md, "Before you push"), and
   try the fix on an empty table and on NULL.
6. Take out every change that a wrong guess motivated.

Report: what was wrong, the cause, the fix, and the output before and after.

## Feature

1. Check the milestone and the rulings: is this wanted now, and is its shape
   decided?
2. [architect](../../architect/SKILL.md) for the types and the public names. If
   it depends on the order of events, `spec-driven-development`.
3. Decide what must come first, what can run side by side and which files two
   parts share. Use one worker where the parts share files.
4. Build in small steps, each checked. Refuse the cases you don't cover, with a
   message that names them, and test one.
5. Run it as a user would: a real query through `sv.verify` and `Report.run`.
6. If the design is disputed, [interrogate](../../interrogate/SKILL.md).

## Refactoring

Structure changes and behaviour doesn't. A bug you find gets its own PR.

1. Pin the behaviour before you move anything: a test, or a script that prints
   verdicts, refusals, plans and rows. Linting isn't a pin.
2. Name the shape you want, and what it deletes: branches, layers, a second
   table. If it deletes nothing, stop.
3. Subtract first. Then move in steps, with the pin green after each.
4. Move every caller and delete the old way. Renames also hide in strings, docs,
   generated modules and messages, so grep for them.
5. Compare old with new on the whole pin. A changed plan byte or message is a
   change of behaviour.

## Performance

1. Measure first, on homelab, and check the number with
   [benchmark-checklist](../../benchmark-checklist/SKILL.md).
2. Profile to find the limit. Then try, in this order: don't do the work, do it
   once, do it less often, do it later, do several at once, do it cheaper.
3. Change one thing, measure again, keep it or take it back.
4. Show that results and verdicts are the same.

Report the number before and after, the runs and the spread, and what limits it.

## Hill climb

1. Fix one metric, the direction, the case that shows the complaint, and when to
   stop: a target and a least number of attempts.
2. Write one command that prints the metric, the errors and the work done. Show
   that it tells a good case from a bad one. Then don't touch it any more.
3. Record the baseline and the tests that must stay green.
4. For each attempt: a mechanism you expect, one change, the command, the tests.
   Keep it only if it beats the noise. Log it either way
   ([show-me-your-work](../../show-me-your-work/SKILL.md)).
5. After several failures, try another kind of idea. Stop at the target, or when
   what is left isn't worth its cost. Never move the target to meet it.

Build time and the written plan's size are the usual metrics here.

## Prototype

1. Name the decision. Without one there is nothing to prototype.
2. Build the quickest thing that shows the difference, in the scratch folder,
   without tests or structure. Compare the variants on one input.
3. Look at the output, not at the code.
4. Report the variants, what you saw, and your pick. Throw the code away and
   build the real thing as a Feature.

## Forensics

1. Take a capture from the running process (a CPU profile, a memory profile, a
   stack) or start from the one you were given. Don't reason from the source.
   Signal only processes that you started.
2. Make it searchable and reduce it to the few frames that matter.
3. Map them to file and line. Confirm the mechanism with a second capture or a
   small change. Without that it is the best guess, so call it one.
4. Stop at the diagnosis.

## Plan

1. One or two files with a clear way need no plan. Say so.
2. Settle open questions by Prototype. Keep the ones only the user can answer.
3. Write the PRs in landing order, each with the one thing it changes, its
   files, what it waits for, and the check that proves it. Keep their files
   apart, so that one merge batch can hold them.
4. Name those that change a verdict, a refusal or an expectation, for the
   coordinator's `queue-alone` label, and put a lane's such changes together.
5. Hand over the plan and stop.

## Long run

1. Write down when you are done, as something a command can answer.
2. Let events wake you: background commands, and Auto-fix if the user
   switched it on for the PR. Don't poll GitHub, whose quota all sessions share.
3. Each round: the smallest useful change, a check, keep it or take it back, a
   line in the log.
4. Small obstacles on the way are yours. Anything in "Ask first" waits while you
   go on with the rest.
5. Stop when the condition holds, or at a real dead end. Don't soften the
   condition.

## Skill

1. Use `anthropic-skills:skill-creator`. Write one for work that comes back, in
   the project's own words.
2. Check the frontmatter, and that every file, command and label exists.
3. Cut each sentence that wouldn't change what the reader does. Link to the
   place that owns a fact.

## Skill trial

1. Before running, write down the tasks, how you will judge, and what result
   keeps the change.
2. Give two sets of fresh agents the same ordinary request, one with the skill
   and one without. Nothing they see may mention a test, a score or each other.
3. Judge with a script where you can. Otherwise one judge reads the results
   without knowing which is which, in both orders.
4. Read the transcripts: did they open the skill, or see the other runs?
5. Read every result yourself. A gap smaller than the spread is no result.

It costs many agent runs, so ask before starting one.

## Worktrees

1. `git worktree list`, the size of each, and
   `git -C <path> status --short --ignored`.
2. Find which belong to a live session (`list_sessions`) or an open PR. Those
   stay.
3. Worktrees lend each other their `.venv`. Look where each one's link points
   (`readlink <path>/.venv`), and keep a tree that another one uses.
4. Look at what is ignored, since git deletes it without a word and with exit 0.
   Build output can go. `docs/decisions/private/` holds rulings that exist
   nowhere else: compare it with the main checkout's, and ask about any
   difference.
5. For uncommitted work, show the diff and ask. A tree that passed all of this and
   whose branch is merged can go: `git worktree remove <path>`, without `--force`.
6. Delete only what you were asked to clean. Report the space before and after,
   and why each of the others stayed.

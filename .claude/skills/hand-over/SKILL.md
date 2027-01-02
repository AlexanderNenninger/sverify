---
name: hand-over
description: Write or resume from a lane's or reviewer's state file, so that a fresh session can go on with the work without the old conversation. Use when a session is about to stop, be replaced or restart (a reboot, a long context, a lane handed to someone else), when told to "pause", "write down where you are" or "take over from", and at the start of a session that continues another one's work. Not for reporting results to the user.
---

# Hand over

The reader is a session that knows the project and nothing of this
conversation. It should know its first action within a minute.

## Writing the state

One file for each lane or reviewer, `<lane>-state.md`, in the shared notes
folder. Never only in the scratchpad, which a reboot clears.

The file says what is true now. Rewrite it each time instead of adding "newest,
replaces the above" at the end: a reader can't tell which old lines still hold,
and a file that only grows is soon too long to read. Move lines that are done
to `<lane>-log.md`, and only ever append there. Aim for one screen, at most
about 60 lines.

```markdown
# <lane>: state at <date, time, zone>

First action: <one thing, with its command>

## Open
- <PR link> <what it is for>. Head <sha>, worktree <path>, branch <name>.
  Approved at <sha> by <reviewer>, still needs <who>.
  State: <uncommitted | pushed | in review | approved, waiting for qa>.
  Next: <action>. Waits for: <session, ruling or run, or nothing>.

## Running
- <run id, where, started when, how to attach>. Results in <path>. If <x>, then <action>; if not, <action>.

## Duties
- <what nobody else will do: issues to close by hand, labels, clean-up>
- <a hold or a standing order: who gave it, in their words>

## Know this
- <a ruling that binds the work, a dead end and why, a wrong idea already corrected>
```

- Take each SHA, run id and label from command output while you write. A wrong
  one costs the next session more than a missing one.
- Mark what you checked and what you only believe.
- Before you stop: commit unfinished work to its branch as `wip:`, and name
  any tree that doesn't build. Don't push for the sake of the hand-over: a push
  to an open PR starts CI and can undo an approval.
- A homelab run goes on without you only if it was started with `--detach`. An
  attached one dies with your session. A run on GitHub goes on, but the Script
  workflow keeps its results for three days only. Background waiters end with your
  session, so list each one as a duty.

Then read the file as the next session would. Any "it", "the second one" or
nickname that needs this conversation gets its full name.

## Taking over

1. Read the state file and what it links to. Leave the log until something
   sends you there.
2. Check the facts that go stale, before you act on them: each open PR's head,
   labels and `qa` (one `gh pr list --json` call with `--limit 200`; a PR that is
   missing there was merged or closed), the status of each worktree with
   `git -C`, and whether each run has ended.
3. Trust the rest. Decisions, dead ends and finished checks are what the file
   is for, so don't do them again. If a claim matters for something that can't
   be undone, test that one claim.
4. Where the file and the live state differ, the live state wins. Correct the
   file at once.
5. If the old session may still be awake, ask the coordinator who owns the
   lane. Two sessions in one worktree overwrite each other.
6. Do the first action.

Tell the coordinator in two or three lines what you took over, what had
changed since the file was written, and what you do first.

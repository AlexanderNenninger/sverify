---
name: maintain-verification-skill
description: "Bring a verification skill back in line with sverify as it is now."
disable-model-invocation: true
---

# Maintain a verification skill

Edit only the skill's own folder. Product code stays as it is.

1. Find the skill (`.claude/skills/verify-*`). If there are several, take the
   named one or ask. If there is none, point to
   [create-verification-skill](../create-verification-skill/SKILL.md).
2. Compare the list of features with the pages, and with what users got since
   the last pass (`docs/CHANGELOG.md`, `docs/changelog.d/`).
3. For each page read the source and note what no longer fits, with the line.
   Reading agents may share this, and they drive nothing.
4. Drive every feature at least once, also those whose page looks right. Run the
   doctor first, and again after each surprise. Save the evidence before you
   clean up.
5. Judge each difference:
   - the page is wrong: correct it;
   - the page is right and the steps don't work: correct the steps and run them
     again;
   - sverify is wrong: file it or tell the coordinator. Don't rewrite the page to
     match a bug.
6. A feature you couldn't reach counts as such only with the reason and what you
   tried.

Report one of three results: clean (no PR), changed (one PR with corrections you
ran), or blocked, and by what. List the features you covered.

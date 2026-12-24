# How this project is built

<style>
main table, main .gd-table-scroll > table {
  table-layout: fixed; width: 100% !important; min-width: 0; font-size: 0.85rem;
}
main table th, main table td {
  overflow-wrap: anywhere; white-space: normal; vertical-align: top;
}
main table code { white-space: normal; }
main :not(pre) > code { font-size: 0.875em !important; line-height: inherit; }
main section.level2 {
  border-top: 1px solid var(--bs-border-color, #dee2e6);
  margin-top: 2.25rem; padding-top: 0.75rem;
}
</style>

Almost all of the code, the proofs and the text in this repository were written by Claude Code, Anthropic's coding agent. One maintainer sets the direction, decides what the portable semantics does and reports bugs upstream.


# Who does what

The maintainer decides what sverify is for and signs every decision that changes the portable semantics. Each is an entry of the [decision log](https://github.com/AlexanderNenninger/sverify/blob/v0.12.0/docs/decisions.md), with its date and its reasoning. The maintainer also files each [upstream report](https://github.com/AlexanderNenninger/sverify/blob/v0.12.0/docs/upstream/README.md).

Claude Code sessions write the Lean definitions and proofs, the Python, the engine facts and the docs. A coordinator session assigns work to the others. The mergeq service merges reviewed pull requests through batches. A theory advisor session answers design questions about the semantics, and reviewer sessions read each pull request before it merges. A session starts from an issue with an acceptance, and its pull request says what it measured before and after. [CLAUDE.md](https://github.com/AlexanderNenninger/sverify/blob/v0.12.0/CLAUDE.md) holds the rules every session follows.

Most of the text here was written by agents. Read it as you would read a colleague's draft: the claims worth relying on link to something you can check.


# What you can check yourself

- The theorems. The Lean kernel checks every proof. [The trusted base](trusted-base.md) lists what the kernel does not check: the project's one axiom, the `opaque` and `implemented_by` constants, what tests cover and what nothing covers. A test fails when a new one of these appears without a row there.
- The engine facts. Each fact records its evidence (a probe, a fuzz run, an engine test or the source) with the engine's version. [`sverify_dev.facts`](https://github.com/AlexanderNenninger/sverify/blob/v0.12.0/python/tools/sverify_dev/facts.py) checks the documents, and which rows of the engine tables they settle (`tests/test_facts.py`).
- The goldens. The checker's answers to contract requests, and the plans it writes, are pinned in [`tests/`](https://github.com/AlexanderNenninger/sverify/tree/v0.12.0/tests) and [`python/tests/sql_snapshots/`](https://github.com/AlexanderNenninger/sverify/tree/v0.12.0/python/tests/sql_snapshots). CI runs them on every pull request that can change them.
- The upstream ledger. Each entry in [upstream/](https://github.com/AlexanderNenninger/sverify/blob/v0.12.0/docs/upstream/REPORT.md) names the version it reproduces on and carries the repro.


# Where a person's judgement enters

- The decisions. Where the portable semantics could take two values, a person chooses and the log says why ([the decision log](https://github.com/AlexanderNenninger/sverify/blob/v0.12.0/docs/decisions.md)).
- The engine facts' provenance. A fact says whether it was probed, read from documentation or inferred. When two pieces of evidence disagree, a person decides which wins.
- What sverify refuses. Sverify refuses a construct the proof can't cover, and names its exit. A person decides which refusals stay short and enumerable ([the raise set](rejections.md)).


# How a change lands

1.  An issue states the change and its acceptance.
2.  A pull request carries the change, the measured improvement to the area it touches, and an answer to "how do we teach this" ([the template](https://github.com/AlexanderNenninger/sverify/blob/v0.12.0/.github/pull_request_template.md)).
3.  CI builds the proofs with warnings as errors, and runs the tests, the engine jobs and the notebooks.
4.  A reviewer session labels the pull request `reviewed`, and the mergeq service merges it in a batch once its `qa` check is green.
5.  Generated tables are rewritten on main after each merge.


# How to disagree

Open an issue and name the page if a theorem says less than its name suggests, a fact is wrong or a decision looks wrong.

A theorem that turns out false is not weakened until it passes. Its statement is corrected with a side condition named as a predicate, and the pull request says what was false. A wrong fact is superseded by a new one that records the old. A wrong decision gets an `Amended` or `Superseded` line in the log, and the rule is stated once, in the later decision.

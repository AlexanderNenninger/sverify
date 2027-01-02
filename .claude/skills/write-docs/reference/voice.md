# Voice

The READMEs, `docs/`, the tour's markdown cells (`docs/notebooks/`) and the
docstrings share one voice: light, direct and concise. This file is the one
copy of the rules; CLAUDE.md's Voice section summarizes them and points here.
The rules agree with Google's developer documentation style (the
`google-dev-docs` skill) and add the repository's own: no bold, no emojis, no
opposing pairs, claims linked to their support, dashes only in code and
ranges.

## Sentences

- The subject depends on the page's type
  ([document types](document-types.md)). Explanation and reference pages keep
  sverify as the subject ("Sverify proves…"). How-to pages, tutorials and the
  READMEs' quick starts address the reader as "you", with imperative steps
  ("State the precondition in `requires`"). A page never mixes "we" and
  "you".
- Write "Sverify" at the start of a sentence and `sverify` for the package
  elsewhere.
- Present tense and active voice for what software does: "The checker
  refuses the plan", never "will refuse".
- "This", "it" and "that" point at a noun named just before them.
- One term per concept, the same in the guides, the API reference and the
  messages ([Terminology](../../../../docs/core-semantics.md#terminology)).
- An error message says what went wrong and how to fix it.
- Plain verbs: "is", "are", "has". Drop "serves as", "stands as",
  "boasts", "features" and "offers".
- No bold, emojis, exclamation marks, "simply" or "just".
- No filler and no hedges. A claim that holds under a condition states the
  condition.
- No opposing pairs ("X, not Y", "proved, not tested", "instead of"). State
  the claim and stop.
- Claims about objective facts link to what supports them: a doc, test,
  issue, table or number.
- Keep every fact, identifier, link and number when rewriting.
- Dashes only in code and ranges (`1–3`). Use a comma, colon, semicolon or
  parentheses in prose.
- Vary sentence length. A run of sentences of one length and one shape
  reads as a template.

## Headings

- Sentence case: "Running it in production".
- A heading names what its section holds. No heading starts with "The". Concept
  and contributor pages still have some; rename one when you edit its section.
- A label says what the reader does, or what sverify does for them, as an
  imperative or a whole sentence. Labels are the landing page's headings, steps,
  cards, buttons and links, and the steps of a tutorial or quick start:
  - "Write a contract and a query" for "The contract";
  - "Sverify compiles the query and checks it" for "The plan";
  - "Run it on your engine" for "Engines";
  - "Use the command line" for "Using the command line".

  Names of products (DuckDB, dbt) and concept headings that answer a question
  ("What 'proved' means") stay. `python/tests/test_docs_pages.py` fails on a
  label that starts with "The", "A" or a gerund on the landing page or in a
  step of Getting started, and on a heading that starts with "The" on the
  pages for readers (the READMEs, how-to and engine pages). It can't see a bare
  noun, so read the labels alone, in order: they tell the reader what to do
  next.
- A how-to section's heading names the task with a gerund, as the
  `google-dev-docs` skill does ("Configuring authentication"): "Running it in
  production", "Stating a precondition".
- A renamed heading keeps its old anchor, `<a id="…"></a>` above it, when
  something published links to it, such as a notebook or a README on PyPI.
  Update the links in the repository.
- One top-level heading per page, and the first sentence doesn't repeat it.
- No horizontal rules between sections.

## Formatting

- Code font for identifiers, paths, commands, flags, options and UI names.
- Prose when a list would only hold labels. A list holds parallel items of
  a sentence or more, or steps in order.
- Link text says where it goes: "[the reference's tie order](…)", never
  "here" or "this page".
- Code blocks carry their language (`bash`, `python`, `sql`, `text` for
  output). An example a reader copies is run by a test or comes from one.
- An example includes its imports and setup, and shows its expected output
  where it has one.
- Images have alt text that says what the image shows.
- Straight quotes (`"`, `'`).

## Docstrings

Docstrings are the API reference (Great Docs builds it from them,
`python/great-docs.yml`). The voice applies, with these additions:

- The first line says what the function does or what the object is, in one
  sentence.
- Parameters, return value and raised errors go in Google-style `Args:`,
  `Returns:` and `Raises:` sections, as the package's docstrings do. Copy the
  names from the signature.
- User-facing docstrings carry no D-numbers or internal issue history; they link
  to the user doc.

## Notebooks

The tour (`docs/notebooks/0*.py`) speaks to the data engineer with a stake in the
outcome.

- An opening of two or three sentences in the second person that sets the
  scene and the stakes (the customer charged twice, whoever gets paged at
  3 a.m.), then the rule or feature.
- The whole notebook speaks to the reader as "you": the opening, the
  walkthrough steps (or the imperative: "Write the rule in Ibis, state what
  it assumes and what it promises, and have the checker prove it before any
  data runs") and the recap.
- A closing paragraph about what the reader can now do, leading into the
  next notebook with its link. No humour.
- Prose cells point to the reference page for the details.
- Each notebook runs headless from a fresh start (`poe test-notebooks`).

An opening: "Say you're on the payments team. A customer was charged twice for
the same coffee, and by the time support hears about it, they've already
tweeted. You want to catch these double charges, the same card paying the
same amount at the same merchant twice within five minutes, and refund them
first."

### The docs, docstrings and messages say "portable semantics"

The semantics sverify verifies under is called the portable semantics
everywhere you read about it: the docs site, the READMEs, the docstrings, the
agent skills, the messages of reports and refusals, and the checker's own
errors, shim texts and notes. The API already said `semantics="portable"`
(#1288). The page Reference semantics is now
[Portable semantics](portable-semantics.md), and its old address on the site
redirects to it. Lean keeps its name for the profile, `Profile.reference`. A
date or timestamp out of range is now "outside the portable profile's dates"
or "outside the portable profile's timestamps" (#4227).

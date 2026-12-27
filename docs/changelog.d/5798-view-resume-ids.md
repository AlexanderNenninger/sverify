### A view resumed from a record checks its source tables' ids

Fixed: `Pipeline.view(..., resume=stored)` took the stored state for the view's when the source's versions and digests matched, though the source had been dropped and created again at the same version, with the rows of another table. The view then started with the old table's rows and went on from them ([#5798](https://github.com/AlexanderNenninger/sverify/issues/5798)). It computes the state again now, as a node's restart does, and `resumed` says why.

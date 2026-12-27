### More routes say proved, and a tested one says why

A route's `evidence` now answers one question: does the plan's result on the engine follow from the engine's profile? It takes the profile as given, and sverify's own translation as correct. So a route is `proved` where every option the plan reads has a row with recorded facts, also where no theorem covers sverify's SQL for it. Before, such a route said `tested`.

A route stays `tested` where the profile says nothing about something the plan reads, where a row claims more than its facts state, where a step of the proof has no theorem, or where nothing vouches for the proofs of an outside engine's manifest. `Route.why` and the `evidence:` lines of `Report.details()` give the reason.

Reports on Snowflake follow the same rule. No SQL, result or refusal changes ([#6093](https://github.com/AlexanderNenninger/sverify/issues/6093)). [What a proved engine run covers](trusted-base.md#what-a-proved-engine-run-covers) lists what Lean proves of the translation and what tests check.

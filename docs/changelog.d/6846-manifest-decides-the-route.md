### The manifest decides whether a plan has a route to an outside engine

- An engine whose package names a manifest gets a route for verified plans, also where `Profile.translation` is empty. That text is only the words of the route's line.
- An engine whose manifest has no `table` is no longer offered as a semantics.
- An engine whose package names no manifest has no route, and the refusal says so. `run(..., unverified=True)` runs a plan there, also one that is proved ([#6846](https://github.com/AlexanderNenninger/sverify/issues/6846)).

### A dialect's refusals hold on every path to an engine

Every way sverify writes SQL or runs a plan now passes one boundary that applies the dialect's refusals (`Dialect.refuse_plan`) to the plan it hands on. Before, `sverify.engines.run`, `sverify.engines.plan.to_sql`, `Node.to_sql` on a node without a report, input checks, an optimized plan, and a dialect object passed under an installed engine's name could write or run a plan the dialect refuses. Each now raises `UnsupportedError` with the dialect's reason (#4606, #4641).

### An audit's error says how the view was maintained

Where `refresh(audit=True)` found a view that differs from its recomputation, the
error always said that the view's delta rules are proved. It now says how this
refresh maintained the view: by its delta rules, by a state per group, by
computing the touched groups again, or in full. It also no longer blames the
changes just read, which the audit has compared with their sources
([#5882](https://github.com/AlexanderNenninger/sverify/issues/5882)).

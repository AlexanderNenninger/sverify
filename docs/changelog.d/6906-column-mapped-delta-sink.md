### Constraints of a Delta table

A change that breaks a constraint of a Delta table is now refused with a `PostconditionError` before anything is committed,
also where delta-rs writes the rows. Before, that was delta-rs's error, with the row's values in it.

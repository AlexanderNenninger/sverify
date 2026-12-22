### A Substrait import refuses what it does not know

`sv.Report.from_substrait` raises an error that names an unknown lens value (`floats` included) or component, where an unknown `floats` read as `plan` and an unknown component raised a bare `TypeError`. It refuses a manifest `format` that is not a whole number of 1 or more, and a Substrait revision other than the ones sverify has written (0.106.0 today), or a plan and manifest that name different ones, with an error that says to upgrade. Every stored fixture still reads ([#4962](https://github.com/AlexanderNenninger/sverify/issues/4962); [stability](stability.md#the-substrait-contract-message)).

An export with a one-column foreign key (`col`, `other`), as sverify before 0.9 wrote it, is refused with an error that says to export the report again, where it raised a bare `TypeError` ([#4994](https://github.com/AlexanderNenninger/sverify/issues/4994)).

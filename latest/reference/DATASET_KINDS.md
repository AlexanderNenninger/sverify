## DATASET_KINDS


The kinds of dataset-level check sverify refuses, by reason code. Every


`DATASET_KINDS: dict[str, DatasetKind] = {`\
`    (k.code): k`\
`    for k in (`\
`        DatasetKind(`\
`            `<span class="st">`"aggregate_statistic",`\
`            ``"aggregate statistic"``,`\
`            ``"an average, sum, quantile or distinct count"``,`\
`        ),`\
`        DatasetKind(`\
`            ``"row_count_lower_bound"``,`\
`            ``"row-count lower bound"``,`\
`            ``"non-empty, at least n rows"``,`\
`        ),`\
`        DatasetKind(`\
`            ``"freshness"``, ``"freshness against the clock"``, ``"the newest row within an hour"`\
`        ),`\
`        DatasetKind(`\
`            ``"other_dataset"``,`\
`            ``"metric of another dataset"``,`\
`            ``"row counts or aggregates compared across tables"``,`\
`        ),`\
`    )`\
`}`</span>


reader names its refusal from here.

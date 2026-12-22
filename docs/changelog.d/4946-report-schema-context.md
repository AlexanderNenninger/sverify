### The report's JSON schema describes `context`

`report.schema.json` now describes the `context` key that `Report.to_json`
writes: the context columns the plan reads, with their types, and the last
run's values. The agent skill names the transform's `report` in place of an
internal function (#4946, #4950).

# Exporting to Substrait and ODCS

<style>
main table, main .gd-table-scroll > table {
  table-layout: fixed; width: 100% !important; min-width: 0; font-size: 0.85rem;
}
main table th, main table td {
  overflow-wrap: anywhere; white-space: normal; vertical-align: top;
}
main table code { white-space: normal; }
main :not(pre) > code { font-size: 0.875em !important; line-height: inherit; }
main section.level2 {
  border-top: 1px solid var(--bs-border-color, #dee2e6);
  margin-top: 2.25rem; padding-top: 0.75rem;
}
</style>


# Exporting to Substrait

`report.to_substrait(format="json" | "binary")` returns a proved plan for any conforming Substrait consumer, with the conditions under which its proof holds. The plan is the one the checker proved, written for Substrait 0.106:

- Each call declares its YAML's URN and its compound name (`add:i64_i64`), and states its output type. The types come from `_substrait_extensions.json`, which `python -m sverify_dev.substrait_extensions --write` generates from the YAMLs.
- Each option the proof depends on is pinned in the call's options at the portable profile's behaviour. These are `overflow`, `rounding`, `division_type`, `on_division_by_zero` and the rest the YAMLs list.
- A plan proved with `semantics="substrait"` goes out as it is. Its proof holds for every choice Substrait allows.

A spec gap is a choice the proof uses that Substrait cannot state ([upstream ledger](../ledgers/spec-gaps.md)). The export handles each gap in one of these ways:

| Gap | Handling |
|----|----|
| ST-1, ST-2, ST-5, ST-9 (overflow), ST-11, ST-12, ST-20 | none needed: the portable semantics raises there, and the preconditions, which travel with the plan, rule those inputs out (`unexercised` in the manifest) |
| ST-9 (rounding of doubles) | IEEE 754's default rounding, which `fp64` follows; recorded with evidence `tested` |
| ST-3, ST-4, ST-6 | a shim, by [shims](../reference/types.Route.md#sverify.types.Route.shims) |
| ST-7 | none needed: the writer states every sort key's direction |
| ST-8 | none needed where no decimal `+`, `-`, `*` or cast reduces its scale and no cast takes a double to a decimal; otherwise by [shims](../reference/types.Route.md#sverify.types.Route.shims), with no shim |
| ST-10 | refused in every mode: [upper](../reference/types.ColumnFacts.md#sverify.types.ColumnFacts.upper) and [lower](../reference/types.ColumnFacts.md#sverify.types.ColumnFacts.lower), also on text proved to be ASCII |

[shims](../reference/types.Route.md#sverify.types.Route.shims) takes three values, applied to every gap alike:

- `"apply"` (the default) rewrites the plan into well-specified Substrait, so that every conforming consumer gives the portable profile's result. Its rewrites:

  - A `variance` or `std_dev` of too few values is NULL (ST-3).
  - An equality of doubles is `x + 0.0 = y + 0.0 OR (is_nan(x) AND is_nan(y))` (ST-4).
  - A double grouping key is the pair `(is_nan(x), x + 0.0)`, and a double sort key sorts by `is_nan(x)` first (ST-4). So NaN equals NaN and sorts greatest, and the two zeros are one.
  - An ordering comparison of doubles (`<`, `<=`, `>`, `>=`, `between`) follows the same order.
  - A cast of a double to an integer truncates first (ST-6).

  A `MIN`, `MAX` or quantile of doubles has no shim, so the export refuses it. A cast of a double to a decimal has no shim either. Substrait leaves open both which value it rounds and how (ST-8, [\#2523](https://github.com/AlexanderNenninger/sverify/issues/2523)). For that cast, `"annotate"` ships the assumption that the consumer rounds the double product `x · 10^s` half away from zero. A gap the plan meets where no shim applies refuses the export.

- `"annotate"` leaves the other gaps as written and records each choice in the manifest as an assumption the consumer must honour (`assumptions`, class [assumed](../reference/types.Issue.md#sverify.types.Issue.assumed)). It still wraps each double operation that can give `-0.0` or a NaN as `x + 0.0`, then NaN for any NaN (ST-4), and records that in [shims](../reference/types.Route.md#sverify.types.Route.shims).

- `"refuse"` refuses the export at any such gap.

A refusal raises [sverify.errors.ExportError](../reference/errors.ExportError.md#sverify.errors.ExportError), which names the reason and the gap. The export also raises it for an unproved report, a plan proved under an engine's profile, and a function outside Substrait's YAMLs.


## Validating the exports

Sverify validates the plans it exports with Substrait's own validator, [`substrait-validator`](https://github.com/substrait-io/substrait-validator). The validator is built at the commit the gate pins. It implements Substrait 0.88.1, and no release of it reads 0.106. Every coverage case and catalogue query is exported in the `"apply"` and `"annotate"` modes. CI's [evidence](../reference/types.Route.md#sverify.types.Route.evidence) job compares the validator's verdicts with the ledger [`substrait_validator.json`](https://github.com/AlexanderNenninger/sverify/blob/v0.13.2/python/tests/substrait_validator.json) ([`sverify_dev.substrait_validator`](https://github.com/AlexanderNenninger/sverify/blob/v0.13.2/python/tools/sverify_dev/substrait_validator.py)). The results on 2026-11-20:

- 332 exports valid;
- 10 with a recorded finding: time and timestamp literals the validator does not implement yet ([ST-19](https://github.com/AlexanderNenninger/sverify/blob/v0.13.2/docs/upstream/bugs/ST-19.json)), and a decimal precision ([\#1904](https://github.com/AlexanderNenninger/sverify/issues/1904));
- 190 refused with their reason;
- 146 not proved.


## Exporting nodes with their contract

`node.to_substrait()` and `transform.to_substrait()` export the report of a node and of a transform's last call. A node's plan is its last transform's plan. In it, a contracted node upstream is a table named after that node's transform, and the contract's [requires](../reference/ContractedTransform.md#sverify.ContractedTransform.requires) on that table are what the upstream node guarantees. To cover a pipeline, export each node.

The contract travels in the plan's `advanced_extensions.optimization` as an `io.sverify.substrait.v1.Contract` message ([`substrait_contract.proto`](https://github.com/AlexanderNenninger/sverify/blob/v0.13.2/python/src/sverify/substrait_contract.proto)). A consumer that does not know the message ignores it. The message holds the preconditions (declared, inferred and assumed) and the postconditions, each in your terms. A row condition also comes as a Substrait plan of one boolean column. A text column's fact and a table condition come as the fields of their entry, with no plan, as numbers of a double: an integer bound over 2\*\*53, such as `sv.max_rows(2**53 + 3)`, raises [ExportError](../reference/errors.ExportError.md#sverify.errors.ExportError) instead of changing. The message also holds a manifest ([`substrait-manifest.schema.json`](https://github.com/AlexanderNenninger/sverify/blob/v0.13.2/python/src/sverify/schemas/substrait-manifest.schema.json)). Within 1.x the message and the manifest only gain fields, and `sv.Report.from_substrait` reads every earlier 1.x export ([the Substrait contract message](../semantics/stability.md#the-substrait-contract-message)). The manifest has these keys:

| Key | What it holds |
|----|----|
| [format](../reference/io.Contract.md#sverify.io.Contract.format), [sverify](../reference/io.Stored.md#sverify.io.Stored.sverify), `substrait` | the manifest's format version, sverify's version, `0.106.0` |
| `extension_urns` | the YAMLs the plan's calls come from |
| [semantics](../reference/io.Stored.md#sverify.io.Stored.semantics) | the semantics the plan was proved under |
| `class` | `exact`, `observed` (equal up to [lenses](../reference/types.Route.md#sverify.types.Route.lenses)) or [assumed](../reference/types.Issue.md#sverify.types.Issue.assumed) (with annotated choices) |
| [evidence](../reference/types.Route.md#sverify.types.Route.evidence) | [proved](../reference/types.Postcondition.md#sverify.types.Postcondition.proved), or `tested` where IEEE 754's default rounding stands in for an option. It speaks of the plan under the listed `assumptions`, and claims nothing about a consumer |
| [lenses](../reference/types.Route.md#sverify.types.Route.lenses), `lenses_components` | what the postconditions tell apart (`Report.lenses`, `sv.equivalent`) |
| `pinned` | each pinned option, its values and the calls that state it |
| `shims_mode` | the [shims](../reference/types.Route.md#sverify.types.Route.shims) value of the export |
| [shims](../reference/types.Route.md#sverify.types.Route.shims), `assumptions`, `unexercised`, `up_to` | each gap and how the export handled it |
| `run_checks` | what `report.run` checks on the data beside the conditions under [requires](../reference/ContractedTransform.md#sverify.ContractedTransform.requires), and the exported plan leaves to its consumer: under `margin`, each `HAVING` on a `SUM` or `AVG` of doubles ([Float error bounds](../design/float-bounds.md)), or an empty list. Exports before 0.13 lack the key, also where such a condition applies |
| `checker_contract` | the facts of the checker's request, which [Report.from_substrait](../reference/Report.from_substrait.md#sverify.Report.from_substrait) replays |
| `asof_max_pairs` | always null, kept for readers of earlier exports |
| [deterministic](../reference/types.Route.md#sverify.types.Route.deterministic), [rows](../reference/io.Fact.md#sverify.io.Fact.rows), `params`, [output](../reference/types.Counterexample.md#sverify.types.Counterexample.output) | as in the report |

`report.substrait_contract()` returns the same contract as JSON, for a sidecar file. `sv.Report.from_substrait(exported)` reads a plan back, in either format, and proves its contract again with the checker. The report it returns has the same postconditions and verdict. [Step 10 of Getting started](examples.md#10-a-proved-plan-for-any-substrait-consumer) exports a plan and shows the three modes.


# ODCS contracts

Sverify writes a node's contract as ODCS and reads ODCS contracts as conditions. The [Open Data Contract Standard](https://bitol-io.github.io/open-data-contract-standard/) (ODCS, Bitol, Linux Foundation AI & Data) describes a dataset's contract in YAML: its schema, quality rules, descriptions and owners. Sverify writes ODCS v3.2.0 (its `apiVersion`), and the tests validate every export against that release's JSON schema ([tests/standards/](https://github.com/AlexanderNenninger/sverify/blob/v0.13.2/python/tests/standards/odcs-json-schema-v3.2.0.json), [test_odcs.py](https://github.com/AlexanderNenninger/sverify/blob/v0.13.2/python/tests/test_odcs.py)). YAML needs PyYAML: `pip install 'sverify[odcs]'`. JSON needs nothing. The conditions [odcs.read](../reference/odcs.read.md#sverify.odcs.read) gives are SQL, so verifying with them needs an engine's extra, such as `sverify[duckdb]`.

Sverify reads the standard's own published examples, the 42 contracts of ODCS v3.2.0's `docs/examples` ([vendored](https://github.com/AlexanderNenninger/sverify/blob/v0.13.2/python/tests/standards/odcs-examples-v3.2.0/SOURCE), [ledger](https://github.com/AlexanderNenninger/sverify/blob/v0.13.2/python/tests/odcs_examples.json), `python -m sverify_dev.odcs_examples`). It reads 151 conditions from them. It leaves 22 rules unread, each with its reason and either the issue that would read it or why it does not by design. Of the 104 schema objects with conditions:

- 95 export and read back to the same conditions;
- 4 are not tried (a foreign key to another object);
- 5 are refused on a column type sverify does not read yet.

``` python
import pyarrow as pa
import sverify as sv
from ibis import _
from sverify import odcs
from sverify.io import StaticSource

shop_orders = StaticSource(pa.table({"id": [1, 2], "amount": [30, 5]}), name="orders")

@sv.transform(
    requires={"orders": [_.amount >= 0, _.amount < 1000, sv.key("id")]},
    ensures=[_.amount > 10, _.amount < 1000, sv.key("id")],
)
def paid_orders(orders):
    """Paid orders over ten."""
    return orders.filter(orders.amount > 10)

odcs.write(shop_orders.pipe(paid_orders), "paid.odcs.yaml", descriptions={"id": "the order's id"})

# Another team reads the contract and builds on it.
paid_contract = odcs.read("paid.odcs.yaml")

@sv.transform(requires={"paid": paid_contract.conditions()}, ensures=[_.doubled > 20])
def doubled_paid(paid):
    return paid.select(paid.id, doubled=paid.amount * 2)

print(doubled_paid.verify(tables={"paid": paid_contract.schema()}).verdict)
# proved
```

``` bash
# skip: runs on pipelines/orders.py, the reader's file
sverify contract export pipelines/orders.py:paid -o paid.odcs.yaml
```

The export is one schema object named after the node, with a property per column. Each sverify term maps to its ODCS field:

| Sverify | ODCS |
|----|----|
| a column the node proves NOT NULL | `required: true` |
| `sv.key(...)`, the first key whose columns are all NOT NULL | `primaryKey`, `primaryKeyPosition` |
| `sv.unique(col)` | `unique: true` |
| `sv.unique(a, b)` | a `duplicateValues` rule on the object, `arguments.properties`, `mustBe: 0` |
| `_.col.isin([...])` | an `invalidValues` rule, `arguments.validValues`, `mustBe: 0` |
| `sv.max_rows(n)` | a `rowCount` rule, `mustBeLessOrEqualTo: n` |
| `sv.rows_per(*cols, at_most=n)` | a [sql](../reference/types.Needed.md#sverify.types.Needed.sql) rule counting the keys with more than `n` rows |
| `sv.references(col, to=...)` | a `foreignKey` relationship on the property; for several columns, on the object with `from` and `to` lists |
| any other row condition, such as a range | a [sql](../reference/types.Needed.md#sverify.types.Needed.sql) rule, `SELECT COUNT(*) FROM {object} WHERE NOT COALESCE(<condition>, FALSE)`, `mustBe: 0` |
| the transform's docstring, `descriptions=` | `description` |

Every flag and rule carries a custom property [sverify](../reference/io.Stored.md#sverify.io.Stored.sverify) (vendor [sverify](../reference/io.Stored.md#sverify.io.Stored.sverify)) with its [status](../reference/Node.status.md#sverify.Node.status):

- [proved](../reference/types.Postcondition.md#sverify.types.Postcondition.proved) by the checker;
- [checked](../reference/types.Postcondition.md#sverify.types.Postcondition.checked) on the data at every refresh (`on_unproved="check"`);
- `declared`, neither proved nor checked.

The property's [label](../reference/label.md#sverify.label) is the condition as the transform states it. The document's own [sverify](../reference/io.Stored.md#sverify.io.Stored.sverify) property names the node, the sha256 of its plan (as the sink's [contract record](../semantics/stability.md) has it) and whether the whole contract is proved.

Sverify's conditions hold where they are TRUE. So the SQL rules count a NULL against the condition, and a value set marks its column `required`.

[odcs.read](../reference/odcs.read.md#sverify.odcs.read) takes ODCS 3.0 to 3.2 as a file, the text or a dict. It gives each schema object's conditions (`conditions(table)`) and its columns as an Ibis schema (`schema(table)`). Use them for [requires](../reference/ContractedTransform.md#sverify.ContractedTransform.requires) on an input or `ensures` on a node. [odcs.read](../reference/odcs.read.md#sverify.odcs.read) reads:

- the fields of the table above;
- `enum`;
- the bounds in `logicalTypeOptions`;
- `nullValues` and `missingValues` rules;
- any [sql](../reference/types.Needed.md#sverify.types.Needed.sql) rule of the form `SELECT COUNT(*) FROM {object} WHERE <rows that break it>` that must be 0.

ODCS leaves NULLs to `required`, so on a column that may be NULL a rule on values lets NULL through.

[odcs.read](../reference/odcs.read.md#sverify.odcs.read) lists the rules it cannot read in `unread`, each with the reason. These are free text, another engine's rules, patterns, thresholds other than 0, shares of rows and lower bounds on the row count. [read](../reference/odcs.read.md#sverify.odcs.read) warns with [odcs.UnreadRuleWarning](../reference/odcs.UnreadRuleWarning.md#sverify.odcs.UnreadRuleWarning), or raises with `strict=True`. A round trip, ODCS to sverify and back, keeps every rule sverify reads.

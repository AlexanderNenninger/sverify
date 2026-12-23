"""Contracts as users write them, in sverify's `requires` and `ensures`.

Maintainer tooling (`sverify_dev`): not in the wheel, and not part of sverify's
API.

`python/tests/user_contracts/` holds published check suites of three
data-quality tools, at a tag each (its `SOURCE`): Soda Core's checks (SodaCL
and Soda data contracts), Great Expectations' expectation suites and Pandera's
documented schemas, and ODCS contracts of the Data Contract CLI beyond the
standard's own examples (`odcs_examples`). Each check of the first three is
translated here by hand, in the three forms a user writes: a SQL condition, an
Ibis lambda and a closure from a factory (`sv.unique`, `sv.max_rows` and
`sv.references` for the table conditions). A check sverify cannot state names
the feature it waits on (`gaps`); a check the input's schema states, or that
always holds, says so (`by`).

Each form is run three ways under `sv.verify`, over a projection that keeps
every column: `ensures` alone, the check in `requires` and `ensures`, and the
check in `requires` with a weaker `ensures`. Then on data: a transform with
the check in `requires` runs on a `con.put` table that meets it, and must
raise `PreconditionError` once rows that break it are added. A run that
misses them is a wrong outcome, the top finding. The ODCS contracts are read
with `sverify.odcs.read`, and their conditions are run in `requires` and
`ensures` alike.

`MIXED` holds the bug class of #3087, preconditions discharged by label: several
lambdas, several closures of one factory, a false one among true ones, on a
`con.put` table and on a Delta table whose constraints and file statistics
discharge the true ones. The false one must still be checked on the data.

`python -m sverify_dev.user_contracts` prints the totals; `--write` rewrites
the ledger `python/tests/user_contracts.json` and `--check` exits 1 if it is
stale; `tests/test_user_contracts.py` compares a fresh run with it.
"""

from __future__ import annotations

import argparse
import collections
import json
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Any

import ibis

from sverify.conditions import DATASET_KINDS
from sverify_dev.generated import write_or_check
from sverify_dev.odcs_examples import _first_line

ROOT = Path(__file__).resolve().parents[3]
CORPUS = ROOT / "python" / "tests" / "user_contracts"
LEDGER = ROOT / "python" / "tests" / "user_contracts.json"

Cond = Any
Row = dict[str, Any]


# -- factories: the closures a user writes once and calls per column ------------


def not_null(col: str) -> Callable:
    return lambda t: t[col].notnull()


def between(col: str, lo: Any, hi: Any) -> Callable:
    """`lo <= col <= hi`, a missing value allowed (GE and Soda skip NULLs)."""
    return lambda t: t[col].between(lo, hi) | t[col].isnull()


def one_of(col: str, values: list[Any]) -> Callable:
    """`col` in `values`, a missing value allowed."""
    return lambda t: t[col].isin(values) | t[col].isnull()


def at_most(col: str, v: Any) -> Callable:
    return lambda t: t[col] <= v


def below(col: str, v: Any) -> Callable:
    return lambda t: t[col] < v


def at_least(col: str, v: Any) -> Callable:
    return lambda t: t[col] >= v


def above(col: str, v: Any) -> Callable:
    return lambda t: t[col] > v


def in_set(col: str, values: list[Any]) -> Callable:
    return lambda t: t[col].isin(values)


def matches(col: str, regex: str) -> Callable:
    return lambda t: t[col].re_search(regex)


def avoids(col: str, regex: str) -> Callable:
    """No value of `col` matches `regex`, a missing value allowed."""
    return lambda t: ~t[col].re_search(regex) | t[col].isnull()


def present(col: str, values: tuple[str, ...] = (), regex: str | None = None) -> Callable:
    """`col` holds no missing value: not NULL, none of `values`, no match of
    `regex` (Soda's `missing_values` and `missing_sql_regex`; Soda counts
    NULL as missing)."""

    def cond(t: Any) -> Any:
        c = t[col].notnull()
        if values:
            c = c & ~t[col].isin(list(values))
        if regex is not None:
            c = c & ~t[col].re_search(regex)
        return c

    return cond


def starts_with(col: str, prefix: str) -> Callable:
    return lambda t: t[col].startswith(prefix)


def length_at_least(col: str, n: int, *, nulls: bool) -> Callable:
    if nulls:
        return lambda t: (t[col].length() >= n) | t[col].isnull()
    return lambda t: t[col].length() >= n


def length_at_most(col: str, n: int) -> Callable:
    return lambda t: (t[col].length() <= n) | t[col].isnull()


def never(col: str, value: Any) -> Callable:
    """`col` is never `value` (a count of rows with it must be 0)."""
    return lambda t: (t[col] != value) | t[col].isnull()


def only_if(col: str, value: Any, then: str, allowed: list[Any]) -> Callable:
    """Where `col = value`, `then` is one of `allowed` or missing."""
    return lambda t: ibis.ifelse(t[col] == value, t[then].isin(allowed) | t[then].isnull(), True)


def same(a: str, b: str) -> Callable:
    return lambda t: t[a] == t[b]


def greater(a: str, b: str) -> Callable:
    return lambda t: t[a] > t[b]


def named(name: str, cond: Callable) -> Callable:
    """`cond` under a name of its own: a factory can't otherwise give its
    closures distinct labels, and sverify refuses two conditions of one label
    in one `requires` (#3087)."""

    def check(t: Any) -> Any:
        return cond(t)

    check.__name__ = check.__qualname__ = name
    return check


# -- the input tables, with rows that meet every check on them ------------------

TABLES: dict[str, dict[str, str]] = {
    # Soda Core
    "dim_customer": {
        "id": "string",
        "birth_date": "date",
        "phone": "string",
        "email": "string",
        "number_cars_owned": "int64",
        "first_name": "string",
        "comment": "string",
        "country": "string",
        "size": "string",
        "currency": "string",
        "middle_name": "string",
        "total_children": "int64",
    },
    "CUSTOMERS": {"id": "string", "size": "string", "created": "timestamp", "distance": "float64"},
    "dim_department_group": {"department_group_name": "string"},
    "dim_employee": {"department_name": "string", "last_name": "string", "address_line1": "string"},
    # Great Expectations
    "titanic": {
        "Name": "string",
        "PClass": "string",
        "Age": "float64",
        "Sex": "string",
        "Survived": "int64",
        "SexCode": "int64",
    },
    "visitors": {"event_type": "string"},
    "profiled": {"Unnamed: 0": "int64", "PClass": "string"},
    # Pandera
    "checks": {
        "column1": "int64",
        "column2": "string",
        "small_values": "float64",
        "one_to_three": "int64",
        "phone_number": "string",
        "a": "int64",
        "age": "int64",
        "sex": "string",
    },
    "transactions": {"transaction_id": "string", "currency": "string", "amount_minor": "int64"},
    "matches": {
        "_merge": "string",
        "currency_bank": "string",
        "currency_ledger": "string",
        "amount_minor_bank": "int64",
        "amount_minor_ledger": "int64",
    },
    "prices": {"state": "string", "city": "string", "price": "int64"},
    "model": {"a": "int64", "b": "string", "c": "float64"},
    "products": {"name": "string", "price": "float64", "sku": "int64"},
    "ab": {"a": "int64", "b": "int64"},
}

GOOD: dict[str, list[Row]] = {
    "dim_customer": [
        {
            "id": "ID1",
            "birth_date": date(1990, 1, 2),
            "phone": "555-0100",
            "email": "ada@example.org",
            "number_cars_owned": 1,
            "first_name": "Ada",
            "comment": "regular",
            "country": "UK",
            "size": "S",
            "currency": "pounds",
            "middle_name": "Ann",
            "total_children": 0,
        },
        {
            "id": "ID2",
            "birth_date": date(1985, 5, 6),
            "phone": "555-0101",
            "email": "bo@example.org",
            "number_cars_owned": None,
            "first_name": "Bo",
            "comment": None,
            "country": "DE",
            "size": "N/A",
            "currency": "euros",
            "middle_name": "Lee",
            "total_children": None,
        },
        {
            "id": "ID3",
            "birth_date": date(2001, 9, 10),
            "phone": "555-0102",
            "email": None,
            "number_cars_owned": 6,
            "first_name": "Cy",
            "comment": "",
            "country": None,
            "size": None,
            "currency": None,
            "middle_name": "Kay",
            "total_children": 12,
        },
    ],
    "CUSTOMERS": [
        {"id": "a", "size": "S", "created": datetime(2024, 1, 1, 8), "distance": 12.5},
        {"id": "b", "size": "L", "created": datetime(2024, 1, 1, 9), "distance": None},
    ],
    "dim_department_group": [{"department_group_name": "Sales"}, {"department_group_name": None}],
    "dim_employee": [
        {"department_name": "Sales", "last_name": "Smith", "address_line1": "1 Main St"},
        {"department_name": "R&D", "last_name": "Jones", "address_line1": "2 High St"},
    ],
    "titanic": [
        {
            "Name": "Allen, Miss Elisabeth Walton",
            "PClass": "1st",
            "Age": 29.0,
            "Sex": "female",
            "Survived": 1,
            "SexCode": 1,
        },
        {
            "Name": "Abbing, Mr Anthony",
            "PClass": None,
            "Age": None,
            "Sex": "male",
            "Survived": 0,
            "SexCode": 0,
        },
    ],
    "visitors": [{"event_type": "page_load"}, {"event_type": "page_view"}, {"event_type": None}],
    "profiled": [{"Unnamed: 0": 1, "PClass": "a"}, {"Unnamed: 0": 2, "PClass": None}],
    "checks": [
        {
            "column1": 10,
            "column2": "value_1",
            "small_values": 99.5,
            "one_to_three": 3,
            "phone_number": "555-abc",
            "a": 1,
            "age": 25,
            "sex": "M",
        },
        {
            "column1": -3,
            "column2": "value_2",
            "small_values": -1.0,
            "one_to_three": 1,
            "phone_number": "x",
            "a": 7,
            "age": 13,
            "sex": "F",
        },
    ],
    "transactions": [
        {"transaction_id": "txn-001", "currency": "GBP", "amount_minor": 12500},
        {"transaction_id": "txn-002", "currency": "EUR", "amount_minor": -2400},
    ],
    "matches": [
        {
            "_merge": "both",
            "currency_bank": "GBP",
            "currency_ledger": "GBP",
            "amount_minor_bank": 12500,
            "amount_minor_ledger": 12500,
        }
    ],
    "prices": [
        {"state": "FL", "city": "Orlando", "price": 8},
        {"state": "CA", "city": "Fresno", "price": 20},
    ],
    "model": [{"a": 1, "b": "a", "c": 0.0}, {"a": 2, "b": "c", "c": 1.0}],
    "products": [{"name": "pen", "price": 0.0, "sku": 1}, {"name": "ink", "price": 2.5, "sku": 2}],
    "ab": [{"a": 2, "b": 1}, {"a": 4, "b": 3}],
}

#: A transform of two inputs, for a check that names a second table. It
#: passes the first through without reading the second, which a foreign key
#: may still name (#3132).
TWO_INPUTS: dict[str, Callable] = {
    "dim_department_group": lambda dim_department_group, dim_employee: dim_department_group,
}


# -- the checks -----------------------------------------------------------------


@dataclass(frozen=True)
class Check:
    """One check of a published suite, and its translation."""

    id: str
    source: str
    """The vendored file, relative to `CORPUS`."""
    quote: str
    """Text of `source` the check is written in."""
    table: str = ""
    sql: str | None = None
    lam: Callable | None = None
    fac: Callable | None = None
    cond: Cond = None
    """A table condition: `sv.unique`, `sv.max_rows`, `sv.references`."""
    weaker: str | None = None
    """A SQL condition the check implies, for `ensures`."""
    bad: tuple[Row, ...] | int = ()
    """Rows that break the check: each overrides the table's first good
    row; a number is that many copies of it."""
    gaps: tuple[str, ...] = ()
    """The features sverify lacks to state the check (or the rest of it)."""
    by: str | None = None
    """Why the check needs no condition: "schema" or "vacuous"."""
    note: str = ""
    passes: tuple[str, ...] = ()
    """For a check that lets some rows fail, the tool's threshold (as
    `sv.threshold` takes it); the forms are its strict condition."""
    none_failing: float = 0
    """The tool's measure when no row fails, the empty table included."""


# The feature a check waits on, one name each across the corpus; the checks
# on a dataset as a whole take sverify's own names for them.
ROW_COUNT_MIN = DATASET_KINDS["row_count_lower_bound"].name
PERCENT = "percent threshold"
STATISTIC = DATASET_KINDS["aggregate_statistic"].name
DISTRIBUTION = "distribution test"
FRESHNESS = DATASET_KINDS["freshness"].name
CROSS_METRIC = DATASET_KINDS["other_dataset"].name
NAMED_FORMAT = "named format"
OTHER_TOOL = "another tool's rule language"
FK_ENSURES = "foreign key in ensures"
NESTED = "condition on a nested field"


#: Great Expectations' regular expression for a titanic passenger's name.
TITANIC_NAME = r"[A-Z][a-z]+(?: \([A-Z][a-z]+\))?, "


def _checks() -> tuple[Check, ...]:
    import sverify as sv

    ov, dcl, cust = (
        "soda-core/overview-main.md",
        "soda-core/data-contracts-language.md",
        ("soda-core/customers.contract.yml"),
    )
    titanic, profiler = (
        "great_expectations/titanic_expectations.json",
        ("great_expectations/BasicDatasetProfiler_expectations.json"),
    )
    param = "great_expectations/parameterized_expectation_suite_fixture.json"
    pchecks, pfin, pibis = (
        "pandera/checks.md",
        "pandera/financial_reconciliation.md",
        "pandera/ibis.md",
    )
    return (
        # -- Soda Core: SodaCL (overview-main.md) --
        Check(
            "soda/row_count_between",
            ov,
            "row_count between 10 and 1000",
            "dim_customer",
            cond=sv.max_rows(1000),
            bad=1001,
            gaps=(ROW_COUNT_MIN,),
            note="the upper bound is sv.max_rows(1000); the lower one has no condition",
        ),
        Check(
            "soda/missing_count_birth_date",
            ov,
            "missing_count(birth_date) = 0",
            "dim_customer",
            sql="birth_date IS NOT NULL",
            lam=lambda t: t.birth_date.notnull(),
            fac=not_null("birth_date"),
            bad=({"birth_date": None},),
        ),
        Check(
            "soda/invalid_percent_phone",
            ov,
            "invalid_percent(phone) < 1 %",
            gaps=(NAMED_FORMAT,),
        ),
        Check(
            "soda/invalid_count_cars",
            ov,
            "invalid_count(number_cars_owned) = 0",
            "dim_customer",
            sql="number_cars_owned BETWEEN 1 AND 6 OR number_cars_owned IS NULL",
            lam=lambda t: t.number_cars_owned.between(1, 6) | t.number_cars_owned.isnull(),
            fac=between("number_cars_owned", 1, 6),
            weaker="number_cars_owned >= 0 OR number_cars_owned IS NULL",
            bad=({"number_cars_owned": 7}, {"number_cars_owned": 0}),
            note="Soda counts a missing value as missing, not invalid",
        ),
        Check(
            "soda/duplicate_count_phone",
            ov,
            "duplicate_count(phone) = 0",
            "dim_customer",
            cond=sv.unique("phone"),
            bad=({},),
            note="sv.unique counts NULLs as one key; Soda's duplicate_count skips them",
        ),
        Check("soda/avg_safety_stock", ov, "avg(safety_stock_level) > 50", gaps=(STATISTIC,)),
        Check(
            "soda/schema",
            ov,
            "when required column missing: [dealer_price, list_price]",
            by="schema",
        ),
        Check("soda/freshness_start_date", ov, "freshness(start_date) < 1d", gaps=(FRESHNESS,)),
        Check(
            "soda/reference_department",
            ov,
            "values in (department_group_name) must exist in dim_employee (department_name)",
            "dim_department_group",
            cond=sv.references("department_group_name", to=("dim_employee", "department_name")),
            bad=({"department_group_name": "Legal"},),
            gaps=(FK_ENSURES,),
        ),
        # -- Soda Core: a data contract (customers.contract.yml) --
        Check(
            "soda/customers_id_no_missing",
            cust,
            "type: no_missing_values",
            "CUSTOMERS",
            sql="id IS NOT NULL",
            lam=lambda t: t.id.notnull(),
            fac=not_null("id"),
            bad=({"id": None},),
        ),
        Check(
            "soda/customers_id_no_duplicate",
            cust,
            "type: no_duplicate_values",
            "CUSTOMERS",
            cond=sv.unique("id"),
            bad=({},),
        ),
        Check(
            "soda/customers_size_invalid_count",
            cust,
            "must_be_less_than: 10",
            "CUSTOMERS",
            sql="size IN ('S', 'M', 'L') OR size IS NULL",
            lam=lambda t: t.size.isin(["S", "M", "L"]) | t.size.isnull(),
            fac=one_of("size", ["S", "M", "L"]),
            bad=({"size": "XL"},),
            passes=("< 10",),
        ),
        Check("soda/customers_freshness", cust, "freshness_in_hours", gaps=(FRESHNESS,)),
        Check(
            "soda/customers_us_avg_distance",
            cust,
            "AVG(CASE WHEN country = 'US' THEN distance END)",
            gaps=(STATISTIC,),
        ),
        Check("soda/customers_rows_exist", cust, "type: rows_exist", gaps=(ROW_COUNT_MIN,)),
        # -- Soda Core: data contract language (data-contracts-language.md) --
        Check(
            "soda/duplicate_count_last_name",
            dcl,
            "name: Fewer than 10 duplicate names",
            "dim_employee",
            cond=sv.unique("last_name"),
            bad=({},),
            passes=("< 10",),
        ),
        Check(
            "soda/duplicate_percent_address",
            dcl,
            "type: duplicate_percent",
            "dim_employee",
            cond=sv.unique("address_line1"),
            bad=({},),
            passes=("< 1",),
        ),
        Check(
            "soda/no_duplicate_phone_email",
            dcl,
            "columns: ['phone', 'email']",
            "dim_customer",
            cond=sv.unique("phone", "email"),
            bad=({},),
        ),
        Check("soda/freshness_in_days", dcl, "type: freshness_in_days", gaps=(FRESHNESS,)),
        Check(
            "soda/missing_count_middle_name",
            dcl,
            "missing_values: ['xxx', 'none', 'NA']",
            "dim_customer",
            sql="middle_name IS NOT NULL AND middle_name NOT IN ('xxx', 'none', 'NA')",
            lam=lambda t: t.middle_name.notnull() & ~t.middle_name.isin(["xxx", "none", "NA"]),
            fac=present("middle_name", ("xxx", "none", "NA")),
            bad=({"middle_name": "NA"}, {"middle_name": None}),
            passes=("< 10",),
        ),
        Check(
            "soda/missing_percent_first_name",
            dcl,
            "missing_sql_regex: '[\\s]'",
            "dim_customer",
            sql="first_name IS NOT NULL AND NOT REGEXP_MATCHES(first_name, '[\\s]')",
            lam=lambda t: t.first_name.notnull() & ~t.first_name.re_search(r"[\s]"),
            fac=present("first_name", regex=r"[\s]"),
            bad=({"first_name": "A da"}, {"first_name": None}),
            passes=("< 1",),
        ),
        Check(
            "soda/row_count_between_100_120",
            dcl,
            "must_be_between: [100, 120]",
            gaps=(ROW_COUNT_MIN,),
        ),
        Check("soda/avg_yearly_income", dcl, "must_be_between: [50000, 80000]", gaps=(STATISTIC,)),
        Check("soda/sum_total_children", dcl, "type: sum", gaps=(STATISTIC,)),
        Check(
            "soda/us_count_must_be_0",
            dcl,
            "expression_sql: COUNT(CASE WHEN country = 'US' THEN 1 END)",
            "dim_customer",
            sql="country <> 'US' OR country IS NULL",
            lam=lambda t: (t.country != "US") | t.country.isnull(),
            fac=never("country", "US"),
            bad=({"country": "US"},),
            note="a count that must be 0 is a condition on every row",
        ),
        Check(
            "soda/us_count_not_between",
            dcl,
            "must_be_not_between: [0, 5]",
            gaps=(ROW_COUNT_MIN,),
            note="it fails when no row is from the US: at least 6 US rows, a lower bound",
        ),
        Check(
            "soda/first_name_min_length",
            dcl,
            "valid_min_length: 2",
            "dim_customer",
            sql="LENGTH(first_name) >= 2 OR first_name IS NULL",
            lam=lambda t: (t.first_name.length() >= 2) | t.first_name.isnull(),
            fac=length_at_least("first_name", 2, nulls=True),
            weaker="LENGTH(first_name) >= 1 OR first_name IS NULL",
            bad=({"first_name": "A"},),
        ),
        Check("soda/email_invalid_count", dcl, "valid_format: email", gaps=(NAMED_FORMAT,)),
        Check(
            "soda/id_invalid_percent",
            dcl,
            "valid_sql_regex: '^ID.$'",
            "dim_customer",
            sql="REGEXP_MATCHES(id, '^ID.$') OR id IS NULL",
            lam=lambda t: t.id.re_search("^ID.$") | t.id.isnull(),
            fac=lambda t: matches("id", "^ID.$")(t) | t.id.isnull(),
            bad=({"id": "c1"},),
            passes=("< 5",),
            note="Soda leaves a missing value out of the invalid ones",
        ),
        Check(
            "soda/total_children_invalid_count",
            dcl,
            "name: Acceptable range of offspring count",
            "dim_customer",
            sql="total_children BETWEEN 0 AND 12 OR total_children IS NULL",
            lam=lambda t: t.total_children.between(0, 12) | t.total_children.isnull(),
            fac=between("total_children", 0, 12),
            bad=({"total_children": 13}, {"total_children": -1}),
            passes=("< 10",),
        ),
        Check(
            "soda/comment_max_length",
            dcl,
            "valid_max_length: 160",
            "dim_customer",
            sql="LENGTH(comment) <= 160 OR comment IS NULL",
            lam=lambda t: (t.comment.length() <= 160) | t.comment.isnull(),
            fac=length_at_most("comment", 160),
            bad=({"comment": "x" * 161},),
        ),
        Check(
            "soda/country_reference_percent",
            dcl,
            "valid_values_reference_data:",
            gaps=(FK_ENSURES,),
            note="the percent is a threshold; its strict condition is a foreign key",
        ),
        Check(
            "soda/size_valid_values",
            dcl,
            "missing_values: ['N/A']\n    valid_values: ['S', 'M', 'L']",
            "dim_customer",
            sql="size IN ('S', 'M', 'L', 'N/A') OR size IS NULL",
            lam=lambda t: t.size.isin(["S", "M", "L", "N/A"]) | t.size.isnull(),
            fac=one_of("size", ["S", "M", "L", "N/A"]),
            weaker="size IN ('S', 'M', 'L', 'XL', 'N/A') OR size IS NULL",
            bad=({"size": "XL"},),
            note="a missing value ('N/A' or NULL) is not invalid",
        ),
        Check(
            "soda/currency_filtered",
            dcl,
            "filter_sql: country = 'UK'",
            "dim_customer",
            sql="NOT COALESCE(country = 'UK', FALSE) OR currency = 'pounds' OR currency IS NULL",
            lam=lambda t: ibis.ifelse(
                t.country == "UK", (t.currency == "pounds") | t.currency.isnull(), True
            ),
            fac=only_if("country", "UK", "currency", ["pounds"]),
            bad=({"currency": "euros"},),
        ),
        # -- Great Expectations: titanic_expectations.json --
        *(
            Check(f"ge/column_to_exist_{c}", titanic, f'"column": "{c}"', by="schema")
            for c in ("Name", "PClass", "Age", "Sex", "Survived", "SexCode")
        ),
        Check("ge/mean_age", titanic, "expect_column_mean_to_be_between", gaps=(STATISTIC,)),
        Check(
            "ge/age_between",
            titanic,
            "expect_column_values_to_be_between",
            "titanic",
            sql='"Age" BETWEEN 0 AND 80 OR "Age" IS NULL',
            lam=lambda t: t.Age.between(0, 80) | t.Age.isnull(),
            fac=between("Age", 0, 80),
            weaker='"Age" >= 0 OR "Age" IS NULL',
            bad=({"Age": 80.5}, {"Age": -1.0}),
        ),
        Check(
            "ge/name_regex_mostly",
            titanic,
            '"mostly": 0.95',
            "titanic",
            sql=f'REGEXP_MATCHES("Name", \'{TITANIC_NAME}\') OR "Name" IS NULL',
            lam=lambda t: t.Name.re_search(TITANIC_NAME) | t.Name.isnull(),
            fac=lambda t: matches("Name", TITANIC_NAME)(t) | t.Name.isnull(),
            bad=({"Name": "nobody"},),
            passes=(">= 0.95",),
            none_failing=1,
            note="GE's measure is the share of non-NULL rows that pass",
        ),
        Check(
            "ge/pclass_in_set",
            titanic,
            '"value_set": [\n          "1st"',
            "titanic",
            sql="\"PClass\" IN ('1st', '2nd', '3rd') OR \"PClass\" IS NULL",
            lam=lambda t: t.PClass.isin(["1st", "2nd", "3rd"]) | t.PClass.isnull(),
            fac=one_of("PClass", ["1st", "2nd", "3rd"]),
            bad=({"PClass": "4th"},),
        ),
        # -- Great Expectations: visitors_exp.json --
        Check(
            "ge/event_type_in_set",
            "great_expectations/visitors_exp.json",
            '"page_load"',
            "visitors",
            sql="event_type IN ('page_load', 'page_view') OR event_type IS NULL",
            lam=lambda t: t.event_type.isin(["page_load", "page_view"]) | t.event_type.isnull(),
            fac=one_of("event_type", ["page_load", "page_view"]),
            weaker="event_type <> 'click' OR event_type IS NULL",
            bad=({"event_type": "click"},),
        ),
        # -- Great Expectations: parameterized suites --
        Check(
            "ge/row_count_equal_parameter",
            param,
            "expect_table_row_count_to_equal",
            gaps=(CROSS_METRIC,),
        ),
        Check(
            "ge/unique_value_count_parameter",
            param,
            "expect_column_unique_value_count_to_be_between",
            gaps=(CROSS_METRIC, STATISTIC),
        ),
        Check(
            "ge/unique_value_count_expression",
            "great_expectations/parameterized_expression_expectation_suite_fixture.json",
            "trunc(0.9 *",
            gaps=(CROSS_METRIC, STATISTIC),
        ),
        # -- Great Expectations: BasicDatasetProfiler_expectations.json --
        Check(
            "ge/row_count_at_least_0",
            profiler,
            '"min_value": 0,\n        "max_value": null',
            by="vacuous",
        ),
        Check(
            "ge/columns_ordered_list",
            profiler,
            "expect_table_columns_to_match_ordered_list",
            by="schema",
        ),
        Check("ge/type_list", profiler, "expect_column_values_to_be_in_type_list", by="schema"),
        Check(
            "ge/not_null_mostly",
            profiler,
            '"mostly": 0.5',
            "profiled",
            sql='"Unnamed: 0" IS NOT NULL',
            lam=lambda t: t["Unnamed: 0"].notnull(),
            fac=not_null("Unnamed: 0"),
            bad=({"Unnamed: 0": None},),
            passes=(">= 0.5",),
            none_failing=1,
        ),
        Check(
            "ge/values_unique",
            profiler,
            "expect_column_values_to_be_unique",
            "profiled",
            cond=sv.unique("Unnamed: 0"),
            bad=({},),
        ),
        Check(
            "ge/pclass_not_match_regex",
            profiler,
            "expect_column_values_to_not_match_regex",
            "profiled",
            sql='NOT REGEXP_MATCHES("PClass", \'^\\s+|\\s+$\') OR "PClass" IS NULL',
            lam=lambda t: ~t.PClass.re_search(r"^\s+|\s+$") | t.PClass.isnull(),
            fac=avoids("PClass", r"^\s+|\s+$"),
            bad=({"PClass": " a"},),
        ),
        Check(
            "ge/distinct_values_in_set",
            profiler,
            "expect_column_distinct_values_to_be_in_set",
            "profiled",
            sql="\"PClass\" IN ('a', 'b', 'c') OR \"PClass\" IS NULL",
            lam=lambda t: t.PClass.isin(["a", "b", "c"]) | t.PClass.isnull(),
            fac=one_of("PClass", ["a", "b", "c"]),
            bad=({"PClass": "d"},),
            note="the distinct values are in the set exactly when every value is",
        ),
        Check(
            "ge/unique_value_count",
            profiler,
            "expect_column_unique_value_count_to_be_between",
            gaps=(STATISTIC,),
        ),
        Check(
            "ge/proportion_unique",
            profiler,
            "expect_column_proportion_of_unique_values_to_be_between",
            gaps=(STATISTIC,),
        ),
        Check("ge/median_age", profiler, "expect_column_median_to_be_between", gaps=(STATISTIC,)),
        Check(
            "ge/quantiles_age",
            profiler,
            "expect_column_quantile_values_to_be_between",
            gaps=(STATISTIC,),
        ),
        Check(
            "ge/kl_divergence_age",
            profiler,
            "expect_column_kl_divergence_to_be_less_than",
            gaps=(DISTRIBUTION,),
        ),
        # -- Pandera: checks.md --
        Check(
            "pandera/check_lt_10",
            pchecks,
            "check_lt_10 = pa.Check(lambda s: s <= 10)",
            "checks",
            sql="column1 <= 10",
            lam=lambda t: t.column1 <= 10,
            fac=at_most("column1", 10),
            weaker="column1 < 100",
            bad=({"column1": 11},),
        ),
        Check(
            "pandera/startswith_value",
            pchecks,
            'pa.Check(lambda s: s.str.startswith("value"))',
            "checks",
            sql="starts_with(column2, 'value')",
            lam=lambda t: t.column2.startswith("value"),
            fac=starts_with("column2", "value"),
            weaker="column2 LIKE 'val%'",
            bad=({"column2": "other"},),
        ),
        Check(
            "pandera/split_shape",
            pchecks,
            'pa.Check(lambda s: s.str.split("_", expand=True).shape[1] == 2)',
            gaps=(STATISTIC,),
            note="the widest split has two parts: no row has two underscores, and one has one",
        ),
        Check(
            "pandera/less_than_100",
            pchecks,
            "pa.Check.less_than(100)",
            "checks",
            sql="small_values < 100",
            lam=lambda t: t.small_values < 100,
            fac=below("small_values", 100),
            weaker="small_values <= 100",
            bad=({"small_values": 100.0},),
        ),
        Check(
            "pandera/isin_1_2_3",
            pchecks,
            "pa.Check.isin([1, 2, 3])",
            "checks",
            sql="one_to_three IN (1, 2, 3)",
            lam=lambda t: t.one_to_three.isin([1, 2, 3]),
            fac=in_set("one_to_three", [1, 2, 3]),
            weaker="one_to_three BETWEEN 0 AND 3",
            bad=({"one_to_three": 4},),
        ),
        Check(
            "pandera/str_matches",
            pchecks,
            "pa.Check.str_matches(r'^[a-z0-9-]+$')",
            "checks",
            sql="REGEXP_MATCHES(phone_number, '^[a-z0-9-]+$')",
            lam=lambda t: t.phone_number.re_search(r"^[a-z0-9-]+$"),
            fac=matches("phone_number", r"^[a-z0-9-]+$"),
            weaker="LENGTH(phone_number) >= 1",
            bad=({"phone_number": "555 ABC"},),
        ),
        Check(
            "pandera/mean_gt_5",
            pchecks,
            "pa.Check(lambda s: s.mean() > 5, element_wise=False)",
            gaps=(STATISTIC,),
        ),
        Check(
            "pandera/vectorized_gt_0",
            pchecks,
            "pa.Check(lambda s: s > 0, element_wise=False)",
            "checks",
            sql="a > 0",
            lam=lambda t: t.a > 0,
            fac=above("a", 0),
            weaker="a >= 0",
            bad=({"a": 0},),
        ),
        Check(
            "pandera/groupby_mean",
            pchecks,
            'groupby="age_less_than_20"',
            gaps=(STATISTIC,),
        ),
        Check("pandera/groupby_sum", pchecks, 'g[(True, "F")].sum() == 9.1', gaps=(STATISTIC,)),
        Check(
            "pandera/age_gt_0",
            pchecks,
            '"age": pa.Column(int, pa.Check(lambda s: s > 0))',
            "checks",
            sql="age > 0",
            lam=lambda t: t.age > 0,
            fac=above("age", 0),
            weaker="age >= 1",
            bad=({"age": 0},),
        ),
        Check(
            "pandera/sex_isin",
            pchecks,
            'pa.Check(lambda s: s.isin(["M", "F"]))',
            "checks",
            sql="sex IN ('M', 'F')",
            lam=lambda t: t.sex.isin(["M", "F"]),
            fac=in_set("sex", ["M", "F"]),
            weaker="sex IS NOT NULL",
            bad=({"sex": "X"},),
        ),
        Check(
            "pandera/wide_group_means",
            pchecks,
            'pa.Check(lambda g: g["A"].mean() < g["B"].mean(), groupby="group")',
            gaps=(STATISTIC,),
        ),
        Check(
            "pandera/wide_column_means",
            pchecks,
            'lambda df: df["height_A"].mean() < df["height_B"].mean()',
            gaps=(STATISTIC,),
        ),
        Check("pandera/normaltest", pchecks, "test=normaltest", gaps=(DISTRIBUTION,)),
        # -- Pandera: financial_reconciliation.md --
        Check(
            "pandera/transaction_id_length",
            pfin,
            "pa.Check.str_length(min_value=1)",
            "transactions",
            sql="LENGTH(transaction_id) >= 1",
            lam=lambda t: t.transaction_id.length() >= 1,
            fac=length_at_least("transaction_id", 1, nulls=False),
            weaker="transaction_id IS NOT NULL",
            bad=({"transaction_id": ""},),
        ),
        Check(
            "pandera/transaction_id_unique",
            pfin,
            "unique=True",
            "transactions",
            cond=sv.unique("transaction_id"),
            bad=({},),
        ),
        Check(
            "pandera/currency_isin",
            pfin,
            'pa.Check.isin(["GBP", "EUR", "USD"])',
            "transactions",
            sql="currency IN ('GBP', 'EUR', 'USD')",
            lam=lambda t: t.currency.isin(["GBP", "EUR", "USD"]),
            fac=in_set("currency", ["GBP", "EUR", "USD"]),
            weaker="currency <> 'JPY'",
            bad=({"currency": "JPY"},),
        ),
        Check(
            "pandera/amount_not_nullable",
            pfin,
            "Columns are required and non-nullable by default.",
            "transactions",
            sql="amount_minor IS NOT NULL",
            lam=lambda t: t.amount_minor.notnull(),
            fac=not_null("amount_minor"),
            bad=({"amount_minor": None},),
        ),
        Check("pandera/nonempty_export", pfin, 'name="nonempty_export"', gaps=(ROW_COUNT_MIN,)),
        Check("pandera/strict", pfin, "strict=True,", by="schema"),
        Check(
            "pandera/present_in_both",
            pfin,
            'lambda df: df["_merge"].eq("both")',
            "matches",
            sql="_merge = 'both'",
            lam=lambda t: t._merge == "both",
            fac=in_set("_merge", ["both"]),
            bad=({"_merge": "left_only"}, {"_merge": None}),
        ),
        Check(
            "pandera/same_currency",
            pfin,
            'lambda df: df["currency_bank"].eq(df["currency_ledger"])',
            "matches",
            sql="currency_bank = currency_ledger",
            lam=lambda t: t.currency_bank == t.currency_ledger,
            fac=same("currency_bank", "currency_ledger"),
            bad=({"currency_ledger": "EUR"}, {"currency_ledger": None}),
        ),
        Check(
            "pandera/same_amount",
            pfin,
            '.eq(df["amount_minor_ledger"])',
            "matches",
            sql="amount_minor_bank = amount_minor_ledger",
            lam=lambda t: t.amount_minor_bank == t.amount_minor_ledger,
            fac=same("amount_minor_bank", "amount_minor_ledger"),
            weaker="amount_minor_bank - amount_minor_ledger = 0",
            bad=({"amount_minor_ledger": 1},),
            note="fillna(False) makes a missing amount fail, as a NULL comparison does",
        ),
        # -- Pandera: ibis.md --
        Check(
            "pandera/price_in_range",
            pibis,
            'price: int = pa.Field(in_range={"min_value": 5, "max_value": 20})',
            "prices",
            sql="price BETWEEN 5 AND 20",
            lam=lambda t: t.price.between(5, 20),
            fac=lambda t: t.price.between(5, 20),
            weaker="price > 0",
            bad=({"price": 21},),
            note="the factory form is the lambda: Pandera's in_range is one check",
        ),
        Check(
            "pandera/b_isin_abc",
            pibis,
            'b: str = pa.Field(isin=[*"abc"])',
            "model",
            sql="b IN ('a', 'b', 'c')",
            lam=lambda t: t.b.isin(["a", "b", "c"]),
            fac=in_set("b", ["a", "b", "c"]),
            bad=({"b": "d"},),
        ),
        Check(
            "pandera/c_ge_0_le_1",
            pibis,
            "c: float = pa.Field(ge=0.0, le=1.0)",
            "model",
            sql="c >= 0.0 AND c <= 1.0",
            lam=lambda t: (t.c >= 0.0) & (t.c <= 1.0),
            fac=between("c", 0.0, 1.0),
            weaker="c >= 0.0",
            bad=({"c": 1.1}, {"c": -0.1}),
            note="the factory allows a NULL, which Pandera's non-nullable column does not",
        ),
        Check(
            "pandera/price_ge_0",
            pibis,
            'price: FieldType[float, pa.Field(ge=0.0, description="Unit price")]',
            "products",
            sql="price >= 0.0",
            lam=lambda t: t.price >= 0.0,
            fac=at_least("price", 0.0),
            weaker="price > -1.0",
            bad=({"price": -0.5},),
        ),
        Check(
            "pandera/sku_unique",
            pibis,
            'sku: FieldType[int, pa.Field(unique=True, title="SKU")]',
            "products",
            cond=sv.unique("sku"),
            bad=({},),
        ),
        Check(
            "pandera/col1_gt_col2",
            pibis,
            'pa.Check(col1_gt_col2, col1="a", col2="b")',
            "ab",
            sql="a > b",
            lam=lambda t: t.a > t.b,
            fac=greater("a", "b"),
            weaker="a >= b",
            bad=({"a": 1},),
        ),
        Check(
            "pandera/is_positive_df",
            pibis,
            "pa.Check(is_positive_df)",
            "ab",
            sql="a > 0 AND b > 0",
            lam=lambda t: (t.a > 0) & (t.b > 0),
            fac=lambda t: above("a", 0)(t) & above("b", 0)(t),
            weaker="a + b > 0",
            bad=({"b": 0},),
        ),
    )


# -- running a check ------------------------------------------------------------


def _table(name: str) -> Any:
    return ibis.table(TABLES[name], name=name)


def _verdict(table: str, requires: list[Cond], ensures: list[Cond]) -> str:
    """`proved`, `unproved: <why>` or `refused: <error>` for a projection of
    `table` that keeps every column."""
    import sverify as sv

    t = _table(table)
    others = {n: _table(n) for n in TABLES if n != table and n in _needed(requires)}
    try:
        report = sv.verify(
            t.select(*t.columns),
            requires={table: requires} if requires else None,
            ensures=ensures,
            tables=others or None,
            counterexamples=0,
        )
    except Exception as e:  # noqa: BLE001 - a refusal is part of the record
        return f"refused: {_first_line(e)}"
    return _said(report)


def _said(report: Any) -> str:
    """`proved`, or `unproved:` and what is known of each unproved
    postcondition, with the preconditions it would need."""
    import sverify as sv

    if report.verdict == sv.Verdict.PROVED:
        return "proved"
    why = set()
    for p in report.ensures:
        if not p.proved:
            needs = ", ".join(n.sql for n in p.needs)
            why.add(p.value + (f" (needs {needs})" if needs else ""))
    return "unproved: " + "; ".join(sorted(why))


def _needed(conds: list[Cond]) -> set[str]:
    """The other tables `conds` name (a foreign key's)."""
    from sverify.conditions import References

    return {c.table for c in conds if isinstance(c, References)}


def _rows(check: Check, *, bad: bool) -> dict[str, list[Row]]:
    good = GOOD[check.table]
    rows = list(good)
    if bad:
        if isinstance(check.bad, int):
            rows += [dict(good[0]) for _ in range(check.bad)]
        else:
            rows += [{**good[0], **b} for b in check.bad]
    out = {check.table: rows}
    if check.table in TWO_INPUTS:
        out.update({n: GOOD[n] for n in TABLES if n != check.table and n in _needed([check.cond])})
    return out


def _on_data(check: Check, cond: Cond) -> str:
    """Whether a transform (a projection, or `TWO_INPUTS`) with `cond` in
    `requires` runs on the good rows and refuses them once the bad rows are
    added: `checked`, or what went wrong."""
    import pyarrow as pa

    import sverify as sv
    from sverify.errors import PreconditionError

    fn = TWO_INPUTS.get(check.table, lambda t: t.select(*t.columns))

    def run(bad: bool) -> str:
        con = sv.connect("duckdb")
        tables = {}
        for name, rows in _rows(check, bad=bad).items():
            schema = ibis.schema(TABLES[name]).to_pyarrow()
            con.put(name, pa.Table.from_pylist(rows, schema=schema))
            tables[name] = con.table(name)
        try:
            node = sv.transform(requires={check.table: [cond]} if len(tables) > 1 else [cond])(fn)
            node(**tables) if len(tables) > 1 else node(tables[check.table])
        except PreconditionError:
            return "refused"
        except Exception as e:  # noqa: BLE001 - recorded
            return f"error: {_first_line(e)}"
        return "ran"

    good, bad = run(False), run(True)
    if good == "ran" and bad == "refused":
        return "checked"
    if good != "ran":
        return f"good rows: {good}"
    return f"bad rows: {bad}"


def forms(check: Check) -> dict[str, Cond]:
    found = {"sql": check.sql, "lambda": check.lam, "factory": check.fac, "table": check.cond}
    return {k: v for k, v in found.items() if v is not None}


def entry(check: Check) -> dict[str, Any]:
    """What sverify makes of one check."""
    import sverify as sv

    out: dict[str, Any] = {"source": check.source}
    if check.note:
        out["note"] = check.note
    if check.by:
        out["outcome"] = check.by
        return out
    fs = forms(check)
    if not fs:
        out["outcome"] = "cannot express"
        return _with_gaps(out, check)
    runs = {}
    for name, c in fs.items():
        # A check that lets some rows fail: its strict condition in `requires`
        # proves it in `ensures`; it is itself no precondition.
        e = c
        if check.passes:
            e = sv.threshold(
                c, passes=check.passes, none_failing=check.none_failing, empty=check.none_failing
            )
        r = {"ensures": _verdict(check.table, [], [e]), "requires": _verdict(check.table, [c], [e])}
        if check.passes:
            r["threshold in requires"] = _verdict(check.table, [e], [e])
        if check.weaker:
            r["weaker"] = _verdict(check.table, [c], [check.weaker])
        r["data"] = _on_data(check, c)
        runs[name] = r
    out["forms"] = runs
    each = {name: _form_outcome(r) for name, r in runs.items()}
    outcome = next(iter(set(each.values()))) if len(set(each.values())) == 1 else None
    if outcome is None:
        # The forms differ: the best one, and the others that fall short.
        best = min(each.values(), key=_RANK.index)
        short = sorted(f"{n} {o}" for n, o in each.items() if o != best)
        outcome = f"{best} ({', '.join(short)})"
    if outcome == "proved" and check.gaps:
        outcome = "partial"
    out["outcome"] = outcome
    return _with_gaps(out, check) if check.gaps else out


def _with_gaps(out: dict[str, Any], check: Check) -> dict[str, Any]:
    """`out` with the features `check` waits on, and the kind of each that is
    a check on the dataset as a whole, which sverify refuses."""
    out["gaps"] = list(check.gaps)
    kinds = [k.code for k in DATASET_KINDS.values() if k.name in check.gaps]
    if kinds:
        out["kinds"] = kinds
    return out


#: A form's outcome, best first.
_RANK = ("proved", "unproved", "refused", "translation fails", "wrong")


def _form_outcome(r: dict[str, str]) -> str:
    """`wrong` if the data run missed rows that break the check, `refused`
    if `verify` refused it, else the verdict of the check in `requires` and
    `ensures`, once the data run checked it."""
    if r["data"].startswith("bad rows"):
        return "wrong"
    if r["requires"].startswith("refused"):
        return "refused"
    if r["data"] != "checked":
        return "translation fails"
    return "proved" if r["requires"] == "proved" else "unproved"


# -- the ODCS contracts ---------------------------------------------------------

#: The feature each rule `odcs.read` leaves unread waits on, by
#: (file, object, column), read by hand from the rule.
ODCS_UNREAD: dict[tuple[str, str, str | None], dict[str, str]] = {
    ("sodacl.odcs.yaml", "orders", "order_total"): {
        "feature": STATISTIC,
        "note": "a 95th percentile between bounds, not a count",
    },
    ("sodacl.odcs.yaml", "orders", None): {
        "feature": ROW_COUNT_MIN,
        "note": "Soda: row_count > 10",
    },
    ("sodacl.odcs.yaml", "line_items", None): {
        "feature": ROW_COUNT_MIN,
        "note": "Soda: row_count > 10",
    },
    ("dbt_sync_orders.odcs.yaml", "orders", "order_total"): {
        "feature": "a maximum",
        "note": "MAX(order_total) < 50000 holds when every row has order_total < 50000",
    },
    ("dbt_sync_orders.odcs.yaml", "orders", None): {
        "feature": ROW_COUNT_MIN,
        "note": "COUNT(*) > 1000",
    },
    ("user_interactions.odcs.yaml", "user_interactions", "interaction_id"): {"feature": OTHER_TOOL},
    ("user_interactions.odcs.yaml", "user_interactions", "user_id"): {"feature": OTHER_TOOL},
    ("user_interactions.odcs.yaml", "user_interactions", "interaction_type"): {
        "feature": OTHER_TOOL,
        "note": "DQX is_in_list: a value set sverify states",
    },
    ("user_interactions.odcs.yaml", "user_interactions", "interaction_value"): {
        "feature": OTHER_TOOL,
        "note": "DQX is_in_range: a range sverify states",
    },
    ("great_expectations.odcs.yaml", "orders", None): {
        "feature": ROW_COUNT_MIN,
        "note": "GE: row count at least 10",
    },
    **{
        ("xml_orders.odcs.yaml", "order", f"line_item.items.{field}"): {
            "feature": NESTED,
            "note": "required on a field of an array's items (#3135)",
        }
        for field in ("sku", "price", "price.currency")
    },
    ("postgres.odcs.yaml", "my_table", "field_two"): {
        "feature": PERCENT,
        "note": "under 5% NULL, as a query that divides by COUNT(*): on an empty table "
        "PostgreSQL raises division by zero, so the rule fails where no row breaks it",
    },
}

#: Rules `odcs.read` neither reads nor lists as unread, found by reading the
#: contracts. `bug` names the issue to file where sverify should list them:
#: `strict=True` then accepts a contract whose rules it did not all read.
ODCS_NOT_LISTED: dict[str, dict[str, Any]] = {
    "dbt_sync_orders.odcs.yaml": {
        "rules": ["order_status: customProperties enum [pending, shipped, delivered]"],
        "design": "a custom property is the vendor's own",
    },
}


def odcs_entry(path: Path) -> dict[str, Any]:
    """What `odcs.read` gives for one contract, per schema object: the
    conditions, the unread rules with the feature each waits on, and the
    verdict of the conditions in `requires` and `ensures` of a projection."""
    import warnings

    import sverify as sv
    from sverify import odcs
    from sverify.conditions import Threshold, label

    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        try:
            contract = odcs.read(path)
        except ValueError as e:
            return {"refused": _first_line(e)}
    objects: dict[str, Any] = {}
    for table, conds in contract.tables.items():
        unread = [
            {
                "column": u.column,
                "reason": u.why,
                **({"kind": u.kind} if u.kind else {}),
                **ODCS_UNREAD.get((path.name, table, u.column), {}),
            }
            for u in contract.unread
            if u.table == table
        ]
        verdict = "no conditions"
        if conds:
            try:
                t = ibis.table(contract.schema(table), name=table)
                # A threshold is no precondition: its strict condition is.
                strict = [c.cond if isinstance(c, Threshold) else c for c in conds]
                report = sv.verify(
                    t.select(*t.columns), requires={table: strict}, ensures=conds, counterexamples=0
                )
                verdict = _said(report)
            except Exception as e:  # noqa: BLE001 - a refusal is part of the record
                verdict = f"refused: {_first_line(e)}"
        objects[table] = {
            "conditions": [label(c) for c in conds],
            "unread": unread,
            "kept": verdict,
        }
    out: dict[str, Any] = {"objects": objects}
    if path.name in ODCS_NOT_LISTED:
        out["not listed"] = ODCS_NOT_LISTED[path.name]
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                odcs.read(path, strict=True)
            out["strict read"] = "accepted"
        except ValueError:
            out["strict read"] = "refused"
    return out


# -- #3087: several callables of one label in one requires ----------------------


def _orders(con: Any, xs: list[int]) -> Any:
    import pyarrow as pa

    con.put("orders", pa.table({"x": pa.array(xs, pa.int64())}))
    return con.table("orders")


def _mixed() -> dict[str, list[Cond]]:
    """Each `requires` holds one false condition among true ones, on
    `x = [5, 7]`."""
    return {
        "lambdas": [lambda t: t.x.notnull(), lambda t: t.x >= 0, lambda t: t.x > 100],
        "closures of one factory": [at_least("x", 0), at_least("x", 1), at_least("x", 100)],
        "lambdas and closures": [lambda t: t.x.notnull(), at_least("x", 0), at_least("x", 100)],
        "named closures, a lambda and SQL": [
            lambda t: t.x.notnull(),
            named("x >= 0", at_least("x", 0)),
            named("x >= 100", at_least("x", 100)),
            "x <= 1000",
        ],
        "a closure named as a true condition": [named("x >= 0", at_least("x", 100))],
    }


def _attempt(f: Callable[[], Any]) -> str:
    from sverify.errors import PreconditionError

    try:
        f()
    except PreconditionError as e:
        return f"checked: {_first_line(e)}"
    except Exception as e:  # noqa: BLE001 - recorded
        return f"refused: {_first_line(e)}"
    return "ran"


def _delta(path: Path) -> Any:
    """A Delta table `orders` of `x = [5, 7]`, with the constraints
    `x IS NOT NULL` and `x >= 0`: the file statistics bound x to [5, 7]."""
    import pyarrow as pa
    from deltalake import DeltaTable, write_deltalake

    from sverify.io import DeltaSource

    DeltaTable.create(path, pa.schema([pa.field("x", pa.int64())]))
    DeltaTable(path).alter.add_constraint({"nn": "x IS NOT NULL", "pos": "x >= 0"})
    write_deltalake(path, pa.table({"x": pa.array([5, 7], pa.int64())}), mode="append")
    return DeltaSource(str(path))


def _passthru(conds: list[Cond]) -> Any:
    import sverify as sv

    return sv.transform(requires=conds, ensures=["x >= 0"])(lambda orders: orders.select("x"))


def _three_ways(conds: list[Cond], path: Path) -> dict[str, Any]:
    """`conds` in `requires` on `x = [5, 7]`: a transform on a bound table,
    `verify` then `report.run`, and a transform on a Delta table, with how
    each precondition of the Delta run was established."""
    import sverify as sv

    con = sv.connect("duckdb")
    orders = _orders(con, [5, 7])
    src = _delta(path)
    found: dict[str, str] = {}

    def run() -> Any:
        report = sv.verify(orders.select("x"), requires={"orders": conds}, ensures=["x >= 0"])
        return report.run(con)

    def refresh() -> None:
        node = _passthru(conds)(src)
        rep = node.refresh(engine="duckdb")
        found.update({p.condition: p.source for p in rep[node.name].preconditions})

    out: dict[str, Any] = {
        "bound table": _attempt(lambda: _passthru(conds)(orders)),
        "report.run": _attempt(run),
        "delta": _attempt(refresh),
    }
    if found:
        out["discharged"] = dict(sorted(found.items()))
    return out


def mixed() -> dict[str, Any]:
    """Each mixed `requires` of `_mixed`, then the true conditions alone,
    which the Delta table's metadata discharges so that the run goes on."""
    true = [named("x >= 0", at_least("x", 0)), named("x >= 1", at_least("x", 1)), "x <= 10"]
    with tempfile.TemporaryDirectory() as tmp:
        cases = {**_mixed(), "true conditions only": true}
        return {
            name: _three_ways(conds, Path(tmp) / str(i) / "orders")
            for i, (name, conds) in enumerate(cases.items())
        }


# -- the ledger -----------------------------------------------------------------


def quoted(check: Check) -> bool:
    return check.quote in (CORPUS / check.source).read_text(encoding="utf-8")


def checks() -> tuple[Check, ...]:
    """The checks, each quoted from its source."""
    found = _checks()
    missing = [c.id for c in found if not quoted(c)]
    if missing:
        raise ValueError(f"checks whose quote is not in their source: {missing}")
    return found


def odcs_files() -> list[Path]:
    return sorted((CORPUS / "datacontract-cli").glob("*.odcs.yaml"))


def summarize(results: dict[str, Any], odcs: dict[str, Any]) -> dict[str, Any]:
    """Outcomes in all and by source, the gaps ranked by feature, and the
    checks whose weaker `ensures` is not proved."""
    counts: collections.Counter[str] = collections.Counter()
    by_source: dict[str, collections.Counter[str]] = collections.defaultdict(collections.Counter)
    features: collections.Counter[str] = collections.Counter()
    weaker: list[str] = []
    for cid, r in results.items():
        counts[r["outcome"]] += 1
        by_source[cid.split("/")[0]][r["outcome"]] += 1
        features.update(r.get("gaps", []))
        if any(f.get("weaker", "proved") != "proved" for f in r.get("forms", {}).values()):
            weaker.append(cid)
    for r in odcs.values():
        for o in r.get("objects", {}).values():
            counts["odcs conditions"] += len(o["conditions"])
            counts["odcs unread"] += len(o["unread"])
            features.update(u["feature"] for u in o["unread"] if "feature" in u)
        counts["odcs not listed"] += len(r.get("not listed", {}).get("rules", []))
    return {
        "outcomes": dict(sorted(counts.items())),
        "by source": {s: dict(sorted(c.items())) for s, c in sorted(by_source.items())},
        "gaps by feature": dict(sorted(features.items(), key=lambda kv: (-kv[1], kv[0]))),
        "weaker ensures not proved": weaker,
    }


def ledger() -> dict[str, Any]:
    results = {c.id: entry(c) for c in checks()}
    odcs = {p.name: odcs_entry(p) for p in odcs_files()}
    return {
        "sources": {
            "soda": "https://github.com/sodadata/soda-core/tree/v3.5.6",
            "ge": "https://github.com/great-expectations/great_expectations/tree/1.25.0",
            "pandera": "https://github.com/unionai-oss/pandera/tree/v0.36.0",
            "odcs": "https://github.com/datacontract/datacontract-cli/tree/v1.2.12",
        },
        "summary": summarize(results, odcs),
        "checks": results,
        "odcs": odcs,
        "mixed requires (#3087)": mixed(),
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--write", action="store_true", help="rewrite the ledger")
    mode.add_argument("--check", action="store_true", help="exit 1 if the ledger is stale")
    args = ap.parse_args(argv)
    fresh = ledger()
    print(json.dumps(fresh["summary"], indent=1))
    if args.write or args.check:
        return write_or_check(LEDGER, fresh, check=args.check)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""Which conditions DuckDB copies over a join's key to the other table (DD-28, #5464, ruling
537): random joins, and in each plan (`EXPLAIN`) the expressions that the query does not have.
A raise would show less, since DuckDB evaluates a condition that can't raise first.

    python engines/duckdb/replay/join_conditions.py SEED COUNT

Three ways to write the condition:
- `plain`: every term as it stands;
- `guard`: sverify's (`_stay` in `sverify.sql.core._base`): the comparisons of columns and
  constants, the orders between the sides, and where no key is one of columns the first key,
  with no other term that reads one of its columns; the rest in a `CASE`;
- `column`: each key's expression computed as a column of its input, and the key over that."""

import json
import random
import re
import sys
from collections import Counter

import duckdb

LEFT, RIGHT = ("i", "j"), ("k", "v", "w", "x")
EXPRESSIONS = ("({0} + {0})", "({0} + 1)", "({0} - 1)", "({0} * 3)")
ORDERS, COMPARISONS = ("<", ">", ">="), ("=", "<>", "<", ">", ">=")
SHAPES = ("inner", "left", "exists", "filter above", "join below", "join above")
FORMS = ("plain", "guard", "column")
COLUMNS = "t.i, t.j, u.k, u.v, u.w, u.x"
ARITHMETIC = re.compile(r"\((\w) ([+*-]) (\w+)\)")

rng = random.Random(int(sys.argv[1]))
db = duckdb.connect()
db.execute("CREATE TABLE t AS SELECT range AS i, range AS j FROM range(3)")
db.execute("CREATE TABLE u AS SELECT range AS k, range AS v, range AS w, range AS x FROM range(4)")
db.execute("CREATE TABLE s AS SELECT range AS m FROM range(3)")


def column(name: str) -> str:
    return ("t." if name in LEFT else "u.") + name


def constant() -> str:
    return str(rng.choice((1, 2, 3, 7)))


def expression(side: tuple[str, ...]) -> str:
    return rng.choice(EXPRESSIONS).format(column(rng.choice(side)))


def term() -> tuple[str, str, str]:
    """A term: its kind, and its text, for a key with an expression in two halves."""
    p = rng.random()
    if p < 0.22:
        return "key", f"{column(rng.choice(LEFT))} = {column(rng.choice(RIGHT))}", ""
    if p < 0.45:
        near, far = rng.choice(((LEFT, RIGHT), (RIGHT, LEFT)))
        return "expression key", column(rng.choice(near)), expression(far)
    if p < 0.55:
        return "plain", f"{column(rng.choice(RIGHT))} {rng.choice(ORDERS)} {expression(LEFT)}", ""
    if p < 0.72:
        a, b = rng.sample(rng.choice((LEFT, RIGHT)), 2)
        return "plain", f"{column(a)} = {column(b)}", ""
    if p < 0.9:
        read = column(rng.choice(LEFT + RIGHT))
        return "plain", f"{read} {rng.choice(COMPARISONS)} {constant()}", ""
    side = rng.choice((LEFT, RIGHT))
    return "other", f"{expression(side)} {rng.choice(COMPARISONS)} {constant()}", ""


def write(terms: list[tuple[str, str, str]], form: str) -> tuple[dict[str, str], str]:
    """The two inputs and the condition of `terms` in one of `FORMS`."""
    first = None
    if all(kind != "key" for kind, _, _ in terms):
        first = next((n for n, (kind, _, _) in enumerate(terms) if kind == "expression key"), None)
    reads = set() if first is None else set(re.findall(r"[tu]\.\w", " ".join(terms[first][1:])))
    computed: dict[str, list[str]] = {"t": [], "u": []}
    out = []
    for n, (kind, a, b) in enumerate(terms):
        text = f"{a} = {b}" if kind == "expression key" else a
        stays = form == "plain" or kind in ("key", "plain") or n == first
        if form == "column" and kind == "expression key":
            side = b[1]
            name = f"e{len(computed[side])}"
            computed[side].append(f"{b.replace(side + '.', '')} AS {name}")
            text, stays = f"{a} = {side}.{name}", True
        if form == "guard" and n != first and reads & set(re.findall(r"[tu]\.\w", text)):
            stays = False
        out.append(text if stays else f"CASE WHEN {text} THEN TRUE ELSE FALSE END")
    inputs = {}
    for name, columns in computed.items():
        inputs[name] = f"(SELECT *, {', '.join(columns)} FROM {name}) {name}" if columns else name
    return inputs, " AND ".join(out)


def query(shape: str, inputs: dict[str, str], on: str, above: list[str], key: str) -> str:
    t, u = inputs["t"], inputs["u"]
    joined = f"(SELECT {COLUMNS} FROM {t} JOIN {u} ON {on}) q"
    if shape == "exists":
        return f"SELECT i FROM {t} WHERE EXISTS (SELECT 1 FROM {u} WHERE {on})"
    if shape == "filter above":
        return f"SELECT q.i FROM {joined} WHERE " + " AND ".join(f"({f}) IS TRUE" for f in above)
    if shape == "join above":
        return f"SELECT q.i FROM {joined} JOIN s ON q.{key} = s.m WHERE {above[0]}"
    if shape == "join below":
        below = f"(SELECT t.i, t.j FROM t JOIN s ON t.{key} = s.m) t"
        t = below if t == "t" else t.replace("FROM t)", f"FROM {below})")
    return f"SELECT t.i FROM {t} {'LEFT ' if shape == 'left' else ''}JOIN {u} ON {on}"


def expressions(sql: str) -> set[tuple[str, ...]]:
    """The arithmetic in the conditions of DuckDB's plan of `sql`."""
    found: set[tuple[str, ...]] = set()
    todo = json.loads(db.execute(f"EXPLAIN (FORMAT JSON) {sql}").fetchall()[0][1])
    while todo:
        node = todo.pop()
        todo += node.get("children", [])
        for name, text in node.get("extra_info", {}).items():
            if name in ("Filters", "Expression", "Conditions"):
                found |= set(ARITHMETIC.findall(str(text)))
    return found


copies: Counter[tuple[str, str]] = Counter()
examples: dict[str, str] = {}
for _ in range(int(sys.argv[2])):
    terms, shape = [term() for _ in range(rng.randint(1, 4))], rng.choice(SHAPES)
    a, b = rng.sample(RIGHT, 2)
    above = [f"q.{a} = q.{b}", f"q.{rng.choice(RIGHT)} {rng.choice(COMPARISONS)} {constant()}"]
    above += [f"q.i = {constant()}", "q.i = q.j"]
    above, key = rng.sample(above, rng.randint(1, 2)), rng.choice(LEFT)
    for form in FORMS:
        sql = query(shape, *write(terms, form), above, key)
        own = set(ARITHMETIC.findall(re.sub(r"\b[tu]\.", "", sql)))
        if new := {e for e in expressions(sql) - own if e[0] in (*LEFT, *RIGHT, "m")}:
            copies[form, shape] += 1
            if form not in examples or len(sql) < len(examples[form]):
                examples[form] = f"{sql}\n    -- {sorted(new)}"
print(f"DuckDB {duckdb.__version__}, seed {sys.argv[1]}, {sys.argv[2]} queries: plans with a copy")
for form in FORMS:
    counts = {s: copies[form, s] for s in SHAPES if copies[form, s]}
    print(f"{form}: {sum(counts.values())} {counts}\n    {examples.get(form, '')}")

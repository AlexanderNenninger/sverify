import itertools
import math
import platform
import random
from fractions import Fraction as F

import duckdb

FUSE = False


def ma(a, b, c):
    return float(F(a) * F(b) + F(c)) if FUSE else c + a * b


def corr(ps):  # ps: pairs (first, second); the update reads the new mean of the second
    n = mx = my = c = 0.0
    vs = [[0.0, 0.0, 0], [0.0, 0.0, 0]]
    for a, b in ps:
        n += 1
        dx = a - mx
        mx += dx / n
        dy = b - my
        my += dy / n
        c = ma(dx, b - my, c)
        for v, z in zip(vs, (a, b), strict=False):
            v[2] += 1
            d = z - v[0]
            v[0] += d / v[2]
            v[1] = ma(d, z - v[0], v[1])
    return (c / n) / (math.sqrt(vs[0][1] / n) * math.sqrt(vs[1][1] / n))


con = duckdb.connect()
con.execute("SET threads=1")


def q(rows):
    con.execute("CREATE OR REPLACE TABLE t(x DOUBLE, y DOUBLE)")
    con.executemany("INSERT INTO t VALUES (?, ?)", rows)
    return con.execute("SELECT corr(x, y), corr(y, x) FROM t").fetchone()


print(duckdb.__version__, platform.platform())
base = [(1e16, 1.0), (1e16 + 2, 2.0), (1e16 + 4, 4.0)]
for p in itertools.permutations(base):
    xy, yx = q(p)
    print(
        [int(a - 1e16) for a, _ in p],
        xy,
        yx,
        "| second side's mean read last: corr(x,y) from (y,x):",
        corr([(b, a) for a, b in p]) == xy,
        "corr(y,x) from (x,y):",
        corr(p) == yx,
        "| other way:",
        corr(p) == xy,
    )
r = random.Random(5)
data = []
for _ in range(300):
    k = r.randint(3, 40)
    o = 10.0 ** r.randint(0, 14)
    data.append([(o + r.uniform(-5, 5), r.uniform(-3, 9) * o**0.5) for _ in range(k)])


def var(zs):
    n = m = v = 0.0
    for z in zs:
        n += 1
        d = z - m
        m += d / n
        v = ma(d, z - m, v)
    return v / n


def cov(ps):
    n = mx = my = c = 0.0
    for a, b in ps:
        n += 1
        dx = a - mx
        mx += dx / n
        dy = b - my
        my += dy / n
        c = ma(dx, b - my, c)
    return c / n


res = []
for d in data:
    con.execute("CREATE OR REPLACE TABLE t(x DOUBLE, y DOUBLE)")
    con.executemany("INSERT INTO t VALUES (?, ?)", d)
    res.append(
        con.execute(
            "SELECT var_pop(x), var_pop(y), stddev_pop(x), covar_pop(x, y), covar_pop(y, x), "
            "corr(x, y), corr(y, x) FROM t"
        ).fetchone()
    )
for FUSE in (False, True):
    n = "fused" if FUSE else "separate"
    sw = [[(y, x) for x, y in d] for d in data]
    print(
        n,
        "var_pop",
        sum(
            var([x for x, _ in d]) == r[0] and var([y for _, y in d]) == r[1]
            for d, r in zip(data, res, strict=False)
        ),
        "| covar_pop(x,y) from (x,y)",
        sum(cov(d) == r[3] for d, r in zip(data, res, strict=False)),
        "from (y,x)",
        sum(cov(e) == r[3] for e, r in zip(sw, res, strict=False)),
    )
print("sqrt", sum(math.sqrt(r[0]) == r[2] for r in res))


def rel(a, b):
    return abs(a - b) / abs(b)


for nm, f in {
    "cov/(sx*sy)": lambda c, a, b: c / (math.sqrt(a) * math.sqrt(b)),
    "cov/sqrt(vx*vy)": lambda c, a, b: c / math.sqrt(a * b),
    "cov/sx/sy": lambda c, a, b: c / math.sqrt(a) / math.sqrt(b),
}.items():
    print(
        nm,
        "from DuckDB's own covar_pop(x,y):",
        sum(f(r[3], r[0], r[1]) == r[5] for r in res),
        " covar_pop(y,x):",
        sum(f(r[4], r[0], r[1]) == r[5] for r in res),
        " swapped sides:",
        sum(f(r[3], r[1], r[0]) == r[5] for r in res),
        sum(f(r[4], r[1], r[0]) == r[5] for r in res),
    )

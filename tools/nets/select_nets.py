"""Searches the selection networks of the rank filters and writes core/ops/rank_nets.blood.

    python3 tools/nets/select_nets.py [workers]

A network of minimums and maximums picks rank `r` of every input if it does so for all inputs of zeros and ones.
So the search state is the set of such inputs still possible, each with its right answer. A wire that is never
above the answer, or never below it, can be dropped; the search ends when one wire is left. A beam keeps the
cheapest states of each depth. Ties are broken by a seeded generator, so a run always gives the same file.
"""
import itertools
import random
import sys
from multiprocessing import Pool

import emit

# Compare-exchange pairs that sort one row of five.
SORT5 = ((0, 3), (1, 4), (0, 2), (1, 3), (0, 1), (2, 4), (1, 2), (3, 4), (2, 3))
RANKS = [(3, r) for r in range(1, 5)] + [(5, r) for r in range(1, 13)]
BEAM = {3: 400, 5: 300}

HEAD = '''/// Selection networks for 3x3 and 5x5 windows whose columns are already sorted. Made by
/// `tools/nets/select_nets.py`, which checks them on every input of zeros and ones; that is enough for a network
/// of minimums and maximums.
///
/// `v[i * size + j]` is the `i`-th value of sorted column `j`. Ranks past the middle have no network:
/// `Down` turns the order around and finds them from the other end.
namespace turboimg.ops

@inline(always)
priv fn lo<T: std.Copy + Lanes>(a: T, b: T) -> T { Lanes.lower(a, b) }

@inline(always)
priv fn hi<T: std.Copy + Lanes>(a: T, b: T) -> T { Lanes.upper(a, b) }
'''


def column_inputs(size):
    """Every input of zeros and ones whose columns are sorted, as the number of ones per column."""
    return itertools.product(range(size + 1), repeat=size)


def start_inputs(size):
    """The inputs the search starts from, as bit masks. For 5x5 the rows are sorted first, which leaves few."""
    if size == 3:
        return {sum(1 << (i * size + j) for j, k in enumerate(c) for i in range(size - k, size)) for c in column_inputs(size)}
    rows = itertools.combinations_with_replacement(range(size + 1), size)
    return {sum(1 << (i * size + j) for i, k in enumerate(c) for j in range(size - k, size)) for c in rows}


def drop_settled(wires, states):
    """Drops wires that can't be the answer, or needn't be."""
    while len(wires) > 1:
        for w in wires:
            bit = 1 << w
            if all(t or not m & bit for m, t in states) or all(not t or m & bit for m, t in states):
                rest = frozenset((m & ~bit, t) for m, t in states)
                if len({m for m, _ in rest}) == len(rest):
                    wires, states = wires - {w}, rest
                    break
        else:
            break
    return wires, states


def exchange(states, a, b):
    """Puts the lower of wires a and b on a and the higher on b."""
    x, y = 1 << a, 1 << b
    return frozenset((m ^ x ^ y if m & x and not m & y else m, t) for m, t in states)


def search(size, rank):
    """The cheapest exchanges found and the wire that ends up with the answer."""
    n, rng = size * size, random.Random(size * 100 + rank)
    states = frozenset((m, m.bit_count() >= n - rank) for m in start_inputs(size))
    beam, best = [(0, *drop_settled(frozenset(range(n)), states), ())], None
    while beam:
        found = {}
        for cost, wires, states, path in beam:
            if len(wires) == 1:
                if best is None or cost < best[0]:
                    best = cost, next(iter(wires)), path
                continue
            for a, b in itertools.combinations(sorted(wires), 2):
                after = exchange(states, a, b)
                if after == states:
                    continue
                left, after = drop_settled(wires, after)
                # An output nobody reads costs nothing.
                total = cost + max(1, (a in left) + (b in left))
                if (left, after) not in found or found[left, after][0] > total:
                    found[left, after] = total, left, after, (*path, (a, b))
        beam = [s for s in found.values() if best is None or s[0] < best[0]]
        beam = sorted(beam, key=lambda s: (s[0] + len(s[1]) * 2 + len(s[2]) * 0.05, rng.random()))[:BEAM[size]]
    return best[2], best[1]


def network(job):
    """The live operations `(result, op, a, b)`, in order; values below size² are the inputs."""
    size, rank = job
    path, out = search(size, rank)
    n = size * size
    rows = [(i * size + a, i * size + b) for i in range(size) for a, b in SORT5] if size == 5 else []
    now, ops = list(range(n)), []
    for a, b in [*rows, *path]:
        new = n + len(ops)
        ops += [(new, "lo", now[a], now[b]), (new + 1, "hi", now[a], now[b])]
        now[a], now[b] = new, new + 1
    live, kept = {now[out]}, []
    for op in reversed(ops):
        if op[0] in live:
            kept.append(op)
            live |= {op[2], op[3]}
    kept.reverse()
    for c in column_inputs(size):
        v = {i * size + j: i >= size - k for j, k in enumerate(c) for i in range(size)}
        for r, op, a, b in kept:
            v[r] = v[a] and v[b] if op == "lo" else v[a] or v[b]
        assert v[now[out]] == (sum(c) >= n - rank), (size, rank, c)
    print(f"{size}x{size} rank {rank}: {len(kept)} operations", flush=True)
    return kept


def code(size, rank, ops):
    name = {i: f"v[{i}]" for i in range(size * size)}
    lines = []
    for k, (r, op, a, b) in enumerate(ops):
        name[r] = f"n{k}"
        lines.append((f"let n{k} = ", f"{op}({name[a]}, {name[b]})"))
    return emit.function(f"net{size}_{rank}", size * size, "T", [a + b for a, b in lines[:-1]], lines[-1][1])


def choice(size):
    ranks = [r for s, r in RANKS if s == size]
    arms = "\n".join(
        f"        {r if r != ranks[-1] else '_'} => row_of<T>(c, step, {size}, mut out, "
        f"{{ at => net{size}_{r}<T>(window{size}<T>(c, at, step)) }})" for r in ranks)
    return f'''/// Rank `rank` of the {size}x{size} windows over sorted columns `c`, one per pixel of `out`; pixels are `step`
/// bytes apart.
@inline(always)
priv fn select_row{size}<T: std.Copy + Lanes>(c: Rows, step: u64, rank: u64, mut out: [u8]) {{
    match rank {{
{arms}
    }}
}}
'''


if __name__ == "__main__":
    with Pool(int(sys.argv[1]) if len(sys.argv) > 1 else 2) as pool:
        nets = pool.map(network, RANKS, chunksize=1)
    emit.write("rank_nets.blood", [HEAD, *(code(*job, ops) for job, ops in zip(RANKS, nets)), choice(3), choice(5)])

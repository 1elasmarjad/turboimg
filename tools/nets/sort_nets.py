"""Makes the sorting networks of the mode filter and writes core/ops/mode_nets.blood.

    python3 tools/nets/sort_nets.py

The columns arrive sorted, so Batcher's odd-even merges join them two lists at a time. Exchanges that never
swap anything, on any input of zeros and ones, are left out.
"""
import itertools

import emit

HEAD = '''/// Sorting networks for 3x3 and 5x5 windows whose columns are already sorted, made by merging the columns.
/// Made by `tools/nets/sort_nets.py`, which checks them on every input of zeros and ones. `v[i * size + j]` is the
/// `i`-th value of column `j`.
namespace turboimg.ops
'''


def odd_even(start, count, r):
    """Batcher's exchanges for merging the two sorted halves of `count` values."""
    if r * 2 >= count:
        return [(start, start + r)]
    return [*odd_even(start, count, r * 2), *odd_even(start + r, count, r * 2),
            *((i, i + r) for i in range(start + r, start + count - r, r * 2))]


def merge(a, b):
    """Exchanges merging the wires `a` and `b`, and the wires in their new order."""
    n = 1
    while n < max(len(a), len(b)):
        n *= 2
    # Pretend there are lowest values before `a` and highest ones after `b`: these never move.
    at = [None] * (n - len(a)) + a + b + [None] * (n - len(b))
    pairs = [(at[i], at[j]) for i, j in odd_even(0, 2 * n, 1)]
    return [p for p in pairs if None not in p], a + b


def network(size):
    lists, pairs = [[i * size + j for i in range(size)] for j in range(size)], []
    while len(lists) > 1:
        a, b, *rest = lists
        more, order = merge(a, b)
        pairs += more
        lists = [*rest, order]
    states = {sum(1 << (i * size + j) for j, k in enumerate(c) for i in range(size - k, size))
              for c in itertools.product(range(size + 1), repeat=size)}
    kept = []
    for a, b in pairs:
        x, y = 1 << a, 1 << b
        if any(m & x and not m & y for m in states):
            kept.append((a, b))
            states = {m ^ x ^ y if m & x and not m & y else m for m in states}
    for m in states:
        bits = [m >> w & 1 for w in lists[0]]
        assert bits == sorted(bits), (size, bits)
    print(f"{size}x{size}: {len(kept)} exchanges")
    return kept, lists[0]


def code(size):
    pairs, order = network(size)
    n = size * size
    name, lines = [f"v[{i}]" for i in range(n)], []
    for k, (a, b) in enumerate(pairs):
        lines += [f"let n{2 * k} = lo({name[a]}, {name[b]})", f"let n{2 * k + 1} = hi({name[a]}, {name[b]})"]
        name[a], name[b] = f"n{2 * k}", f"n{2 * k + 1}"
    out = [name[w] for w in order]
    result = f"[{', '.join(out)}]"
    if len(result) > 110:
        rows = "".join(f"        {', '.join(out[i:i + 13])},\n" for i in range(0, n, 13))
        result = f"[\n{rows}    ]"
    return emit.function(f"sorted{size}", n, f"[T; {n}]", lines, result)


if __name__ == "__main__":
    emit.write("mode_nets.blood", [HEAD, code(3), code(5)])

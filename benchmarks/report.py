"""Tables from the JSON that bench.py writes.

    python benchmarks/report.py benchmarks/results/pillow.json            by domain, then the slowest cases
    python benchmarks/report.py before.json after.json                    what changed
    python benchmarks/report.py benchmarks/results/pillow.json --readme   rewrites the table in README.md
"""
import collections
import json
import math
import os
import re
import sys

README = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "README.md")


def geomean(rows):
    return math.exp(sum(math.log(r["speedup"]) for r in rows) / len(rows))


def by_domain(rows):
    out = collections.defaultdict(list)
    for r in rows:
        out[r["case"].split("/")[0]].append(r)
    return out


def table(data):
    lines = ["| Area | Cases | Geometric mean | Lowest | Highest |", "|---|---:|---:|---:|---:|"]
    for name, rows in sorted(by_domain(data["rows"]).items(), key=lambda kv: -geomean(kv[1])):
        s = [r["speedup"] for r in rows]
        lines.append(f"| {name} | {len(rows)} | **{geomean(rows):.1f}x** | {min(s):.1f}x | {max(s):.0f}x |")
    rows = data["rows"]
    lines.append(f"| all | {len(rows)} | **{geomean(rows):.1f}x** | | |")
    return "\n".join(lines)


def main():
    files = [a for a in sys.argv[1:] if not a.startswith("-")]
    data = [json.load(open(f)) for f in files]
    if "--readme" in sys.argv:
        text = open(README, encoding="utf-8").read()
        new = re.sub(r"(<!-- pillow table -->\n).*?(<!-- end -->)", lambda m: m[1] + table(data[0]) + "\n" + m[2], text, flags=re.S)
        open(README, "w", encoding="utf-8", newline="\n").write(new)
        return
    if len(data) == 2:
        old = {r["case"]: r for r in data[0]["rows"]}
        both = [(r, old[r["case"]]) for r in data[1]["rows"] if r["case"] in old]
        for r, was in sorted(both, key=lambda p: p[0]["speedup"] / p[1]["speedup"]):
            print(f"{r['case']:46} {was['speedup']:8.1f}x -> {r['speedup']:8.1f}x")
        print(f"{len(both)} cases in both: {geomean([w for _, w in both]):.2f}x -> {geomean([r for r, _ in both]):.2f}x")
        return
    print(table(data[0]))
    rows = sorted(data[0]["rows"], key=lambda r: r["speedup"])
    print(f"\n{sum(r['speedup'] >= 100 for r in rows)} cases at 100x or more, {sum(r['speedup'] < 1 for r in rows)} slower than Pillow\n")
    for r in rows[:60]:
        print(f"{r['case']:46} {r['pillow_ms']:9.4f} {r['turboimg_ms']:9.4f} {r['speedup']:7.2f}x")


if __name__ == "__main__":
    main()

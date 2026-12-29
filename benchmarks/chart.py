"""Draws the pictures in assets/ from the results in benchmarks/results, so they can't drift from the numbers.

    python benchmarks/chart.py                  assets/speed.svg, the chart in README.md
    python benchmarks/chart.py --card out.svg   the 1280x640 picture for link previews; any browser turns it into
                                                assets/social-preview.png
"""
import json
import math
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RESULTS = ROOT / "benchmarks/results"
FONT = "ui-sans-serif, system-ui, -apple-system, 'Segoe UI', sans-serif"
WORDS = {"jpg": "JPEG", "png": "PNG", "webp": "WebP", "half": "half size", "thumb": "thumbnail", "turn": "rotate"}


def geomean(values):
    return math.exp(sum(map(math.log, values)) / len(values))


def jobs():
    rows = json.loads((RESULTS / "vips.json").read_text("utf-8"))["rows"]
    out = [(" → ".join(WORDS.get(w, w) for w in r["job"].split(" > ")), r["pillow_ms"] / r["turboimg_ms"]) for r in rows]
    return sorted(out, key=lambda r: -r[1])


def bars(rows, x, y, label, width, step, thick, size):
    """One bar per job on a shared zero line, with its value at the tip."""
    top, base, out = rows[0][1], x + label, []
    for i, (name, speed) in enumerate(rows):
        mid, w = y + i * step + step / 2, max(speed / top * width, 5)
        t = mid - thick / 2
        out.append(f'<text class="ink" x="{base - 12}" y="{mid}" dy=".35em" text-anchor="end" font-size="{size}">{name}</text>')
        out.append(f'<path class="bar" d="M{base} {t}h{w - 4:.1f}a4 4 0 0 1 4 4v{thick - 8}a4 4 0 0 1-4 4h-{w - 4:.1f}z"/>')
        out.append(f'<text class="ink" x="{base + w + 8:.1f}" y="{mid}" dy=".35em" font-size="{size}" font-weight="600">{speed:.1f}x</text>')
    out.append(f'<path class="axis" d="M{base} {y}v{len(rows) * step}"/>')
    return "\n".join(out)


def chart():
    rows = jobs()
    height = 76 + len(rows) * 30 + 12
    title = "How many times faster than Pillow turboimg runs whole jobs"
    return f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 860 {height}" font-family="{FONT}" role="img" aria-label="{title}: {', '.join(f'{n} {s:.1f}x' for n, s in rows)}">
<style>.bg{{fill:#fff}}.ink{{fill:#191919}}.dim{{fill:#666}}.bar{{fill:#dc2626}}.axis{{stroke:#c9c9c9}}
@media (prefers-color-scheme:dark){{.bg{{fill:#191919}}.ink{{fill:#efefef}}.dim{{fill:#9c9c9c}}.bar{{fill:#ef4444}}.axis{{stroke:#4a4a4a}}}}</style>
<rect class="bg" width="860" height="{height}" rx="8"/>
<text class="ink" x="12" y="28" font-size="18" font-weight="600">Times faster than Pillow 13</text>
<text class="dim" x="12" y="50" font-size="13">Whole jobs on a 1920×1080 picture, from file bytes to file bytes or pixels. Core i7-13700K, WSL 2.</text>
{bars(rows, 12, 70, 200, 570, 30, 18, 14)}
</svg>
"""


def card():
    cases = json.loads((RESULTS / "pillow.json").read_text("utf-8"))["rows"]
    sharp = [float(v) for v in re.findall(r"([\d.]+)x\s+\d+\s+\d+", (RESULTS / "sharp.txt").read_text("utf-8"))]
    pillow = geomean([r["speedup"] for r in cases])
    return f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1280 640" width="1280" height="640" font-family="{FONT}">
<style>.ink{{fill:#191919}}.dim{{fill:#666}}.bar{{fill:#dc2626}}.axis{{stroke:#c9c9c9}}</style>
<rect width="1280" height="640" fill="#fff"/>
<text class="ink" x="64" y="118" font-size="64" font-weight="700">turboimg</text>
<text class="dim" x="64" y="166" font-size="26">Fast images for Python and Node.js</text>
<text class="ink" x="64" y="300" font-size="72" font-weight="700">{pillow:.1f}x</text>
<text class="dim" x="64" y="338" font-size="22">faster than Pillow, average of {len(cases)} tests</text>
<text class="ink" x="64" y="444" font-size="72" font-weight="700">{geomean(sharp):.1f}x</text>
<text class="dim" x="64" y="482" font-size="22">faster than sharp, average of {len(sharp)} jobs</text>
<text class="dim" x="64" y="586" font-size="17">Geometric means. 1920×1080 pictures for Pillow, sharp one job at a time. Core i7-13700K, WSL 2.</text>
<text class="ink" x="600" y="104" font-size="24" font-weight="600">Times faster than Pillow</text>
{bars(jobs(), 600, 126, 236, 310, 38, 22, 20)}
</svg>
"""


if __name__ == "__main__":
    if "--card" in sys.argv:
        Path(sys.argv[-1]).write_text(card(), "utf-8", newline="\n")
    else:
        (ROOT / "assets/speed.svg").write_text(chart(), "utf-8", newline="\n")

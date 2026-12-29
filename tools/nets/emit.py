"""Writes networks of minimums and maximums as Blood code."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
WIDTH = 112


def pack(statements):
    """Joins statements into lines that fit the page."""
    lines, line = [], ""
    for s in statements:
        if line and len(line) + len(s) > WIDTH:
            lines.append(line)
            line = ""
        line = f"{line}; {s}" if line else s
    return [*lines, line] if line else lines


def function(name, n, returns, statements, result):
    body = "\n".join(f"    {line}" for line in [*pack(statements), result])
    return f"@inline(always)\npriv fn {name}<T: std.Copy + Lanes>(v: [T; {n}]) -> {returns} {{\n{body}\n}}\n"


def write(name, parts):
    (ROOT / "core/ops" / name).write_text("\n".join(parts), encoding="utf-8", newline="\n")

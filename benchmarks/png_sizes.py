"""How large the PNG files of `cases/png.py` come out, ours beside Pillow's at the same level.

    tools/dev.sh py benchmarks/png_sizes.py [1920x1080]
"""
import io
import sys

import bench

from cases.png import LEVELS, SOURCES, picture  # noqa: E402


def main():
    size = tuple(map(int, (sys.argv[1:] or ["1920x1080"])[0].split("x")))
    real, ours = bench.modules("PIL"), bench.modules("turboimg")
    print(f"{'picture':20} {'level':>5} {'Pillow bytes':>13} {'turbo bytes':>13} {'ratio':>7}")
    for kind in SOURCES:
        for mode in ("RGB", "RGBA", "L", "P"):
            images = [picture(kind, mode)(P, size) for P in (real, ours)]
            for level in LEVELS:
                a, b = (written(im, level) for im in images)
                print(f"{kind + ' ' + mode:20} {level:5} {a:13} {b:13} {b / a:7.3f}", flush=True)


def written(im, level: int) -> int:
    out = io.BytesIO()
    im.save(out, "PNG", compress_level=level)
    return len(out.getvalue())


if __name__ == "__main__":
    main()

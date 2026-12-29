"""ImageMath: every operator over awkward values, conversions, and whole expressions."""
import ctypes
import itertools
import math
import random
import sys

import numpy as np
import PIL._imagingmath as RealMath
import PIL.Image as RealImage
import PIL.ImageMath
import pytest
import turboimg._imagingmath as OurMath
import turboimg.Image as OurImage
import turboimg.ImageMath
from parity import both, same, words
from test_chops import outcome

INTS = [0, 1, -1, 2, -2, 3, -3, 7, 10, 31, 32, 33, 34, 35, 46340, 46341, 65535, 65536, -65536, 1290, 1291, 2**24 + 1, 2**30,
        2**31 - 1, 2**31 - 2, -(2**31) + 1, -(2**31), 123456789, -987654321]
FLOATS = [0.0, -0.0, 1.0, -1.0, 0.5, -0.5, 2.0, -2.0, 3.0, -3.0, 1e-45, -1e-45, 1.1754942e-38, 1.1754944e-38, 3.4028235e38,
          -3.4028235e38, math.inf, -math.inf, math.nan, 254.99998, 255.0, 256.5, 1.0000001, 0.99999994, 127.0, 128.0, -149.0,
          -150.0, 2147483648.0, 2147483520.0, -2147483648.0, -2147483904.0, 16777217.0, 33.0, 0.1, 7.3, -7.3, 1e10, 1e-10]
BINARY = ["add", "sub", "diff", "mul", "div", "mod", "min", "max", "pow", "eq", "ne", "lt", "le", "gt", "ge"]
BITS = ["and", "or", "xor", "lshift", "rshift"]


def images(mode, data, width):
    raw = np.asarray(data, "<i4" if mode == "I" else "<f4")
    size = (width, len(raw) // width)
    return RealImage.frombytes(mode, size, raw.tobytes()), OurImage.frombytes(mode, size, raw.tobytes())


def run(op, mode, a, b, width=1000, out="same"):
    """`op` through both C-level entry points; returns two uint32 arrays."""
    out = mode if out == "same" else out
    xs = [images(mode, v, width) for v in ((a, b) if b is not None else (a,))]
    size = xs[0][0].size
    r, t = RealImage.new(out, size), OurImage.new(out, size)
    f = "binop" if b is not None else "unop"
    getattr(RealMath, f)(getattr(RealMath, f"{op}_{mode}"), r.getim(), *(x.getim() for x, _ in xs))
    getattr(OurMath, f)(getattr(OurMath, f"{op}_{mode}"), t.im, *(x.im for _, x in xs))
    return np.frombuffer(r.tobytes(), "<u4"), np.frombuffer(t.tobytes(), "<u4")


def check(op, mode, a, b=None, **k):
    x, y = run(op, mode, a, b, **k)
    if mode == "F" and op not in ("abs", "neg"):
        # Which NaN an operation on two NaNs returns depends on how gcc ordered the operands.
        f, g = x.view("<f4"), y.view("<f4")
        bad = ~((x == y) | (np.isnan(f) & np.isnan(g)))
        if sys.platform == "win32" and op == "pow":  # Windows' own pow rounds the last bit differently
            bad &= np.abs(x.astype("i8") - y.astype("i8")) > 1
    else:
        bad = x != y
    if bad.any():
        i = int(np.flatnonzero(bad)[0])
        show = "<i4" if mode == "I" else "<f4"
        raise AssertionError(f"{op}_{mode}: {int(bad.sum())} differ; {a[i]!r}, {b[i] if b is not None else ''!r}: "
                             f"Pillow {x.view(show)[i]!r} ours {y.view(show)[i]!r}")


def grid(values, dtype):
    v = np.array(values, dtype)
    a, b = np.repeat(v, len(v)), np.tile(v, len(v))
    return a, b


def random_ints(n, seed):
    rng = np.random.default_rng(seed)
    shift = rng.integers(0, 32, n)
    return (rng.integers(-(2**31), 2**31, n) >> shift).astype("i4")


def random_floats(n, seed):
    """Every bit pattern, half of them pulled to everyday magnitudes."""
    rng = np.random.default_rng(seed)
    any_bits = rng.integers(0, 2**32, n, "u4").view("f4")
    return np.where(rng.random(n) < 0.5, any_bits, (rng.normal(0, 1, n) * 10.0 ** rng.integers(-3, 5, n)).astype("f4"))


@pytest.mark.parametrize("op", BINARY + BITS)
def test_int_operators(op):
    a, b = grid(INTS, "i8")
    if op in ("div", "mod"):  # Pillow dies of SIGFPE there; ours wraps
        keep = ~((a == -(2**31)) & (b == -1))
        a, b = a[keep], b[keep]
    check(op, "I", a.astype("i4"), b.astype("i4"), width=1)
    a, b = random_ints(1_000_000, 1), random_ints(1_000_000, 2)
    keep = ~((a == -(2**31)) & (b == -1))
    n = keep.sum() // 1000 * 1000
    check(op, "I", a[keep][:n], b[keep][:n])


def test_int_overflow_in_division_is_harmless():
    im = OurImage.new("I", (9, 1), -(2**31))
    minus = OurImage.new("I", (9, 1), -1)
    assert turboimg.ImageMath.lambda_eval(lambda v: v["a"] / v["b"], a=im, b=minus).getpixel((8, 0)) == -(2**31)
    assert turboimg.ImageMath.lambda_eval(lambda v: v["a"] % v["b"], a=im, b=minus).getpixel((8, 0)) == 0


def test_small_powers():
    a, b = grid(range(-130, 131), "i4")
    check("pow", "I", a, b, width=1)


@pytest.mark.parametrize("op", BINARY)
def test_float_operators(op):
    a, b = grid(FLOATS, "f4")
    check(op, "F", a, b, width=1)
    for seed in range(3):
        check(op, "F", random_floats(1_000_000, seed), random_floats(1_000_000, seed + 50))


def test_float_power_of_ordinary_pixels():
    rng = np.random.default_rng(5)
    a = rng.uniform(0, 300, 4_000_000).astype("f4")
    check("pow", "F", a, rng.uniform(-8, 8, a.size).astype("f4"))
    for y in (0.5, 2.0, 1 / 2.2, 2.2, 3.0, -1.0, 0.45454545):
        check("pow", "F", a, np.full(a.size, y, "f4"))


def test_float_remainder_of_ordinary_pixels():
    rng = np.random.default_rng(6)
    a = rng.uniform(-70000, 70000, 2_000_000).astype("f4")
    check("mod", "F", a, rng.uniform(-300, 300, a.size).astype("f4"))
    check("mod", "F", np.round(a), np.round(rng.uniform(-9, 9, a.size)).astype("f4"))


@pytest.mark.parametrize("op", ["abs", "neg", "invert"])
def test_unary(op):
    check(op, "I", np.array(INTS, "i4"), width=1)
    check(op, "I", random_ints(100_000, 3))
    if op != "invert":
        check(op, "F", np.array(FLOATS, "f4"), width=1)
        check(op, "F", random_floats(100_000, 3))


def test_float_truth_in_an_int_image():
    a, b = grid(FLOATS, "f4")
    x, y = run("eq", "F", a, b, width=1, out="I")
    assert (x == y).all() and set(x) == {0, 0x3F800000}


@pytest.mark.parametrize("size", [(1, 1), (3, 1), (7, 5), (8, 64), (512, 1), (513, 1), (511, 3), (700, 900)])
def test_sizes(size):
    for mode in ("L", "1", "I", "F"):
        (ra, a), (rb, b) = both(mode, size, 1), both("L", size, 2)
        f = lambda v: v["a"] * 3 - v["b"] / 2 + v["a"]
        same(PIL.ImageMath.lambda_eval(f, a=ra, b=rb), turboimg.ImageMath.lambda_eval(f, a=a, b=b), f"{mode} {size}")


CONVERSIONS = [
    lambda v: v["float"](v["a"]), lambda v: v["int"](v["a"]), lambda v: v["convert"](v["a"], "L"),
    lambda v: v["convert"](v["a"] + 0, "L"), lambda v: v["convert"](v["float"](v["a"]) * 1, "L"),
    lambda v: v["int"](v["float"](v["a"]) * 1), lambda v: v["convert"](v["a"] + 1, "1"),
    lambda v: v["float"](v["convert"](v["a"] + 0, "L")) + 1, lambda v: v["convert"](v["a"] + 0, "L") + 1,
    lambda v: v["convert"](v["convert"](v["a"] + 0, "L") * 2, "RGB"), lambda v: v["convert"](v["a"], "F") + v["a"],
]


@pytest.mark.parametrize("f", range(len(CONVERSIONS)))
@pytest.mark.parametrize("mode", ["1", "L", "I", "F"])
def test_conversions(f, mode):
    f = CONVERSIONS[f]
    if mode in "IF":
        values = np.concatenate([np.array(FLOATS if mode == "F" else INTS, "f4" if mode == "F" else "i4")] * 3)
        a, b = images(mode, values, 3)
        more = [(a, b), images(mode, random_floats(60_000, 9) if mode == "F" else random_ints(60_000, 9), 200)]
    else:
        more = [both(mode, (33, 9), 1), both(mode, (333, 90), 0)]
    for a, b in more:
        a.info["dpi"] = b.info["dpi"] = 3
        x, y = PIL.ImageMath.lambda_eval(f, a=a), turboimg.ImageMath.lambda_eval(f, a=b)
        assert (x.mode, x.size, x.info) == (y.mode, y.size, y.info)
        if x.mode == "F":
            p, q = (np.frombuffer(i.tobytes(), "<f4") for i in (x, y))
            assert ((p.view("u4") == q.view("u4")) | (np.isnan(p) & np.isnan(q))).all()
        else:
            same(x, y)


EXPRESSIONS = [
    "a + b", "a * 2 + b * 3 - c", "abs(a - b)", "min(a, b) + max(a, 128)", "(a + b) / 2", "convert((a * b) / 255, 'L')",
    "convert(255 - a, 'L')", "float(a) * 0.3 + float(b) * 0.59 + c * 0.11", "a ** 2 + b ** 2", "(float(a) / 255) ** 2.2 * 255",
    "a == b", "equal(a, b)", "notequal(float(a), b)", "(a > 100) * 255", "a % 7 + -b", "~a & 15 | b ^ 3", "a << 2 >> 1",
    "3 - a", "7 / (a + 1)", "2 ** (a % 5)", "1.5 % (a + 1)", "a and b", "not a", "+a", "a or b", "a + b if a else c", "1 + 2",
    "((((a + b) * c - a) * b + 1) % 1000) / 3 + a * a * a", "convert(a, 'L') + 1", "int(float(a) * 1.7)", "a / 0", "a % 0",
    "float(a) / 0", "min(a, 1.5)", "a * a * b * b * c * c", "a + 2 ** 40", "a + 'x'", "a + None", "a & 1.5", "float(a) & b",
    "abs(a, b)", "a.im.size", "float(a).im.getextrema()", "(a + b).im.getextrema()",
]


@pytest.mark.parametrize("text", EXPRESSIONS)
@pytest.mark.parametrize("modes", ["LLL", "ILF", "FFI", "1LI"])
def test_expressions(text, modes):
    size = (97, 61)
    pairs = [both(m, size, i) for i, m in enumerate(modes)]
    # attributes are refused in strings, so these run as code
    code = eval("lambda v: " + _through(text))  # noqa: S307
    got = [
        outcome_any(lambda: mod.lambda_eval(code, **{n: p[k] for n, p in zip("abc", pairs)}))
        for k, mod in enumerate((PIL.ImageMath, turboimg.ImageMath))
    ]
    if sys.platform == "win32" and "**" in text and got[0][0] == "F":
        x, y = (np.frombuffer(g[2], "<i4").astype("i8") for g in got)
        assert got[0][:2] == got[1][:2] and np.abs(x - y).max() <= 2
    else:
        assert got[0] == got[1]


def _through(text):
    import re

    return re.sub(r"\b(a|b|c|float|int|min|max|convert|equal|notequal)\b(?!')", r"v['\1']", text)


def outcome_any(fn):
    try:
        r = fn()
    except Exception as e:  # noqa: BLE001
        return type(e), words(e)
    return (r.mode, r.size, r.tobytes()) if hasattr(r, "tobytes") else r


def test_different_sizes():
    pairs = [both(m, s, i) for i, (m, s) in enumerate([("L", (40, 30)), ("I", (33, 37)), ("F", (50, 20))])]
    for f in (lambda v: v["a"] + v["b"], lambda v: (v["a"] + v["b"]) * v["c"], lambda v: v["c"] - (v["b"] * 2) + v["a"] * 5):
        x, y = (mod.lambda_eval(f, **{n: p[k] for n, p in zip("abc", pairs)}) for k, mod in enumerate((PIL.ImageMath, turboimg.ImageMath)))
        same(x, y)


def test_random_expressions():
    """Deep random trees: register pressure, shared parts, many inputs, many constants."""
    pairs = {n: both(m, (70, 41), i) for i, (n, m) in enumerate(zip("abcdefg", "LLI1LIL"))}
    ops = ["+", "-", "*", "&", "|", "^", "/", "%", "min", "max"]
    rng = random.Random(4)

    def tree(depth, pool):
        if depth == 0 or rng.random() < 0.1:
            return rng.choice([f"v['{rng.choice('abcdefg')}']", f"v['{rng.choice('abcdefg')}']", None]) or f"(v['a'] * 0 + {rng.randint(-99, 99)})"
        op, x, y = rng.choice(ops), tree(depth - 1, pool), tree(depth - 1, pool)
        return f"v['{op}']({x}, {y})" if op in ("min", "max") else f"({x} {op} {y})"

    for i in range(60):
        text = tree(1 + i % 7, None)
        code = eval("lambda v: " + text)  # noqa: S307
        x, y = (mod.lambda_eval(code, **{n: p[k] for n, p in pairs.items()}) for k, mod in enumerate((PIL.ImageMath, turboimg.ImageMath)))
        same(x, y, text[:300])


def test_long_and_shared():
    (ra, a), (rb, b) = both("L", (50, 40), 0), both("I", (50, 40), 1)

    def total(v):
        s = v["a"]
        for i in range(500):
            s = s + v["b"] * i
        return s

    def squares(v):
        s = v["a"] + 1
        for _ in range(12):
            s = s * s + 1
        return s

    for f in (total, squares):
        same(PIL.ImageMath.lambda_eval(f, a=ra, b=rb), turboimg.ImageMath.lambda_eval(f, a=a, b=b))


def test_operands_are_read_when_used():
    def f(v, im):
        before = v["a"] + 1
        im.putpixel((0, 0), 200)
        return before + v["a"]

    got = []
    for mod, image in ((PIL.ImageMath, RealImage), (turboimg.ImageMath, OurImage)):
        im = image.new("L", (4, 4), 5)
        got.append(mod.lambda_eval(lambda v: f(v, im), a=im).tobytes())
    assert got[0] == got[1]


def test_entry_point_errors():
    im = OurImage.new("I", (3, 3))
    for args in ((OurMath.add_I, im.im, im.im), (1, im.im, im.im), (OurMath.abs_I, im.im, 4)):
        with pytest.raises(TypeError, match="Expected 'Pillow"):
            OurMath.unop(*args)
    with pytest.raises(TypeError, match="Expected 'Pillow Math binary func' Capsule"):
        OurMath.binop(OurMath.abs_I, im.im, im.im, im.im)
    with pytest.raises(ValueError):
        OurMath.unop(OurMath.abs_I, im.im, OurImage.new("I", (4, 3)).im)
    im.putpixel((1, 1), -5)
    OurMath.binop(OurMath.mul_I, im.im, im.im, im.im)  # in place
    assert im.getpixel((1, 1)) == 25


@pytest.mark.parametrize("mode", ["I", "F"])
def test_one_light_operator(mode):
    """These skip the engine's registers. Sizes end inside a block, and either operand may come first."""
    light = [lambda v: v["a"] + v["b"], lambda v: v["a"] - v["b"], lambda v: v["b"] - v["a"], lambda v: v["a"] * v["b"],
             lambda v: v["b"] * v["a"], lambda v: v["a"] - v["a"], lambda v: v["a"] - 3]
    for size in ((1, 1), (7, 1), (8, 1), (9, 3), (513, 5), (1100, 901)):
        rng = np.random.default_rng(size[0])
        n = size[0] * size[1]
        raw = [rng.integers(-(2**31), 2**31, n).astype("<i4") if mode == "I" else rng.normal(0, 1e3, n).astype("<f4") for _ in "ab"]
        real, ours = ({k: I.frombytes(mode, size, r.tobytes()) for k, r in zip("ab", raw)} for I in (RealImage, OurImage))
        for i, f in enumerate(light):
            x, y = PIL.ImageMath.lambda_eval(f, **real), turboimg.ImageMath.lambda_eval(f, **ours)
            assert (x.mode, x.tobytes()) == (y.mode, y.tobytes()), (size, i)

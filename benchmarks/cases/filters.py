from bench import case, of_mode, photo


def _filter(name, make, mode="RGB"):
    @case("filters", f"{name} {mode}", of_mode(mode))
    def _(P, im):
        return im.filter(make(P.ImageFilter))


def _alpha(P, size):
    """A soft-edged alpha band, what a glow or drop shadow blurs."""
    return photo(P, size, "RGBA").getchannel("A").point(lambda v: 255 if v & 32 else 0)


for _r in (2, 10, 50):
    _filter(f"gaussian blur {_r}", lambda F, r=_r: F.GaussianBlur(r))
_filter("gaussian blur 10", lambda F: F.GaussianBlur(10), "L")
_filter("gaussian blur 10", lambda F: F.GaussianBlur(10), "RGBA")
_filter("box blur 5", lambda F: F.BoxBlur(5))
_filter("unsharp mask", lambda F: F.UnsharpMask(2, 150, 3))
_filter("SHARPEN 3x3", lambda F: F.SHARPEN)
_filter("FIND_EDGES 3x3", lambda F: F.FIND_EDGES)
_filter("SMOOTH_MORE 5x5", lambda F: F.SMOOTH_MORE)
_filter("BLUR 5x5", lambda F: F.BLUR)
_filter("float kernel 3x3", lambda F: F.Kernel((3, 3), (0.1, 0.2, 0.1, 0.3, 0.7, 0.3, 0.1, 0.2, 0.1), 2.1, 0.3))
_filter("median 3", lambda F: F.MedianFilter(3))
_filter("median 5", lambda F: F.MedianFilter(5))
_filter("min 3", lambda F: F.MinFilter(3))
_filter("max 9", lambda F: F.MaxFilter(9))
_filter("rank 5, 6th", lambda F: F.RankFilter(5, 6))
_filter("median 15", lambda F: F.MedianFilter(15), "L")
_filter("mode 5", lambda F: F.ModeFilter(5), "L")


@case("filters", "drop shadow blur 12 alpha", _alpha)
def _(P, a):
    return a.filter(P.ImageFilter.GaussianBlur(12))

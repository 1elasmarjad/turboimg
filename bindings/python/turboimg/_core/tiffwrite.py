"""A TIFF directory being written, with the rules and the byte order of entries of libtiff's
`TIFFSetField` and `TIFFWriteDirectory`."""
from __future__ import annotations

import math
import struct

from .tifffields import CODEC_FIELDS, CUSTOM, FIELDS, KNOWN

BYTE, ASCII, SHORT, LONG, RATIONAL, SBYTE, UNDEFINED, SSHORT, SLONG, SRATIONAL, FLOAT, DOUBLE, IFD = range(1, 14)
LONG8, SLONG8, IFD8 = 16, 17, 18
SIZES = {BYTE: 1, ASCII: 1, SHORT: 2, LONG: 4, RATIONAL: 4, SBYTE: 1, UNDEFINED: 1, SSHORT: 2, SLONG: 4, SRATIONAL: 4,
         FLOAT: 4, DOUBLE: 8, IFD: 4, LONG8: 8, SLONG8: 8, IFD8: 8}
# How a caller's array looks in memory. Rationals travel as floats.
CODES = {BYTE: "B", SHORT: "H", LONG: "I", RATIONAL: "f", SBYTE: "b", SSHORT: "h", SLONG: "i", SRATIONAL: "f",
         FLOAT: "f", DOUBLE: "d", IFD: "I", LONG8: "Q", SLONG8: "q", IFD8: "Q"}
_MASKS = {"B": 0xFF, "H": 0xFFFF, "I": 0xFFFFFFFF, "Q": 0xFFFFFFFFFFFFFFFF}
_LIMITS = {266: (1, 2), 274: (1, 8), 277: (1, 0xFFFF), 278: (1, 0xFFFFFFFF), 284: (1, 2), 296: (1, 3), 32998: (1, 0xFFFFFFFF),
           339: (1, 6)}
_SHORTS = {258, 259, 262, 263, 266, 274, 277, 280, 281, 284, 296, 317, 327, 334, 339, 531}
# The order libtiff writes entries in. Only the data behind them shows it: the entries get sorted.
_ORDER = (256, 257, 282, 283, 286, 287, 254, 258, 259, 262, 263, 266, 274, 277, 278, 280, 281, 284, 296, 297, 279, 273, 320,
          338, 339, 340, 341, 32997, 32998, 321, 530, 531, 532, 301, 333, 334, 330, 292, 293, 317, 326, 327, 328, 347)


def as_int(code: str, value: int) -> int:
    """What a C cast leaves of an int."""
    if code in _MASKS:
        return value & _MASKS[code]
    bits = 8 * struct.calcsize("=" + code)
    value &= (1 << bits) - 1
    return value - (1 << bits) if value >> (bits - 1) else value


def as_float(value: float) -> float:
    """What is left of a number after a trip through a 32 bit float, clamped the way libtiff does."""
    if abs(value) > 3.4028234663852886e38 and not math.isinf(value):
        value = math.copysign(3.4028234663852886e38, value)
    return struct.unpack("f", struct.pack("f", value))[0]


def _euclid(value: float, limit: int, small: bool) -> tuple[int, int]:
    """`ToRationalEuclideanGCD`: a fraction for `value`, both parts at most `limit`."""
    top = (2147483647 - 1) // 2 if small else (9223372036854775807 - 1) // 2
    big_d = 1
    while value != math.floor(value) and value < float(top) and big_d < top:
        big_d <<= 1
        value *= 2
    big_n = int(value)
    n0, n1, d0, d1 = 0, 1, 1, 0
    done = False
    for _ in range(64):
        if not big_d or done:
            break
        val = aux = big_n // big_d
        big_n, big_d = big_d, big_n % big_d
        if d1 * val + d0 >= limit:
            aux = (limit - d0) // d1
            if aux * 2 >= val or d1 >= limit:
                done = True
            else:
                break
        n0, n1 = n1, aux * n1 + n0
        d0, d1 = d1, aux * d1 + d0
    while n1 > limit or d1 > limit:
        n1, d1 = n1 // 2, d1 // 2
    return n1, d1


def rational(value: float, signed: bool = False) -> tuple[int, int]:
    """`DoubleToRational` and `DoubleToSrational`."""
    limit, sign = (0x7FFFFFFF if signed else 0xFFFFFFFF), 1
    if signed and value < 0:
        value, sign = -value, -1
    if not value >= 0:
        return 0, 0
    if value > limit:
        return limit, 0
    if value == int(value):
        return sign * int(value), 1
    if value < 1.0 / limit:
        return 0, limit
    a, b = _euclid(value, limit, False), _euclid(value, limit, True)
    n, d = a if abs(value - a[0] / a[1]) < abs(value - b[0] / b[1]) else b
    return sign * n, d


class Tags:
    """The directory of a file being written: `set_*` answer whether libtiff would take the value."""

    def __init__(self):
        self.known: dict = {}
        self.custom: dict = {}
        self.added: dict = {}  # definitions the caller brought along
        self.compression = 1

    def get(self, tag, default):
        return self.known.get(tag, default)

    def find(self, tag):
        """(kind, type, write count, pass count) or None."""
        return FIELDS.get(tag) or CODEC_FIELDS.get(self.compression, {}).get(tag) or self.added.get(tag)

    def define(self, tag, kind, many: bool) -> None:
        if self.find(tag) is None:
            self.added[tag] = CUSTOM, kind, -1 if many else 1, many and kind != ASCII

    def set_scalar(self, tag: int, kind: int, value) -> bool:
        """`TIFFSetField` with one value of type `kind`: an int, a float or bytes."""
        field = self.find(tag)
        if field is None:
            return False
        where, own, _, _ = field
        if tag in (292, 293) and where == CUSTOM and self.compression in (2, 3, 4, 32771):
            return True  # the fax codecs swallow each other's options
        if where == CUSTOM:
            return self._custom_scalar(tag, own, value)
        if where != KNOWN or tag in (273, 279, 324, 325):
            return False
        return self._known(tag, value)

    def _custom_scalar(self, tag, own, value) -> bool:
        if own == ASCII:
            text = value.split(b"\0", 1)[0] + b"\0"
            self.custom[tag] = ASCII, len(text), text
            return True
        code = CODES.get(own)
        if code is None:
            return False
        if code in "fd":
            value = as_float(float(value)) if code == "f" else float(value)
        else:
            value = as_int(code, int(value))
        if own in (LONG8, IFD8) and value > 0xFFFFFFFF or own == SLONG8 and not -(1 << 31) <= value < 1 << 31:
            return False  # too much for a classic TIFF
        self.custom[tag] = own, 1, struct.pack("<" + code, value)
        return True

    def _known(self, tag, value) -> bool:
        if tag in (282, 283, 286, 287, 340, 341):
            value = float(value)
            if tag in (282, 283) and not value >= 0:
                return False
            self.known[tag] = value if tag > 300 else as_float(value)
            if tag in (282, 283):  # one flag covers both halves of these pairs
                self.known.setdefault(565 - tag, 0.0)
            elif tag in (286, 287):
                self.known.setdefault(573 - tag, 0.0)
            return True
        value = int(value) & (0xFFFF if tag in _SHORTS or tag in (32995, 32996) else 0xFFFFFFFF)
        if tag in _LIMITS and not _LIMITS[tag][0] <= value <= _LIMITS[tag][1]:
            return False
        if tag == 32995:  # Matteing, an old way to say there is an alpha channel
            self.known[338] = (1,) if value else ()
            return True
        if tag == 32996:  # DataType, an old SampleFormat
            if value > 3:
                return False
            tag, value = 339, {0: 4, 1: 2, 2: 1, 3: 3}[value]
        elif tag == 259:
            self.compression = value
        elif tag == 277 and value != self.get(277, 1):
            self.known.pop(340, None)
            self.known.pop(341, None)
        elif tag == 334 and 333 in self.known:
            return value == self.known[334]
        elif tag in (256, 257):
            self.known.setdefault(513 - tag, 0)
        elif tag == 65537:
            self.quality = value
            return True
        self.known[tag] = value
        return True

    def set_array(self, tag: int, kind: int, data: bytes, count: int, passes: bool) -> bool:
        """`TIFFSetField` with an address: `data` is the caller's array of `count` values of type `kind`."""
        field = self.find(tag)
        if field is None:
            return False
        where, own, writes, own_pass = field
        if where == CUSTOM:
            n = count if own_pass else max(writes, 1)
            raw = data[:n * SIZES.get(own, 0)]
            self.custom[tag] = own, n, raw
            return True
        if where != KNOWN or tag in (273, 279, 324, 325):
            return False
        if tag == 320:
            n = 1 << self.get(258, 1)
            self.known[320] = data[:6 * n]
        elif tag == 530:
            self.known[530] = struct.unpack("<2H", data[:4])
        elif tag == 532:
            self.known[532] = struct.unpack("<6f", data[:24])
        elif tag == 333:
            return self._ink_names(data, count)
        elif tag == 338:
            kinds = [2 if k == 999 else k for k in struct.unpack_from(f"<{count}H", data)]
            if count > self.get(277, 1) or any(k > 2 for k in kinds):
                return False
            self.known[338] = tuple(kinds)
        elif tag == 347:
            self.known[347] = data[:count]
        elif tag in (297, 321):
            self.known[tag] = count & 0xFFFF, 0
        elif tag in (301, 330):
            return False
        else:  # the count lands where libtiff looks for the value
            return self._known(tag, count)
        return True

    def _ink_names(self, data, count) -> bool:
        names = data[:count]
        if names[-1:] != b"\0":
            return False
        self.known[333] = names
        self.known[334] = names.count(b"\0")
        return True

    def _known_entry(self, tag):
        """Type, count and bytes of an entry with a place of its own."""
        value, spp = self.known[tag], self.get(277, 1)
        if tag in (256, 257, 278):
            return (SHORT, 1, struct.pack("<H", value)) if value <= 0xFFFF else (LONG, 1, struct.pack("<I", value))
        if tag in (282, 283, 286, 287):
            return RATIONAL, 1, struct.pack("<2I", *rational(value))
        if tag in (258, 280, 281, 339):
            return SHORT, spp, struct.pack("<H", value) * spp
        if tag in (273, 279):
            return value
        if tag == 347:
            return UNDEFINED, len(value), value
        if tag in (320, 333):
            return (SHORT, len(value) // 2, value) if tag == 320 else (ASCII, len(value), value)
        if tag in (340, 341):
            return self._sample_limit(value, spp)
        if tag == 532:
            return RATIONAL, 6, b"".join(struct.pack("<2I", *rational(v)) for v in value)
        if isinstance(value, tuple):
            return SHORT, len(value), struct.pack(f"<{len(value)}H", *value)
        return (SHORT, 1, struct.pack("<H", value)) if tag in _SHORTS else (LONG, 1, struct.pack("<I", value))

    def _sample_limit(self, value, spp):
        bits, form = self.get(258, 1), self.get(339, 1)
        if form == 3:
            return (FLOAT, spp, struct.pack("<f", as_float(value)) * spp) if bits <= 32 else (
                DOUBLE, spp, struct.pack("<d", value) * spp)
        if form not in (1, 2):
            return None
        size = 0 if bits <= 8 else 1 if bits <= 16 else 2
        kind, code = ((BYTE, "B"), (SHORT, "H"), (LONG, "I"))[size] if form == 1 else ((SBYTE, "b"), (SSHORT, "h"), (SLONG, "i"))[size]
        top = (1 << (8 << size)) - 1 if form == 1 else (1 << (8 << size) - 1) - 1
        low = 0 if form == 1 else -top - 1
        return kind, spp, struct.pack("<" + code, 0 if value != value else int(max(low, min(top, value)))) * spp

    def _custom_entry(self, tag):
        kind, count, raw = self.custom[tag]
        if kind in (RATIONAL, SRATIONAL):
            signed = kind == SRATIONAL
            return kind, count, b"".join(
                struct.pack("<2i" if signed else "<2I", *rational(v, signed)) for v in struct.unpack(f"<{count}f", raw))
        if kind in (LONG8, SLONG8, IFD8):  # there are no 64 bit types in a classic TIFF
            code, short, small = {LONG8: ("Q", "I", LONG), SLONG8: ("q", "i", SLONG), IFD8: ("Q", "I", IFD)}[kind]
            values = struct.unpack(f"<{count}{code}", raw)
            if any(as_int(short, v) != v for v in values):
                return None
            return small, count, struct.pack(f"<{count}{short}", *values)
        return kind, count, raw

    def serialize(self, at: int) -> bytes | None:
        """The directory for file offset `at`, with its data behind it. None when an entry can't be written."""
        entries = [(tag, self._known_entry(tag)) for tag in _ORDER if tag in self.known and self.known[tag] != ()]
        entries += [(tag, self._custom_entry(tag)) for tag in self.custom]
        data_at = at + 2 + 12 * len(entries) + 4
        rows, tail = [], bytearray()
        for tag, entry in entries:
            if entry is None:
                return None
            kind, count, raw = entry
            if len(raw) > 4:
                if len(tail) & 1:
                    tail.append(0)
                place = struct.pack("<I", data_at + len(tail))
                tail += raw
            else:
                place = raw.ljust(4, b"\0")
            rows.append((tag, struct.pack("<HHI4s", tag, kind, count, place)))
        rows.sort()
        return struct.pack("<H", len(rows)) + b"".join(r for _, r in rows) + bytes(4) + bytes(tail)

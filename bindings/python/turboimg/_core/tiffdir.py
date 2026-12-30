"""Reads one TIFF directory the way libtiff does: which entries count, which mistakes are repaired
and which are fatal. `Broken` stands for libtiff refusing the file."""
from __future__ import annotations

import struct

NONE, OJPEG, JPEG = 1, 6, 7
_SIZES = {1: 1, 2: 1, 3: 2, 4: 4, 5: 8, 6: 1, 7: 1, 8: 2, 9: 4, 10: 8, 11: 4, 12: 8, 13: 4, 16: 8, 17: 8, 18: 8}
_CODES = {1: "B", 3: "H", 4: "I", 6: "b", 8: "h", 9: "i", 11: "f", 12: "d", 13: "I", 16: "Q", 17: "q", 18: "Q"}
# Entries libtiff needs before anything else. A damaged one is fatal; damage elsewhere is skipped.
_VITAL = (256, 257, 259, 277, 278, 284, 322, 323, 338)
# Of those, the ones that must be a single whole number. 32997 and 32998 are image and tile depth.
_SINGLE = (256, 257, 277, 278, 284, 322, 323, 32997, 32998)
_WHOLE = (1, 3, 4, 6, 7, 8, 9, 16, 17)
_PER_SAMPLE = (258, 339)  # one value a sample; the rest must have exactly one
# One number, or the same one for every sample, and any mistake is fatal: bits, compression, smallest and
# largest value, and two ways to say what kind of number a sample is. With them, the values each may have.
_UNIFORM = {258: (0, 65535), 259: (0, 65535), 280: (0, 65535), 281: (0, 65535), 339: (1, 6), 32996: (0, 3)}
_COLOR_CHANNELS = {0: 1, 1: 1, 2: 3, 3: 1, 4: 1, 5: 4, 6: 3, 8: 3, 9: 3, 10: 3, 32803: 1, 32844: 1, 32845: 3}


class Broken(Exception):
    """The codec's IMAGING_CODEC_BROKEN."""


class NoDirectory(Exception):
    """There is no directory at the offset asked for. Pillow's decoder reports no error for this one."""


class Directory:
    """The fields the decoder needs, with libtiff's defaults filled in."""

    def __init__(self, data, offset: int):
        self.data = data
        head = bytes(data[:16])
        if head[:2] == b"II":
            order = "<"
        elif head[:2] == b"MM":
            order = ">"
        else:
            raise Broken
        self.order = order
        self.swap = order == ">"
        self.endian = "big" if self.swap else "little"
        try:
            version, = struct.unpack_from(order + "H", head, 2)
            self.big = version == 43
            if version not in (42, 43):
                raise Broken
            first, = struct.unpack_from(order + ("Q" if self.big else "I"), head, 8 if self.big else 4)
        except struct.error:
            raise Broken from None
        self._read(first)
        if offset and offset != first:
            try:
                self._read(offset)
            except Broken:
                raise NoDirectory from None

    def _read(self, at: int) -> None:
        self._entries(at)
        self._fields()
        self._chunks()

    def _entries(self, at: int) -> None:
        data, order = self.data, self.order
        head, entry = ("Q", "HHQ8s") if self.big else ("H", "HHI4s")
        n_head, n_entry = struct.calcsize(order + head), struct.calcsize(order + entry)
        if not at or at + n_head > len(data):
            raise Broken
        n, = struct.unpack_from(order + head, data, at)
        if not n or n > 4096 or at + n_head + n * n_entry > len(data):
            raise Broken
        self.entries, self.kinds = {}, set()  # the first entry of each tag, and the types of all
        for tag, kind, count, value in struct.iter_unpack(order + entry, data[at + n_head:at + n_head + n * n_entry]):
            self.entries.setdefault(tag, (kind, count, value))
            self.kinds.add(kind)
        self.header = n_head + n * n_entry + (24 if self.big else 12)

    def values(self, tag: int, limit: int | None = None, clip: bool = False) -> tuple | None:
        """The numbers of an entry; None when it is missing, `Broken` when it can't be read. With `clip`,
        only the first `limit` have to be inside the file."""
        found = self.entries.get(tag)
        if found is None:
            return None
        kind, count, value = found
        code = _CODES.get(kind)
        if kind in (5, 10):
            code = "2I" if kind == 5 else "2i"
        if not count or code is None:
            raise Broken
        if limit is not None:
            count = min(count, limit)
        raw = self._bytes(kind, count, found[1], value, clip)
        nums = struct.unpack(f"{self.order}{count * 2 if kind in (5, 10) else count}{code[-1]}", raw)
        if kind in (5, 10):
            return tuple(a / b if b else 0.0 for a, b in zip(nums[::2], nums[1::2]))
        return nums

    def _bytes(self, kind, count, full, value, clip=False):
        size = _SIZES[kind] * full
        if size <= len(value):
            return value[:_SIZES[kind] * count]
        at, = struct.unpack(self.order + ("Q" if self.big else "I"), value)
        if at + (_SIZES[kind] * count if clip else size) > len(self.data):
            raise Broken
        return self.data[at:at + _SIZES[kind] * count]

    def blob(self, tag: int) -> bytes:
        found = self.entries.get(tag)
        if found is None or found[0] not in (1, 2, 6, 7):
            return b""
        try:
            return bytes(self._bytes(found[0], found[1], found[1], found[2]))
        except Broken:
            return b""

    def _one(self, tag, default, fine=None):
        """A single number. When libtiff would refuse the value, the default stays."""
        found = self.entries.get(tag)
        if found is None:
            return default
        kind, count, value = found
        if count == 1 and 3 <= kind <= 4:  # as nearly every entry is
            value = int.from_bytes(value[:2 if kind == 3 else 4], self.endian)
            return default if fine and value not in fine else value
        try:
            got = self.values(tag, 1)
        except Broken:
            if tag in _VITAL:
                raise
            return default
        if count != 1 and tag not in _PER_SAMPLE and tag not in _VITAL:
            return default
        value = int(got[0])
        return default if value < 0 or (fine and value not in fine) else value

    def _uniform(self, tag: int, least: int, most: int) -> None:
        kind, count, _ = self.entries[tag]
        if kind not in _WHOLE or (count != 1 and count < self.spp):
            raise Broken
        nums = self.values(tag)
        if min(nums) < 0 or max(nums) > 65535 or len(set(nums[:self.spp])) > 1 or not least <= nums[0] <= most:
            raise Broken

    def _fields(self) -> None:
        one = self._one
        for tag in _SINGLE:
            found = self.entries.get(tag)
            if found and (found[0] not in _WHOLE or found[1] != 1):
                raise Broken
        if 284 in self.entries and one(284, 0) not in (1, 2):
            raise Broken
        self.width, self.height = one(256, 0), one(257, 0)
        self.compression = one(259, NONE)
        self.spp = one(277, 1) or 1
        self.planar = one(284, 1, (1, 2))
        self.photometric = one(262, 0)
        self.fill_order = one(266, 1, (1, 2))
        self.rows_per_strip = one(278, 0xFFFFFFFF)
        if not self.rows_per_strip:
            raise Broken
        self.tiled = 322 in self.entries or 323 in self.entries
        self.tile = one(322, 0), one(323, 0)
        self.bits = one(258, 1) or 1
        for tag, (least, most) in _UNIFORM.items():
            if tag in self.entries:
                self._uniform(tag, least, most)
        self.float = one(339, 1) == 3
        self.predictor = one(317, 1, (1, 2, 3))
        self.fax_options = one(292 if self.compression == 3 else 293, 0)
        self.extra = ()
        if 338 in self.entries:
            self.extra = self.values(338, self.spp)
        if self.compression == OJPEG:
            if 262 not in self.entries or self.photometric == 2:
                self.photometric = 6
            if 258 not in self.entries:
                self.bits = 8
            if 277 not in self.entries and self.photometric == 6:
                self.spp = 3
        colors = _COLOR_CHANNELS.get(self.photometric, 0)
        if colors and self.spp - len(self.extra) > colors:
            self.extra = (self.extra + (0,) * self.spp)[:self.spp - colors]
        if self.photometric == 3 and 320 not in self.entries:
            if self.bits < 8:
                raise Broken
            self.photometric = 2 if self.spp == 3 else 1
        self.subsampling, self.says_subsampling = (2, 2), False
        if self.entries.get(530, (0, 0))[1] == 2:
            try:
                pair = self.values(530, 2)
                if all(0 <= v <= 0xFFFF for v in pair):
                    self.subsampling, self.says_subsampling = (int(pair[0]), int(pair[1])), True
            except Broken:
                pass

    def scanline(self, width: int) -> int:
        """Bytes in a row of a chunk this wide, as TIFFScanlineSize and TIFFTileRowSize have it."""
        if self.planar == 1 and self.photometric == 6 and self.spp == 3 and self.compression != JPEG:
            hs, vs = self.subsampling
            if hs not in (1, 2, 4) or vs not in (1, 2, 4):
                raise Broken
            return ((width + hs - 1) // hs * (hs * vs + 2) * self.bits + 7) // 8 // vs
        return (width * self.bits * (self.spp if self.planar == 1 else 1) + 7) // 8

    def _chunks(self) -> None:
        """Where the strips or tiles are: `offsets` and `counts`, plane after plane."""
        w, h = self.width, self.height
        if not w or not h or 257 not in self.entries:
            raise Broken
        if self.tiled:
            self.cw, self.ch = self.tile
            if not self.cw or not self.ch:
                raise Broken
        else:
            self.cw, self.ch = w, min(self.rows_per_strip, h)
        self.across, self.down = (w + self.cw - 1) // self.cw, (h + self.ch - 1) // self.ch
        n = self.across * self.down * (self.spp if self.planar == 2 else 1)
        if n > 1 << 28:
            raise Broken
        spot, size = (324, 325) if self.tiled else (273, 279)
        if spot not in self.entries:
            spot = 273 if spot == 324 else 324
        if spot not in self.entries:
            if self.compression == OJPEG and n == 1 and not self.tiled:
                self.offsets, self.counts = (0,), (0,)
                return
            raise Broken
        self.offsets = self._padded(spot, n)
        if size not in self.entries:
            size = 279 if size == 325 else 325
        if self.compression == OJPEG:
            self.counts = self._padded(size, n) if size in self.entries else (0,) * n
            return
        file = len(self.data)
        plain = self.compression == NONE
        if size not in self.entries:
            if n != (self.spp if self.planar == 2 else 1) or self.entries[spot][1] > 4:
                raise Broken
            guess = True
        else:
            if (self.entries[spot][1] > 4) != (self.entries[size][1] > 4):
                raise Broken  # libtiff reads short lists whole and long ones in parts, and can't mix the two
            counts = self.counts = self._padded(size, n)
            if n == 1 and not self.tiled:
                at, have = self.offsets[0], counts[0]
                guess = (not have and at) or (plain and (at <= file and have > file - at or have < self.scanline(w) * h))
            else:
                guess = self.planar == 1 and n > 2 and plain and counts[0] != counts[1] and counts[0] and counts[1]
        if guess:
            if plain:
                self.counts = (self.scanline(self.cw) * self.ch,) * n
            else:
                if any(kind and kind not in _SIZES for kind in self.kinds):
                    raise Broken  # libtiff can't tell what is left for the strips
                space = max(file - self.header, 0) // (self.spp if self.planar == 2 else 1)
                self.counts = tuple(min(space, max(file - at, 0)) for at in self.offsets)

    def _padded(self, tag, n):
        if not self.entries[tag][1]:
            return (0,) * n
        got = self.values(tag, n, clip=True)
        return got if len(got) == n else got + (0,) * (n - len(got))
